#!/usr/bin/env python3
"""Daily Shopify check. Secrets are read from env (names only in errors).
Suspect snapshots are quarantined; last good state is never overwritten."""
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from http_retry import fetch_json
from monitor_state import normalize_product, guard_overwrite, diff_products, fingerprint

REQUIRED_ENV = ("SHOP_DOMAIN", "SHOPIFY_CLIENT_ID", "SHOPIFY_CLIENT_SECRET")


def emit(**kv):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def main():
    missing = [n for n in REQUIRED_ENV if not os.environ.get(n)]
    if missing:
        print(f"::error::Missing required secret(s): {', '.join(missing)} "
              f"(set them in repo Settings > Secrets > Actions)")
        return 1
    domain = os.environ["SHOP_DOMAIN"].strip().removeprefix("https://").strip("/")
    ua = "Mozilla/5.0 (shopify-monitor; mikaveh-co)"

    # Client-credentials exchange (the Dec 1 2026 fix: the client secret is
    # NOT itself an access token).
    req = urllib.request.Request(
        f"https://{domain}/admin/oauth/access_token",
        data=json.dumps({"client_id": os.environ["SHOPIFY_CLIENT_ID"],
                         "client_secret": os.environ["SHOPIFY_CLIENT_SECRET"],
                         "grant_type": "client_credentials"}).encode(),
        headers={"Content-Type": "application/json", "User-Agent": ua})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            token = json.load(resp).get("access_token")
    except Exception as e:
        print(f"::error::Shopify token exchange failed for {domain}: {e}")
        return 1
    if not token:
        print("::error::Shopify token exchange returned no access_token")
        return 1
    headers = {"X-Shopify-Access-Token": token, "User-Agent": ua}

    products, url = {}, ("/admin/api/2024-10/products.json?limit=250"
                         "&fields=id,title,status,published_at,variants,images,body_html")
    while url:
        data, resp_headers = fetch_json(f"https://{domain}{url}", headers=headers)
        for p in data.get("products", []):
            if p.get("id") is not None:
                products[str(p["id"])] = normalize_product(p)
        url = None
        for part in (resp_headers.get("Link") or "").split(","):
            if 'rel="next"' in part:
                url = part.split(";")[0].strip().strip("<>").replace(f"https://{domain}", "")

    orders, _ = fetch_json(
        f"https://{domain}/admin/api/2024-10/orders.json"
        "?status=any&limit=5&fields=id,name,created_at,total_price", headers=headers)
    latest = None
    if orders.get("orders"):
        o = max(orders["orders"], key=lambda x: x["id"])
        latest = {"name": o.get("name"), "total": o.get("total_price"),
                  "at": o.get("created_at")}

    old = None
    if os.path.exists("monitor/state.json"):
        try:
            old = json.load(open("monitor/state.json"))
        except json.JSONDecodeError:
            print("::warning::monitor/state.json unreadable; treating as baseline")

    reason = guard_overwrite((old or {}).get("products", {}), products)
    os.makedirs("monitor", exist_ok=True)
    if reason:
        json.dump({"reason": reason, "fetched_count": len(products),
                   "products": products}, open("monitor/quarantine.json", "w"), indent=1)
        emit(changed="quarantine", baseline="no", count=len(products),
             fingerprint=fingerprint([reason]))
        open("/tmp/changes.txt", "w").write(f"QUARANTINED SNAPSHOT: {reason}")
        print(f"::warning::{reason}")
        return 0

    changes = diff_products(old["products"], products) if old else []
    if old and latest and (old.get("latest_order") or {}).get("name") != latest["name"]:
        changes.append(f"NEW ORDER {latest['name']} - ${latest['total']} at {latest['at']}")

    json.dump({"products": products, "latest_order": latest},
              open("monitor/state.json", "w"), indent=1)
    if os.path.exists("monitor/quarantine.json"):
        os.remove("monitor/quarantine.json")
    open("/tmp/changes.txt", "w").write("\n".join(changes))
    emit(changed="yes" if changes else "no",
         baseline="yes" if old is None else "no",
         count=len(products), fingerprint=fingerprint(changes))
    print(f"products={len(products)} baseline={old is None} changes={len(changes)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
