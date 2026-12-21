"""Offline regression tests. Run after building site/."""

import json
import re
import unittest
from html import unescape
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

import build
import plans
import scraper
from build import usd_cents
FEATURED = set(build.LEGACY)

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "site"


class PriceTests(unittest.TestCase):
    def test_keep_offer_scoped_to_the_plan(self):
        offer = ("Startup Program $100,000 VPS S+ Only $ 6 /month Cancel anytime "
                 "1 vCore CPU 2 GB RAM 60 GB NVMe Unlimited traffic up to 1 Gbps "
                 "1x IPv4 address per server included")
        self.assertEqual(next(plans.ionos(offer))["monthly_cents"], 600)
        with self.assertRaises(ValueError):
            next(plans.ionos(offer.replace("/month", "/year")))

    def test_expired_and_missing_price(self):
        data = build.offer_json_ld({"valid_until": "2001-01-01"}, "https://example.com/")
        self.assertTrue(data["availability"].endswith("OutOfStock"))
        self.assertNotIn("priceValidUntil", data)
        self.assertNotIn("price", data)

    def test_verification_tags(self):
        config = scraper.parse_config(build.CONFIG_PATH)["site"]
        page = (DIST / "index.html").read_text(encoding="utf-8")
        for name in ["mitgo", "commission-factory"]:
            value = config[name.replace("-", "_") + "_verification"]
            self.assertTrue(value and f'name="{name}-verification" content="{value}"' in page)


class SiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = scraper.parse_config(build.CONFIG_PATH)["site"]["domain"] + "/"
        locs = ElementTree.parse(DIST / "sitemap.xml").findall(".//{*}loc")
        cls.urls = [node.text for node in locs]
        cls.paths = {urlsplit(url).path for url in cls.urls}

    def test_sitemap_pages_and_internal_links(self):
        articles = json.loads((build.TEMPLATE_DIR / "articles.json").read_text(encoding="utf-8"))
        self.assertEqual(len(self.paths), 19 + len(articles))
        self.assertEqual(len(self.urls), 19 + len(articles))
        for article in articles:
            self.assertIn(f"/guides/{article['slug']}/", self.paths)
        self.assertIn("/", self.paths)
        self.assertIn("/compare", self.paths)
        self.assertIn("/privacy", self.paths)
        self.assertIn("/imprint", self.paths)
        self.assertIn("/methodology", self.paths)
        self.assertNotIn("/index.html", self.paths)
        titles = set()
        for path in self.paths:
            file = DIST / (path[1:] + ("index.html" if path.endswith("/") else ".html"))
            html = file.read_text(encoding="utf-8")
            canonical = self.base + path[1:]
            self.assertIn(canonical, self.urls)
            self.assertEqual(re.findall(r'<link rel="canonical" href="([^"]+)">', html), [canonical])
            self.assertEqual(html.count("<h1>"), 1)
            schema = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html)
            self.assertTrue(schema)
            for item in schema:
                self.assertIn("@type", json.loads(item))
            image = re.search(r'property="og:image" content="([^"]+)"', html)[1]
            self.assertTrue((DIST / urlsplit(image).path[1:]).is_file())
            titles.add(re.search("<title>(.*?)</title>", html)[1])
            for link in re.findall(r'(?:href|src)="(/[^"]*)"', html):
                link_path = urlsplit(link).path
                self.assertTrue(link_path in self.paths or (DIST / link_path[1:]).is_file(), link)
        self.assertEqual(len(titles), len(self.paths))

    def test_home_links_to_existing_comparison_presets(self):
        home = (DIST / "index.html").read_text(encoding="utf-8")
        compare = (DIST / "compare.html").read_text(encoding="utf-8")
        summary = re.search(r'<section class="price-summary"[^>]*>(.*?)</section>', home, re.S)[1]
        presets = re.search(r'<nav class="compare-presets"[^>]*>(.*?)</nav>', compare, re.S)[1]
        self.assertEqual(
            re.findall(r'href="/compare(\?[^"]+)"', summary),
            re.findall(r'href="(\?[^"]+)"', presets),
        )

    def test_deal_billing_uses_verified_terms(self):
        snapshot = json.loads((DIST / "prices.json").read_bytes())
        annual = next(p for p in snapshot["plans"] if p["id"] == "build-1-12")
        scala = (DIST / "deals/scalahosting/index.html").read_text(encoding="utf-8")
        yearly = re.search(r'<article class="deal-plan" id="build-1-12".*?</article>', scala, re.S)[0]
        self.assertIn("12 months prepaid", yearly)
        self.assertIn(build.money(annual["monthly_cents"] * 12, annual["currency"]) + " base upfront", yearly)
        self.assertIn(build.money(annual["renewal_cents"], annual["currency"]) + "/mo", yearly)
        self.assertIn("Checkout total unverified", yearly)
        self.assertIn("Public IPv4 unverified", yearly)

        lightsail = (DIST / "deals/aws-lightsail/index.html").read_text(encoding="utf-8")
        ipv6 = re.search(r'<article class="deal-plan" id="lightsail-v6".*?</article>', lightsail, re.S)[0]
        self.assertIn("Hourly, up to a monthly cap", ipv6)
        self.assertIn("<dt>First payment</dt><dd>Unverified", ipv6)
        self.assertIn("<dt>Renewal price</dt><dd>Unverified</dd>", ipv6)
        self.assertIn("IPv6 only. No public IPv4.", ipv6)

    def test_adsense_seller_record(self):
        publisher = scraper.parse_config(build.CONFIG_PATH)["site"]["adsense_publisher"]
        self.assertEqual((DIST / "ads.txt").read_text(encoding="utf-8"),
                         f"google.com, {publisher}, DIRECT, f08c47fec0942fa0\n")

    def test_affiliate_ads_are_labeled_and_limited_to_home_and_compare(self):
        site = scraper.parse_config(build.CONFIG_PATH)["site"]
        placements = {
            "index.html": {"home-ad-title": site.get("comparison_ad_url")},
            "compare.html": {
                "comparison-ad-title": site.get("comparison_ad_url"),
                "comparison-tool-ad-title": site.get("comparison_tool_ad_url"),
            },
        }
        for page in DIST.rglob("*.html"):
            html = page.read_text(encoding="utf-8")
            expected = {
                heading: url for heading, url in placements.get(page.relative_to(DIST).as_posix(), {}).items()
                if url
            }
            slots = re.findall(r'<aside[^>]*aria-labelledby="([^"]+-ad-title)">(.*?)</aside>', html, re.S)
            self.assertCountEqual([heading for heading, _ in slots], expected, page)
            for heading, slot in slots:
                self.assertIn("Advertisement", slot)
                self.assertIn("may earn a commission", slot)
                url = build.clean(expected[heading])
                self.assertIn(f'href="{url}" rel="sponsored nofollow"', slot)
                self.assertLess(html.index("</table>"), html.index(f'aria-labelledby="{heading}"'))

    def test_price_order_and_coverage(self):
        snapshot = json.loads((DIST / "prices.json").read_bytes())
        self.assertEqual(len(snapshot["plans"]), 12)
        self.assertEqual(len({p["provider"] for p in snapshot["plans"]}), 8)
        plans = sorted(snapshot["plans"], key=lambda p: (usd_cents(p, snapshot), p["provider"]))
        featured = {}
        for p in plans:
            if p["slug"] in FEATURED:
                featured.setdefault(p["slug"], p)
        for page, expected, keyword in [("index", list(featured.values()), "cheap vps"),
                                         ("compare", plans, "vps price comparison")]:
            html = (DIST / f"{page}.html").read_text(encoding="utf-8")
            for tag in ("title", "h1"):
                self.assertIn(keyword, re.search(f"<{tag}>(.*?)</{tag}>", html)[1].lower())
            rows = re.findall(r'<tr role="row" data-gb=.*?</tr>', html, re.S)
            self.assertEqual(len(rows), len(expected))
            for row, plan in zip(rows, expected):
                for key in ("provider", "source_url", "transfer", "ipv4", "disk", "memory"):
                    self.assertIn(plan[key], unescape(row))
                self.assertIn(build.money(plan["monthly_cents"], plan["currency"]), row)

    def test_direct_permanent_redirects(self):
        rules = {}
        for line in (DIST / "_redirects").read_text().splitlines():
            old, new, status = line.split()
            self.assertNotIn(old, self.paths | set(rules))
            self.assertIn(new, self.paths)
            self.assertEqual(status, "301")
            rules[old] = new
        self.assertEqual(len(rules), 31)
        self.assertEqual(rules["/index.html"], "/")
        self.assertEqual(rules["/compare.html"], "/compare")
        for slug in FEATURED:
            old = f"/deals/{slug}-{build.LEGACY[slug]}"
            for suffix in ("", ".html"):
                self.assertEqual(rules[old + suffix], build.deal_path(slug))


if __name__ == "__main__":
    unittest.main()
