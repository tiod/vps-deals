# ::ILANG [TYPE:script][PROJECT:vps-deals][LANG:zh]
# ::ROLE 抓公开厂商页面并写 data/offers.json
# ::BOUNDARY 不编优惠 不编价格 不绕 robots.txt 不抓登录内容
# ::CONFIG 只从 .ilang/site.ilang 读取品牌和厂商清单

from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

from plans import FX, PARSERS, alibaba

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / ".ilang" / "site.ilang"
DATA_PATH = ROOT / "data" / "offers.json"
SOCIAL_QUEUE_PATH = ROOT / "data" / "social_queue.json"
USER_AGENT = "static-coupon-scraper/1.0"


def set_user_agent(domain: str) -> None:
    """用 site.ilang 里的域名拼 UA，避免把域名硬编码在代码里。"""
    global USER_AGENT
    domain = (domain or "").strip().rstrip("/")
    USER_AGENT = f"static-coupon-scraper/1.0 (+{domain})" if domain else "static-coupon-scraper/1.0"


@dataclass(frozen=True)
class Provider:
    name: str
    homepage: str
    source_url: str
    affiliate_url: str
    comparison_only: bool = False

    @property
    def slug(self):
        return re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")


def parse_config(path: Path) -> dict[str, object]:
    raw = path.read_text(encoding="utf-8")
    site: dict[str, str] = {}
    state_match = re.search(r"::STATE\{@SITE,\s*(.*?)\}", raw, re.S)
    if state_match:
        for key, value in re.findall(r"(\w+):([^,\}]+)", state_match.group(1)):
            site[key.strip()] = value.strip()

    providers: list[Provider] = []
    for key, value in re.findall(r"^::FACT\{key:([a-z_]+)\|value:([^{}|\n]+)\}$", raw, re.M):
        if key in site:
            raise ValueError(f"Duplicate site key: {key}")
        site[key] = value
    section = ""
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("::"):
            section = stripped.split("{", 1)[-1].split("|")[0].rstrip("}")
        elif section in ("PROVIDERS", "COMPARISON_ONLY") and "|" in stripped:
            fields = [p.strip() for p in stripped.split("|")]
            if len(fields) != 4 or not fields[2].startswith("https://"):
                raise ValueError(f"Invalid provider row: {line}")
            providers.append(Provider(*fields, comparison_only=section == "COMPARISON_ONLY"))
    if not providers or len({p.slug for p in providers}) != len(providers):
        raise ValueError("Missing or duplicate providers")
    return {"site": site, "providers": providers}


def allowed_by_robots(url: str) -> bool:
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    parser = RobotFileParser()
    try:
        with urlopen(Request(robots_url, headers={"User-Agent": USER_AGENT}), timeout=15) as response:
            parser.parse(response.read().decode("utf-8", errors="replace").splitlines())
    except HTTPError as exc:
        if exc.code == 404:
            return True
        raise
    return parser.can_fetch(USER_AGENT, url)


def fetch(url: str) -> str:
    if not allowed_by_robots(url):
        raise RuntimeError(f"robots.txt disallows {url}")
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xml;q=0.9,*/*;q=0.8"})
    with urlopen(request, timeout=25) as response:
        if urlparse(response.url).hostname != urlparse(url).hostname or not response.url.startswith("https://"):
            raise ValueError(f"Unexpected redirect from {url}")
        content_type = response.headers.get("content-type", "")
        charset = response.headers.get_content_charset() or "utf-8"
        body = response.read(1_500_000)
    if not any(kind in content_type for kind in ("html", "json", "xml", "text", "application/octet-stream")):
        raise RuntimeError(f"unsupported content type {content_type}")
    return body.decode(charset, errors="replace")


def scrape_provider(provider: Provider, fetched_at: str) -> list[dict]:
    extract = PARSERS[provider.slug]
    markup = fetch(provider.source_url)
    plans = list(extract(markup, fetch) if extract is alibaba else extract(markup))
    if not plans:
        raise ValueError("No verified plans")
    for plan in plans:
        amount = plan["monthly_cents"]
        if amount <= 0 or plan["vcpu"] <= 0 or plan["slug"] != provider.slug:
            raise ValueError("Invalid plan")
        plan.update(provider=provider.name, provider_homepage=provider.homepage,
                    source_url=provider.source_url, offer_url=provider.affiliate_url or provider.source_url,
                    fetched_at=fetched_at, price=f"{amount // 100}.{amount % 100:02d}",
                    title=f"{provider.name} {plan['plan']} ({plan['term_months']} mo)",
                    status="active")
    return plans


def refresh(config, previous, fetched_at):
    providers = config["providers"]
    offers = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = [(p, pool.submit(scrape_provider, p, fetched_at)) for p in providers]
        for provider, job in jobs:
            try:
                offers.extend(job.result())
            except Exception as exc:
                raise ValueError(f"{provider.name}: {exc}") from exc
    if len({p["id"] for p in offers}) != len(offers):
        raise ValueError("Duplicate plan IDs")
    old = {o["id"]: o for o in previous}
    for offer in offers:
        prior = old.get(offer["id"])
        if prior and any(prior.get(key) != offer.get(key) for key in (
                "currency", "monthly_cents", "term_months", "renewal_cents", "vcpu",
                "memory", "disk", "transfer", "ipv4", "source_url")):
            raise ValueError(f"Review changed tariff on the official site: {offer}")
    fx = json.loads(fetch(FX), parse_float=Decimal)
    rate = Decimal(fx["rates"]["USD"])
    age = (date.fromisoformat(fetched_at[:10]) - date.fromisoformat(fx["date"])).days
    if fx["base"] != "EUR" or fx["amount"] != 1 or not 0 <= age <= 7 or not 0 < rate < 10:
        raise ValueError("Invalid exchange rate")
    return {"generated_at": fetched_at, "offers": offers, "errors": [],
            "eur_usd": {"rate": str(rate), "date": fx["date"], "source": FX}}


def main() -> int:
    config = parse_config(CONFIG_PATH)
    set_user_agent(config["site"]["domain"])
    checked = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    previous = json.loads(DATA_PATH.read_text(encoding="utf-8"))["offers"] if DATA_PATH.exists() else []
    try:
        data = refresh(config, previous, checked)
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        print(f"Previous snapshot preserved. {exc}", file=sys.stderr)
        return 1
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(DATA_PATH)
    write_social_queue(config["site"], previous, data["offers"], checked)
    print(f"Verified {len(data['offers'])} plans from {len(config['providers'])} providers at {checked}")
    return 0


def write_social_queue(site: dict[str, str], previous: list[dict[str, object]], current: list[dict[str, object]], fetched_at: str) -> None:
    """生成 GitHub 可人工审核的队列；本脚本不向社交平台发帖。"""
    previous_keys = {
        (str(item.get("provider", "")), str(item.get("title", "")), str(item.get("source_url", "")))
        for item in previous
    }
    new_offers = [
        item for item in current
        if (str(item.get("provider", "")), str(item.get("title", "")), str(item.get("source_url", ""))) not in previous_keys
    ]
    candidates = [item for item in new_offers if str(item.get("discount_percent", "")).isdigit()]
    candidates.sort(key=lambda item: int(str(item["discount_percent"])), reverse=True)
    items: list[dict[str, object]] = []
    if candidates:
        offer = candidates[0]
        brand = site.get("brand", "")
        domain = site.get("domain", "").rstrip("/")
        items.append({
            "channel": "github",
            "status": "queued",
            "text": f"{offer['provider']} lists {offer['discount_percent']}% off: {offer['title']}. See {domain} for source-linked details.",
            "site_url": domain,
            "source_url": offer.get("source_url"),
            "provider": offer.get("provider"),
            "discount_percent": offer.get("discount_percent"),
            "brand": brand,
        })
    queue = {
        "generated_at": fetched_at,
        "policy": "GitHub queue only; human review required; no automatic social posting.",
        "items": items,
    }
    SOCIAL_QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
