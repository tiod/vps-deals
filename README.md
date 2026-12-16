# VPSVector

The [homepage](https://vpsvector.com/) lists the lowest tracked monthly rate for each featured provider. The [comparison page](https://vpsvector.com/compare) includes other plans and filters for memory, IPv4 and annual commitments.

## How it works

1. `scraper.py` reads `.ilang/site.ilang`.
2. It fetches each provider's public page when `robots.txt` allows it.
3. It writes the facts it could actually verify to `data/offers.json`.
4. `build.py` reads `.ilang/site.ilang` and `data/offers.json`.
5. It generates `site/` — HTML pages, canonical tags, JSON-LD, `sitemap.xml`, `robots.txt`, and
   1200x630 social preview images in `site/og/`.
6. `scraper.py` writes `data/social_queue.json` with at most one newly discovered, explicitly
   discounted offer for human review on GitHub. It never posts automatically and never infers a
   discount from two prices.

No runtime API keys, server, database, paid inference, or third-party packages are required —
Python standard library only.

## Data honesty rules

- A price is written only when the scraper can read it off the provider's own page. Otherwise the
  `price` field is omitted from the page **and** from the structured data.
- When `valid_until` has passed, the offer is marked expired: the page shows an expired badge, the
  JSON-LD switches to `OutOfStock`, and `priceValidUntil` is dropped rather than left in the past.
- Every offer page lists its `source_url` and `fetched_at`, so any number on the site can be traced
  back to the page it came from and the moment it was read.

## Providers currently tracked

Read from `.ilang/site.ilang` — that file, not this list, is the source of truth:

IONOS, OVHcloud, Hetzner, ScalaHosting, AWS Lightsail, Atlantic.Net and Alibaba Cloud Simple Application Server appear on the homepage. DigitalOcean is listed in COMPARISON_ONLY.

The scraper checks named tariffs and preserves the last successful snapshot when a page changes or a provider is unavailable. Review changes against the official sources before updating an affected record. Keep original currencies and payment terms. The dated EUR/USD quote is used only to sort and annotate euro prices.

## Local run

```bash
python scraper.py
python build.py
python test_site.py
python preview.py
```

Open http://127.0.0.1:8000/ for local extensionless paths and redirects.

## Changing the site

Edit `.ilang/site.ilang`, not the code. Brand, niche, locale, domain, and the provider list are all
read from that file by both scripts. Add or remove a provider line, rerun the two commands, and the
generated site changes. A new provider needs a tariff parser in plans.py and a provider guide in templates/guides.json. Provider line format:

```
Name | homepage | offer page / sitemap / feed | affiliate link (blank = use the plain official URL)
```

## GitHub Actions

`.github/workflows/update.yml` runs every six hours and commits refreshed `data/offers.json` plus
`data/social_queue.json` and `site/` when anything changes. The repository must remain public so
its update history and source links are inspectable. X and Facebook publishing are intentionally
not enabled in this first version.

## Cloudflare Pages

The production branch is master. Keep the existing build command `python build.py` and output directory `site/`. Preserve verification tags from .ilang/site.ilang and the exact routes in site/_redirects. Verify the public Pages URL and the production site after release.

## Monetization

Only official affiliate programs with public terms (CJ, ShareASale, Impact and similar). Put the
affiliate link in the fourth field of a provider line in `.ilang/site.ilang`; leave it blank until
you are approved and the site falls back to the provider's plain public URL.

Affiliate links are marked `rel="sponsored nofollow noopener"`. When at least one affiliate link is
present, `build.py` renders the disclosure text from the `AFFILIATE` section of `.ilang/site.ilang`
into every page footer. No affiliate link, no disclosure — the site does not claim a commission it
cannot earn.

Never: brand-bidding, cookie injection, or self-purchasing. The value of a site like this is the
years and trust behind it; one rule violation can reset years of accumulation.

Site rules are described with the I-Lang protocol in `.ilang/site.ilang`; protocol reference: ilang.ai.
