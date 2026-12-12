"""Shopify monitor state: tolerant normalization, overwrite guard, diff.

Guard rule: a partial/empty API response must never overwrite the last good
state (that would flood the next run with false NEW/REMOVED alerts and lose
the pricing baseline). Suspect snapshots are quarantined instead.
"""
import hashlib

MAX_DROP_FRACTION = 0.20  # >20% product-count drop vs last state = suspect


def normalize_product(p):
    variants = p.get("variants") or []
    prices = sorted({str(v.get("price")) for v in variants
                     if v.get("price") not in (None, "")})
    inventory = sum(v.get("inventory_quantity") or 0 for v in variants
                    if isinstance(v.get("inventory_quantity"), (int, float)))
    gaps = []
    if p.get("status") == "active":
        if not p.get("images"):
            gaps.append("no image")
        if not (p.get("body_html") or "").strip():
            gaps.append("no description")
        if any(v.get("price") in (None, "") for v in variants):
            gaps.append("a variant has no price")
        if any(str(v.get("price")) in ("0", "0.00") for v in variants):
            gaps.append("a variant is priced at 0.00")
    return {"title": p.get("title") or "(untitled)",
            "status": p.get("status") or "unknown",
            "published": bool(p.get("published_at")),
            "prices": prices, "inventory": inventory, "gaps": sorted(gaps)}


def guard_overwrite(old_products, new_products):
    """Return a quarantine reason, or None if the new state may be committed."""
    if not new_products:
        return "API returned zero products; refusing to overwrite state"
    if old_products:
        drop = (len(old_products) - len(new_products)) / len(old_products)
        if drop > MAX_DROP_FRACTION:
            return (f"product count dropped {len(old_products)} -> "
                    f"{len(new_products)} ({drop:.0%}); suspect partial "
                    f"response, state not overwritten")
    return None


def diff_products(old, new):
    changes = []
    for pid, p in new.items():
        o = old.get(pid)
        if o is None:
            changes.append(f"NEW product: {p['title']} ({p['status']})")
            changes += [f"DATA GAP ({g}): {p['title']}" for g in p["gaps"]]
            continue
        if o.get("status") != p["status"]:
            changes.append(f"STATUS {o.get('status')} -> {p['status']}: {p['title']}")
        if o.get("published") != p["published"]:
            changes.append(f"{'PUBLISHED' if p['published'] else 'UNPUBLISHED'}: {p['title']}")
        if o.get("prices") != p["prices"]:
            changes.append(f"PRICE {o.get('prices')} -> {p['prices']}: {p['title']}")
        if o.get("inventory") not in (0, None) and p["inventory"] == 0:
            changes.append(f"OUT OF STOCK: {p['title']}")
        changes += [f"DATA GAP ({g}): {p['title']}" for g in p["gaps"]
                    if g not in o.get("gaps", [])]
        changes += [f"DATA GAP FIXED ({g}): {p['title']}" for g in o.get("gaps", [])
                    if g not in p["gaps"]]
    for pid, o in old.items():
        if pid not in new:
            changes.append(f"REMOVED product: {o.get('title')}")
    return changes


def fingerprint(lines):
    """Stable idempotency key for an alert body: same changes -> same key,
    so a re-run after a failed push does not open a duplicate issue."""
    return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()[:16]
