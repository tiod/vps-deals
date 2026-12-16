"""JSON-LD for the published price records, including expiry and billing terms."""

from datetime import datetime, timezone
from decimal import Decimal


def is_expired(offer: dict) -> bool:
    if str(offer.get("status", "active")) != "active":
        return True
    valid_until = offer.get("valid_until")
    if not valid_until:
        return False
    return str(valid_until)[:10] < datetime.now(timezone.utc).date().isoformat()


def offer_json_ld(offer: dict, url: str) -> dict:
    expired = is_expired(offer)
    payload = {
        "@context": "https://schema.org",
        "@type": "Offer",
        "name": offer.get("title"),
        "url": offer.get("offer_url"),
        "availability": "https://schema.org/OutOfStock" if expired else "https://schema.org/InStock",
        "mainEntityOfPage": url,
        "seller": {"@type": "Organization", "name": offer.get("provider")},
    }
    if offer.get("price") and offer.get("currency"):
        amount = Decimal(offer["price"]) * offer.get("term_months", 1)
        payload["price"] = f"{amount:.2f}"
        payload["priceSpecification"] = {
            "@type": "UnitPriceSpecification", "price": offer["price"],
            "priceCurrency": offer["currency"], "unitCode": "MON",
            "billingDuration": f"P{offer.get('term_months', 1)}M",
        }
        payload["priceCurrency"] = offer["currency"]
    if offer.get("valid_until") and not expired:
        payload["priceValidUntil"] = offer["valid_until"]
    return payload


def breadcrumb_json_ld(items: list[tuple[str, str]]) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": idx, "name": name, "item": url}
            for idx, (name, url) in enumerate(items, start=1)
        ],
    }


def item_list_json_ld(items: list[tuple[str, str]]) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "itemListElement": [
            {"@type": "ListItem", "position": idx, "name": name, "url": url}
            for idx, (name, url) in enumerate(items, start=1)
        ],
    }
