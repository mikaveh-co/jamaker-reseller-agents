"""Validation + quarantine for the Jamaker reseller catalog feed.

Money model guard: resellers price ABOVE a floor issued at registration and
keep the markup. The public feed carries retail_price_usd (often a numeric
string like "9.99"). A row with a missing/non-numeric/zero price, a duplicate
handle, or a broken product URL must never reach the committed mirror --
it is quarantined with reasons instead.
"""
import math
import re

REQUIRED = ("handle", "title", "product_url", "retail_price_usd",
            "description_with_source")
HANDLE_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def parse_price(value):
    """Return float price or None. Accepts numbers and numeric strings."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        price = float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(price) or price <= 0:
        return None
    return price


def validate_item(item):
    reasons = []
    if not isinstance(item, dict):
        return ["row is not an object"]
    for field in REQUIRED:
        if field not in item or item[field] in (None, ""):
            reasons.append(f"missing/empty required field: {field}")
    handle = item.get("handle")
    if handle and not HANDLE_RE.match(str(handle)):
        reasons.append(f"handle is not a slug: {handle!r}")
    for field in ("title", "description_with_source"):
        if item.get(field) is not None and not str(item[field]).strip():
            reasons.append(f"blank {field}")
    url = str(item.get("product_url") or "")
    if url and not url.startswith("https://"):
        reasons.append("product_url is not https")
    if url and handle and str(handle) not in url:
        reasons.append("product_url does not contain handle")
    if "retail_price_usd" in item and parse_price(item["retail_price_usd"]) is None:
        reasons.append(f"retail_price_usd not a positive number: "
                       f"{item['retail_price_usd']!r}")
    ref = item.get("referral_url")
    if ref and not str(ref).startswith("https://"):
        reasons.append("referral_url is not https")
    return reasons


def validate_feed(items):
    """Split feed into (valid, quarantined). Duplicate handles quarantine
    every later occurrence (first wins) so a dupe cannot shadow pricing."""
    valid, quarantined, seen = [], [], {}
    if not isinstance(items, list):
        return [], [{"index": None, "handle": None,
                     "reasons": ["feed payload is not a list"]}]
    for i, item in enumerate(items):
        reasons = validate_item(item)
        handle = item.get("handle") if isinstance(item, dict) else None
        if handle:
            if handle in seen:
                reasons.append(f"duplicate handle (first at index {seen[handle]})")
            else:
                seen[handle] = i
        if reasons:
            quarantined.append({"index": i, "handle": handle, "reasons": reasons})
        else:
            valid.append(item)
    return valid, quarantined


def count_drift(count, expected):
    """None if count matches the snapshot declaration, else a message.
    Drift blocks the mirror update (existing guard) but is reported, and
    the fetched rows are quarantined for inspection rather than dropped."""
    if expected is None:
        return "catalog-snapshot.json has no live_products declaration"
    if count != expected:
        return f"live feed count {count} != snapshot live_products {expected}"
    return None
