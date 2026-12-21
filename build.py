# ::ILANG [TYPE:script][PROJECT:vps-deals][LANG:zh]
# ::ROLE 读取 data/offers.json 和 .ilang/site.ilang 生成静态站 site/
# ::BOUNDARY 只渲染已抓取事实 不补写未验证价格或有效期 不编优惠
# ::CONFIG 品牌 细分 域名 厂商清单来自 .ilang/site.ilang
# ::OUTPUT index provider deal compare sitemap robots og图

from __future__ import annotations

import html
import json
import re
import shutil
import struct
import zlib
from decimal import Decimal
from html import escape
from datetime import datetime
from pathlib import Path
from string import Template
from urllib.parse import urlsplit

from plans import FX, ALIBABA_SPECS
from scraper import parse_config
from structured import breadcrumb_json_ld, is_expired, item_list_json_ld, offer_json_ld

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / ".ilang" / "site.ilang"
DATA_PATH = ROOT / "data" / "offers.json"
TEMPLATE_DIR = ROOT / "templates"
SITE_DIR = ROOT / "site"
OG_SUBDIR = "og"
OG_WIDTH = 1200
OG_HEIGHT = 630


# ---------------------------------------------------------------- og 图字体
# 5x7 点阵大写字体，纯标准库绘制，运行时零依赖零推理
FONT: dict[str, str] = {
    "A": ".###./#...#/#...#/#####/#...#/#...#/#...#",
    "B": "####./#...#/#...#/####./#...#/#...#/####.",
    "C": ".####/#..../#..../#..../#..../#..../.####",
    "D": "####./#...#/#...#/#...#/#...#/#...#/####.",
    "E": "#####/#..../#..../####./#..../#..../#####",
    "F": "#####/#..../#..../####./#..../#..../#....",
    "G": ".####/#..../#..../#..##/#...#/#...#/.####",
    "H": "#...#/#...#/#...#/#####/#...#/#...#/#...#",
    "I": "#####/..#../..#../..#../..#../..#../#####",
    "J": "..###/...#./...#./...#./...#./#..#./.##..",
    "K": "#...#/#..#./#.#../##.../#.#../#..#./#...#",
    "L": "#..../#..../#..../#..../#..../#..../#####",
    "M": "#...#/##.##/#.#.#/#...#/#...#/#...#/#...#",
    "N": "#...#/##..#/#.#.#/#..##/#...#/#...#/#...#",
    "O": ".###./#...#/#...#/#...#/#...#/#...#/.###.",
    "P": "####./#...#/#...#/####./#..../#..../#....",
    "Q": ".###./#...#/#...#/#...#/#.#.#/#..#./.##.#",
    "R": "####./#...#/#...#/####./#.#../#..#./#...#",
    "S": ".####/#..../#..../.###./....#/....#/####.",
    "T": "#####/..#../..#../..#../..#../..#../..#..",
    "U": "#...#/#...#/#...#/#...#/#...#/#...#/.###.",
    "V": "#...#/#...#/#...#/#...#/#...#/.#.#./..#..",
    "W": "#...#/#...#/#...#/#.#.#/#.#.#/##.##/#...#",
    "X": "#...#/#...#/.#.#./..#../.#.#./#...#/#...#",
    "Y": "#...#/#...#/.#.#./..#../..#../..#../..#..",
    "Z": "#####/....#/...#./..#../.#.../#..../#####",
    "0": ".###./#...#/#..##/#.#.#/##..#/#...#/.###.",
    "1": "..#../.##../..#../..#../..#../..#../.###.",
    "2": ".###./#...#/....#/...#./..#../.#.../#####",
    "3": "#####/...#./..#../...#./....#/#...#/.###.",
    "4": "...#./..##./.#.#./#..#./#####/...#./...#.",
    "5": "#####/#..../####./....#/....#/#...#/.###.",
    "6": "..##./.#.../#..../####./#...#/#...#/.###.",
    "7": "#####/....#/...#./..#../.#.../.#.../.#...",
    "8": ".###./#...#/#...#/.###./#...#/#...#/.###.",
    "9": ".###./#...#/#...#/.####/....#/...#./.##..",
    " ": "...../...../...../...../...../...../.....",
    "-": "...../...../...../#####/...../...../.....",
    ".": "...../...../...../...../...../.##../.##..",
    ",": "...../...../...../...../.##../.##../.#...",
    "/": "....#/....#/...#./..#../.#.../#..../#....",
    ":": "...../.##../.##../...../.##../.##../.....",
    "&": ".##../#..#./#..#./.##../#.#.#/#..#./.##.#",
    "$": "..#../.####/#.#../.###./..#.#/####./..#..",
    "+": "...../..#../..#../#####/..#../..#../.....",
    "!": "..#../..#../..#../..#../..#../...../..#..",
    "'": "..#../..#../...../...../...../...../.....",
    "(": "...#./..#../.#.../.#.../.#.../..#../...#.",
    ")": ".#.../..#../...#./...#./...#./..#../.#...",
    "=": "...../...../#####/...../#####/...../.....",
}

BG = (15, 118, 110)
BG_DEEP = (13, 100, 94)
INK = (255, 255, 255)
INK_SOFT = (204, 251, 241)
ACCENT = (180, 83, 9)


def clean(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


def load_template(name: str) -> Template:
    return Template((TEMPLATE_DIR / name).read_text(encoding="utf-8"))


def parse_disclosure(path: Path) -> str:
    """联盟声明文案从 site.ilang 的 AFFILIATE 节读，不硬编码在代码里。"""
    match = re.search(r"^\s*disclosure:\s*(.+?)\s*$", path.read_text(encoding="utf-8"), re.M)
    return match.group(1) if match else ""


def has_affiliate_link(offers: list[dict]) -> bool:
    """offer_url 与 source_url 不一致，说明这一条挂的是联盟链接。"""
    return any(str(o.get("offer_url", "")) != str(o.get("source_url", "")) for o in offers)


# ------------------------------------------------------------- og 图生成器
def _new_canvas(color: tuple[int, int, int]) -> bytearray:
    return bytearray(bytes(color)) * (OG_WIDTH * OG_HEIGHT)


def _fill(canvas: bytearray, x: int, y: int, w: int, h: int, color: tuple[int, int, int]) -> None:
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(OG_WIDTH, x + w), min(OG_HEIGHT, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    row = bytes(color) * (x1 - x0)
    for yy in range(y0, y1):
        start = (yy * OG_WIDTH + x0) * 3
        canvas[start:start + len(row)] = row


def _text_width(text: str, scale: int) -> int:
    return max(0, len(text) * 6 * scale - scale)


def _draw_text(canvas: bytearray, text: str, x: int, y: int, scale: int, color: tuple[int, int, int]) -> int:
    cursor = x
    for char in text.upper():
        rows = FONT.get(char, FONT[" "]).split("/")
        for ry, row in enumerate(rows):
            for rx, cell in enumerate(row):
                if cell == "#":
                    _fill(canvas, cursor + rx * scale, y + ry * scale, scale, scale, color)
        cursor += 6 * scale
    return cursor - x - scale


def _truncate(text: str, scale: int, max_width: int) -> str:
    if _text_width(text, scale) <= max_width:
        return text
    allowed = max(1, (max_width + scale) // (6 * scale))
    clipped = text[:allowed].rstrip()
    if " " in clipped and text[allowed:allowed + 1] not in (" ", ""):
        clipped = clipped.rsplit(" ", 1)[0]  # 断在词边界，不要切半个词
    return clipped.rstrip(" -/:,")


def _wrap(text: str, scale: int, max_width: int, max_lines: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if _text_width(candidate, scale) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
        if len(lines) == max_lines:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    if not lines:
        lines = [""]
    lines[-1] = _truncate(lines[-1], scale, max_width)
    return lines


def _encode_png(canvas: bytearray) -> bytes:
    raw = bytearray()
    stride = OG_WIDTH * 3
    for y in range(OG_HEIGHT):
        raw.append(0)
        raw += canvas[y * stride:(y + 1) * stride]

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", OG_WIDTH, OG_HEIGHT, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def render_og_image(brand: str, headline: str, subline: str, footer: str) -> bytes:
    canvas = _new_canvas(BG)
    _fill(canvas, 0, 0, OG_WIDTH, 18, ACCENT)
    _fill(canvas, 0, OG_HEIGHT - 120, OG_WIDTH, 120, BG_DEEP)

    pad = 72
    max_width = OG_WIDTH - pad * 2
    _draw_text(canvas, _truncate(brand, 6, max_width), pad, 68, 6, INK_SOFT)

    lines = _wrap(headline, 8, max_width, 2)
    y = 220
    for line in lines:
        _draw_text(canvas, line, pad, y, 8, INK)
        y += 8 * 7 + 34

    _draw_text(canvas, _truncate(subline, 4, max_width), pad, 470, 4, INK_SOFT)
    _draw_text(canvas, _truncate(footer, 3, max_width), pad, 550, 3, INK_SOFT)
    return _encode_png(canvas)


# ------------------------------------------------------------------ 结构化数据
def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(line.rstrip() for line in content.splitlines()) + "\n", encoding="utf-8", newline="\n")


def write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


LEGACY = {
    "aws-lightsail": "aws-lightsail-amazon-lightsail-pricing",
    "alibaba-cloud": "ecs-alibaba-cloud-ecs-elastic-compute-service-ecs-elastic-secure-cloud-servers-alibaba-cloud",
    "atlantic-net": "atlantic-net-high-performance-cloud-vps-hosting-with-full-root-control",
    "hetzner": "hetzner-affordable-cloud-hosting-services",
    "ionos": "ionos-vps-hosting-virtual-private-servers",
    "ovhcloud": "ovhcloud-vps",
    "scalahosting": "scalahosting-managed-cloud-hosting",
}


def provider_path(slug):
    return "/providers/alibaba-cloud-ecs" if slug == "alibaba-cloud" else f"/providers/{slug}"


def usd_cents(plan, snapshot):
    multiplier = Decimal(snapshot["eur_usd"]["rate"]) if plan.get("currency") == "EUR" else 1
    return round(plan["monthly_cents"] * multiplier)


def money(amount, currency="USD"):
    symbol = "€" if currency == "EUR" else "$"
    return f"{symbol}{amount // 100}.{amount % 100:02d}"


def deal_path(slug):
    return f"/deals/{slug}/"


def memory_gb(value):
    count, unit = re.fullmatch(r"([\d.]+)\s*(MB|MiB|GB|GiB)", value).groups()
    return float(count) * {"MB": 1e6, "MiB": 2**20, "GB": 1e9, "GiB": 2**30}[unit] / 1e9


def comparison_metadata(item, price):
    kind = item["kind"]
    term = item["term_months"]
    if not item.get("price"):
        billing = "Check pricing and billing with the provider."
    elif term == 12:
        total = money(item["monthly_cents"] * term, item["currency"])
        billing = f"Annual prepayment. {total} for the first year at the listed rate."
        if item.get("renewal_cents"):
            renewal = money(item["renewal_cents"], item["currency"])
            billing += f" Renews at {renewal}/mo."
    elif kind == "From":
        billing = "Starting price. Confirm the billing term and upfront total at checkout."
    elif kind == "On demand":
        billing = "Usage-based billing. The displayed rate is a monthly equivalent."
    elif kind == "Excl. VAT":
        billing = "Price excludes VAT. Check the payable total at checkout."
    elif kind == "Monthly" and term == 1:
        billing = "Monthly pricing. No annual prepayment."
    else:
        billing = "Check the billing term with the provider."
    attributes = {
        "monthly": "1" if item.get("price") and term == 1 and kind == "Monthly" else "0",
        "verified-price": price if item.get("price") else "",
        "plan-label": f'{item["provider"]} · {item["plan"]}',
        "billing": billing,
    }
    return "".join(f' data-{name}="{clean(value)}"' for name, value in attributes.items())


def render_row(item, snapshot, link, compare=False):
    fields = {k: escape(str(v)) for k, v in item.items()}
    name = fields["provider"]
    slug = fields["slug"]
    label = f'<a href="{deal_path(slug)}">{name}</a>' if link and not item["comparison_only"] else name
    price = money(item["monthly_cents"], item["currency"]) if item.get("price") else "Unverified"
    note = fields["kind"]
    if note == "From":
        note = "Starting price"
    if item.get("price") and item.get("currency") == "EUR":
        note = f"≈ {money(usd_cents(item, snapshot))} excl. VAT"
    if item.get("price") and item["term_months"] == 12:
        note = f'Annual · renews at {money(item["renewal_cents"])}/mo'
    if is_expired(item):
        price, note = "Expired", "Check source"
    note_class = "monthly" if note == "Monthly" else "terms"
    specs = [("RAM", fields["memory"]), ("CPU", fields["vcpu"]), ("Storage", fields["disk"]),
             ("Traffic / speed", fields["transfer"]), ("IPv4", fields["ipv4"])]
    cells = "".join(f'<td role="cell" class="spec"><span aria-hidden="true">{key}</span>{value}</td>'
                    for key, value in specs)
    rel = ' rel="sponsored nofollow noopener"' if item["offer_url"] != item["source_url"] else ""
    details = comparison_metadata(item, price) if compare else ""
    return f"""<tr role="row" data-gb="{memory_gb(item['memory'])}" data-term="{fields['term_months']}" data-ipv4="{fields['ipv4']}"{details}>
       <th scope="row" role="rowheader">{label}<small>{fields['plan']}</small></th>
       <td role="cell" class="price">{price}<small class="{note_class}">{note}</small></td>
       {cells}
       <td role="cell" class="source-cell"><a href="{fields['offer_url']}"{rel} aria-label="Official pricing for {name} {fields['plan']}">Source <span aria-hidden="true">↗</span></a></td>
     </tr>"""


def table(plans, snapshot, caption, link=True, compare=False):
    rows = "\n".join(render_row(p, snapshot, link, compare) for p in plans)
    return load_template("table.html").substitute(caption=caption, rows=rows,
                    order=' <span aria-hidden="true">↑</span>' if len(plans) > 1 else "")


def home_price_summary(featured):
    def rate(plan):
        if plan is None:
            return '<p class="price-summary-note">No verified price</p>'
        amount = money(plan["monthly_cents"], plan["currency"])
        note = [plan["provider"]]
        note.append(plan["plan"] if plan["ipv4"] == "Included" else plan["ipv4"])
        if plan["term_months"] == 12:
            note.append("annual prepay")
        elif plan["kind"] != "Monthly":
            note.append(plan["kind"])
        return (f'<p class="price-summary-rate"><strong>{clean(amount)}</strong><span>/mo</span></p>'
                f'<p class="price-summary-note">{" · ".join(map(clean, note))}</p>')

    ipv4 = next((plan for plan in featured if plan["ipv4"] == "Included"), None)
    monthly = [
        f'<li><a href="{deal_path(plan["slug"])}">{clean(plan["provider"])}</a></li>'
        for plan in featured if plan["term_months"] == 1 and plan["kind"] == "Monthly"
    ]
    return load_template("price-summary.html").substitute(
        lowest=rate(next(iter(featured), None)),
        lowest_ipv4=rate(ipv4),
        monthly=(f'<ul class="price-summary-options">{"".join(monthly)}</ul>' if monthly
                 else '<p class="price-summary-note">No verified monthly plans</p>'),
    )


def render_deal_plan(plan, guide):
    currency = plan["currency"]
    term = plan["term_months"]
    kind = plan["kind"]
    priced = plan.get("price") and not is_expired(plan)
    listed = money(plan["monthly_cents"], currency) if priced else "Unverified"
    rate_label = "Listed monthly rate"
    cycle = "Unverified"
    first = "Unverified"
    first_note = ""
    renewal = "Unverified"
    renewal_note = ""

    if priced:
        if guide.get("deal_payment_cycle"):
            cycle = guide["deal_payment_cycle"]
            rate_label = "Monthly instance cap"
            first_note = "Depends on usage and other charges."
        elif kind == "First year" and term == 12:
            cycle = "12 months prepaid"
            rate_label = "First-year monthly equivalent"
            first = money(plan["monthly_cents"] * term, currency) + " base upfront"
            first_note = "Before tax and add-ons. Checkout total unverified."
        elif kind == "Monthly" and term == 1:
            cycle = "Monthly"
        elif kind == "From":
            rate_label = "Monthly starting price"
            first_note = "Confirm the charge at checkout."
        elif kind == "On demand":
            cycle = "On demand"
            rate_label = "Monthly equivalent"
            first_note = "Depends on usage and other charges."
        if kind == "Excl. VAT":
            rate_label += " excl. VAT"
        if plan.get("renewal_cents"):
            renewal = money(plan["renewal_cents"], currency) + "/mo"
            if term == 12:
                annual = money(plan["renewal_cents"] * term, currency)
                renewal_note = f"{annual} per year at that rate, before tax."
        listed += "/mo"
    elif is_expired(plan):
        listed = "Expired"

    ip = {
        "Included": "Public IPv4 included",
        "IPv6 only": "IPv6 only. No public IPv4.",
    }.get(plan["ipv4"], "Public IPv4 unverified")
    fields = {
        "plan_id": plan["id"], "plan": plan["plan"], "price": listed, "rate_label": rate_label,
        "cycle": cycle, "first": first, "first_note": first_note, "renewal": renewal,
        "renewal_note": renewal_note, "ip": ip, "memory": plan["memory"], "cpu": plan["vcpu"],
        "disk": plan["disk"], "transfer": plan["transfer"], "offer_url": plan["offer_url"],
    }
    fields = {name: clean(value) for name, value in fields.items()}
    rel = ' rel="sponsored nofollow noopener"' if plan["offer_url"] != plan["source_url"] else ""
    return load_template("deal-plan.html").substitute(
        fields, link_rel=rel,
        first_detail=f"<small>{fields['first_note']}</small>" if first_note else "",
        renewal_detail=f"<small>{fields['renewal_note']}</small>" if renewal_note else "",
    )


def fx_note(snapshot):
    fx = snapshot["eur_usd"]
    return (f'USD unless marked €. Euro prices use <a href="{escape(fx["source"])}">'
            f'€1 ≈ ${escape(fx["rate"])} on {fx["date"]}</a> for sorting. Taxes may vary.')


def redirects():
    rules = {"/index.html": "/", "/index": "/", "/compare.html": "/compare"}
    for slug, legacy in LEGACY.items():
        path = deal_path(slug)
        old = f"/deals/{slug}-{legacy}"
        rules[old] = rules[old + ".html"] = path
        rules[path + "index.html"] = path
        rules[provider_path(slug) + ".html"] = provider_path(slug)
    return "".join(f"{old} {new} 301\n" for old, new in rules.items())


def main():
    config = parse_config(CONFIG_PATH)
    site = config["site"]
    providers = {p.slug: p for p in config["providers"]}
    base = site["domain"].rstrip("/")
    brand, niche = site["brand"], site["niche"]
    guides = json.loads((TEMPLATE_DIR / "guides.json").read_text(encoding="utf-8"))
    articles = json.loads((TEMPLATE_DIR / "articles.json").read_text(encoding="utf-8"))
    slugs = {article["slug"] for article in articles}
    if len(slugs) != len(articles) or len({article["keyword"] for article in articles}) != len(articles):
        raise ValueError("Duplicate article slug or target keyword")
    if any(not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) for slug in slugs):
        raise ValueError("Invalid article slug")
    snapshot = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    checked = datetime.fromisoformat(snapshot["generated_at"])
    fx = snapshot["eur_usd"]
    if fx["source"] != FX or not 0 < Decimal(fx["rate"]) < 10:
        raise ValueError("Unexpected FX source or rate")
    plans = []
    for p in snapshot["offers"]:
        provider = providers.get(p["slug"])
        if not provider:
            continue
        if p["source_url"] != provider.source_url or p["provider"] != provider.name:
            raise ValueError("Provider configuration changed. Run scraper.py first.")
        if "spec_source" in p and p["spec_source"] != ALIBABA_SPECS:
            raise ValueError("Invalid specification URL")
        if p.get("price") and (Decimal(p["price"]) * 100 != p["monthly_cents"]
                or p["monthly_cents"] <= 0 or p["currency"] not in ("USD", "EUR")):
            raise ValueError("Invalid price")
        p.update(offer_url=provider.affiliate_url or provider.source_url,
                 comparison_only=provider.comparison_only)
        if is_expired(p):
            p["status"] = "expired"
        plans.append(p)
    if {p["slug"] for p in plans} != providers.keys() or len({p["id"] for p in plans}) != len(plans):
        raise ValueError("Missing provider or duplicate plans")
    plans.sort(key=lambda p: (is_expired(p), not p.get("price"),
                              usd_cents(p, snapshot) if p.get("price") else 0, p["provider"]))
    live = [p for p in plans if not is_expired(p)]
    cheapest = {}
    for p in live:
        if not p["comparison_only"] and p.get("price"):
            cheapest.setdefault(p["slug"], p)
    featured = list(cheapest.values())
    urls = []
    copy = {k: clean(v) for k, v in site.items()}
    facts = fx_note(snapshot)
    disclosure = parse_disclosure(CONFIG_PATH)
    tags = (("mitgo-verification", site.get("mitgo_verification", "")),
            ("commission-factory-verification", site.get("commission_factory_verification", "")))
    for marker, value in tags:
        if value and not re.fullmatch(r"[A-Za-z0-9_-]{32,36}", value):
            raise ValueError(f"Invalid {marker} marker")
    verification = "".join(f'  <meta name="{key}" content="{clean(value)}">\n' for key, value in tags if value)

    def page(path, title, heading, intro, description, content, og, schema, rows, updated=None,
             bill="", guides=""):
        url = base + path
        urls.append(url)
        image = f"/og/{og}.png"
        date = updated or checked.date()
        date_label = date.strftime("%b %d, %Y")
        write_bytes(SITE_DIR / image[1:], render_og_image(brand, heading, date_label, base.split("://")[-1]))
        ld = "\n".join('<script type="application/ld+json">' +
                       json.dumps(item, ensure_ascii=False).replace("<", "\\u003c") + "</script>" for item in schema)
        layout = "home" if path == "/" else ""
        if path.startswith("/guides/"):
            layout = "story"
        stylesheet = ""
        if path == "/compare":
            stylesheet = '/comparison.css'
        elif path.startswith("/deals/"):
            stylesheet = '/deal.css'
        elif layout:
            stylesheet = '/reading.css'
        out = load_template("base.html").substitute(
            title=clean(f"{title} | {brand}"), headline=clean(heading), subheading=clean(intro),
            description=clean(description), canonical=clean(url), og_url=clean(url), og_image=clean(base + image),
            og_site_name=clean(brand), brand=clean(brand), json_ld=ld, content=content + guides,
            body_class=f' class="{layout}"' if layout else "",
            extra_style=f'\n  <link rel="stylesheet" href="{stylesheet}">' if stylesheet else "",
            guides_nav='\n        <a href="#guides">Guides</a>' if guides else "",
            bill=bill,
            home_active=' aria-current="page"' if path == "/" else "",
            compare_active=' aria-current="page"' if path == "/compare" else "",
            script='<script defer src="/compare.js"></script>' if path == "/compare" else "",
            disclosure=f'<p class="disclosure">{clean(disclosure)}</p>' if has_affiliate_link(rows) else "",
            date_kind="Updated" if updated else "Checked", verified=date.isoformat(), verified_label=date_label)
        if path == "/":
            out = out.replace("<head>\n", "<head>\n" + verification, 1)
        write(SITE_DIR / (path[1:] + ("index.html" if path.endswith("/") else ".html")), out)

    def links(rows):
        return item_list_json_ld([(p["title"], p["source_url"] if p["comparison_only"]
                                  else base + deal_path(p["slug"])) for p in rows])

    def affiliate_ad(placement, heading_id):
        ad_url = site.get(f"{placement}_url")
        if not ad_url:
            return ""
        target = urlsplit(ad_url)
        if target.scheme != "https" or not target.hostname or target.username is not None:
            raise ValueError("Invalid affiliate advertisement URL")
        return load_template("compare-ad.html").substitute(
            ad_heading_id=heading_id,
            ad_title=copy[f"{placement}_title"], ad_description=copy[f"{placement}_description"],
            ad_url=copy[f"{placement}_url"], ad_cta=copy[f"{placement}_cta"])

    for key in ("title", "description", "subheading"):
        site[key] = site[key].replace("$providers", str(len(featured)))
    home = home_price_summary(featured) + table(featured, snapshot, clean(site["headline"]))
    latest = sorted(articles, key=lambda article: article["updated"], reverse=True)

    def guide_links(current=None):
        entries = [article for article in latest if article["slug"] != current]
        if not entries:
            return ""
        if current:
            entries = entries[:3]
        items = "".join(
            f'<li><a href="/guides/{a["slug"]}/">{clean(a["title"])}</a></li>' for a in entries
        )
        heading = "More buying guides" if current else "Buying guides"
        return (f'<section id="guides" aria-labelledby="guides-heading">'
                f'<h2 id="guides-heading">{heading}</h2><ul>{items}</ul></section>')

    home += load_template("index.html").substitute(
        copy, count=len(live), fx_note=facts, ad=affiliate_ad("comparison_ad", "home-ad-title"))
    page("/", site["title"], site["headline"],
         site["subheading"], site["description"], home, "index", [links(featured)], featured, guides=guide_links())
    compare = load_template("filters.html").substitute()
    compare += table(live, snapshot, clean(site["comparison_title"]), compare=True)
    windows_guide = ""
    if "cheap-windows-vps" in slugs:
        windows_guide = """<h2>How do Windows licenses change the bill?</h2>
          <p>Check whether Windows is included before comparing a Windows plan with a Linux rate.</p>
          <figure class="cost-figure">
            <img src="/windows-vps-checkout.webp" width="1200" height="740"
              alt="Example: a $22 monthly Windows bundle plus $4 monthly backups totals $312 for the first year."
              loading="lazy">
            <figcaption><a href="/guides/cheap-windows-vps/">See the Windows VPS first-year cost breakdown</a>.</figcaption>
          </figure>"""
    compare += load_template("compare.html").substitute(fx_note=facts, windows_guide=windows_guide)
    for placement in ("comparison_ad", "comparison_tool_ad"):
        compare += affiliate_ad(placement, placement.replace("_", "-") + "-title")
    page("/compare", site["comparison_title"], site["comparison_title"], site["comparison_description"],
         site["comparison_description"], compare, "compare", [links(live)], live)

    for slug, provider in providers.items():
        if provider.comparison_only:
            continue
        rows = [p for p in plans if p["slug"] == slug]
        first = cheapest.get(slug)
        name = provider.name
        detail, guide = deal_path(slug), provider_path(slug)
        notes = guides[slug]
        fields = {k: clean(v) for k, v in notes.items()}
        note = f'<p>Source checked at {clean(rows[0]["fetched_at"])}.</p>'
        intro = "" if first else "Check the provider for current availability."
        if notes.get("deal_billing_source"):
            note += f'<p><a href="{clean(notes["deal_billing_source"])}">Read the provider’s billing rules</a>.</p>'
        if first:
            if first.get("spec_source"):
                note += f'<p><a href="{clean(first["spec_source"])}">Verify the network and IPv4 specification</a> for {clean(first["id"])}.</p>'
            if first["currency"] == "EUR":
                note += f"<p>{facts}</p>"
        details = '<div class="deal-plans">' + "".join(render_deal_plan(p, notes) for p in rows) + '</div>'
        details += load_template("deal.html").substitute(fields, provider=guide, name=clean(name), note=note)
        title = f"{name} {site['deal_title']}"
        crumbs = breadcrumb_json_ld([("Home", base + "/"), (name, base + guide), (title, base + detail)])
        page(detail, title, title, intro, name + " VPS. " + notes["summary"], details,
             "deal-" + slug, [offer_json_ld(p, base + detail) for p in rows] + [crumbs], rows)
        service = {"@context": "https://schema.org", "@type": "Service", "name": name + " VPS",
                   "serviceType": niche, "url": base + guide,
                   "provider": {"@type": "Organization", "name": name, "url": provider.homepage}}
        priced = [p for p in rows if not is_expired(p) and p.get("price")]
        if priced:
            service["offers"] = {"@type": "AggregateOffer", "lowPrice": priced[0]["price"],
                                 "highPrice": priced[-1]["price"], "priceCurrency": priced[0]["currency"],
                                 "offerCount": len(priced)}
        content = load_template("provider.html").substitute(fields, path=detail, name=clean(name),
                                                              source=clean(provider.source_url))
        if priced:
            content += f'<p class="fine">Tracked monthly rates start at {clean(first["currency"])} {clean(first["price"])}.</p>'
        title = f"{name} {site['provider_title']}"
        page(guide, title, title, notes["summary"], notes["summary"], content,
             "provider-" + guide.split("/")[-1], [service], [])

    for slug, title, description, updated_on in (
        ("methodology", "How we compare VPS plans", "How VPSVector verifies prices, compares bills, and handles corrections.", site["methodology_updated"]),
        ("privacy", "Privacy policy", "How VPSVector uses site data and how to contact us about your privacy.", site["privacy_updated"]),
        ("imprint", "Site operator", "Who operates VPSVector and how to reach them.", site["imprint_updated"]),
    ):
        path = "/" + slug
        content = load_template(slug + ".html").substitute(copy)
        schema = {"@context": "https://schema.org", "@type": "WebPage", "name": title, "url": base + path}
        page(path, title, title, description, description, content, slug, [schema], [],
             updated=datetime.fromisoformat(updated_on).date())

    for article in articles:
        slug = article["slug"]
        path = f"/guides/{slug}/"
        title = article["title"]
        updated = datetime.fromisoformat(article["updated"]).date()
        content = (TEMPLATE_DIR / f"article-{slug}.html").read_text(encoding="utf-8")
        for image in article["images"]:
            if not re.fullmatch(r"[a-z0-9-]+\.webp", image):
                raise ValueError(f"Invalid article image name: {image}")
            shutil.copyfile(TEMPLATE_DIR / image, SITE_DIR / image)
        schema = {"@context": "https://schema.org", "@type": "Article", "headline": title,
                  "url": base + path, "description": article["description"],
                  "datePublished": article["published"], "dateModified": updated.isoformat(),
                  "author": {"@type": "Organization", "name": brand, "url": base + "/"}}
        bill = ""
        if article.get("breakdown"):
            breakdown = article["breakdown"]
            line_items = "".join(
                f'<div><dt>{clean(label)}</dt><dd>{clean(amount)}</dd></div>'
                for label, amount in breakdown["items"]
            )
            bill = (f'  <div class="bill"><p>{clean(breakdown["caption"])}</p>'
                    f'<dl>{line_items}</dl></div>\n    ')
        page(path, title, title, article["answer"], article["description"], content,
             "guide-" + slug, [schema], [], updated=updated, bill=bill, guides=guide_links(slug))

    for asset in ("style.css", "compare.js", "comparison.css", "reading.css", "server-stack.webp", "deal.css"):
        shutil.copyfile(TEMPLATE_DIR / asset, SITE_DIR / asset)
    adsense_publisher = site["adsense_publisher"]
    if not re.fullmatch(r"pub-[0-9]{16}", adsense_publisher):
        raise ValueError("Invalid AdSense publisher ID")
    write(SITE_DIR / "ads.txt", f"google.com, {adsense_publisher}, DIRECT, f08c47fec0942fa0\n")
    write(SITE_DIR / "prices.json", json.dumps({"verified_on": checked.date().isoformat(),
          "eur_usd": fx, "plans": plans}, ensure_ascii=False, indent=2) + "\n")
    write(SITE_DIR / "_redirects", redirects())
    sitemap = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    sitemap.extend(f"  <url><loc>{clean(url)}</loc></url>" for url in urls)
    write(SITE_DIR / "sitemap.xml", "\n".join(sitemap + ["</urlset>", ""]))
    write(SITE_DIR / "robots.txt", f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n")
    print(f"Built {len(urls)} pages with {len(live)} active price records")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
