#!/usr/bin/env python3
"""Fetch live catalog feed, validate, mirror only if clean.
Bad/drifted data -> feed/quarantine.json + outputs for a deduped alert;
the committed mirror is left untouched."""
import csv
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feed_validation import validate_feed, count_drift
from http_retry import fetch_json, fetch_bytes

BASE = "https://agents.theatsayproject.org/feed"
UA = {"User-Agent": "Mozilla/5.0 (catalog-mirror; mikaveh-co)"}


def emit(**kv):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def main():
    data, _ = fetch_json(f"{BASE}/products.json", headers=UA)
    items = data if isinstance(data, list) else data.get("products") or []
    valid, quarantined = validate_feed(items)
    snap = json.load(open("catalog-snapshot.json"))
    drift = count_drift(len(items), snap.get("live_products"))

    csv_error = None
    csv_body = None
    if not quarantined and not drift:
        try:
            csv_body, _ = fetch_bytes(f"{BASE}/products.csv", headers=UA)
            rows = list(csv.reader(io.StringIO(csv_body.decode("utf-8", "replace"))))
            if not rows or "handle" not in rows[0]:
                csv_error = "products.csv has no handle header (error page?)"
            elif len(rows) - 1 != len(items):
                csv_error = f"products.csv rows {len(rows)-1} != json count {len(items)}"
        except RuntimeError as e:
            csv_error = str(e)

    problems = [q for q in quarantined]
    if drift:
        problems.append({"index": None, "handle": None, "reasons": [drift]})
    if csv_error:
        problems.append({"index": None, "handle": None, "reasons": [csv_error]})

    if problems:
        os.makedirs("feed", exist_ok=True)
        json.dump({"count": len(items), "expected": snap.get("live_products"),
                   "quarantined": problems,
                   "valid_count": len(valid)},
                  open("feed/quarantine.json", "w"), indent=1)
        emit(ok="no", count=len(items), bad=len(problems))
        print(f"QUARANTINED: {len(problems)} problem(s); mirror NOT updated")
        for p in problems[:20]:
            print(" -", p["handle"], "; ".join(p["reasons"]))
        return 0  # alert step reports; not a workflow failure

    os.makedirs("feed", exist_ok=True)
    json.dump(items, open("feed/products.json", "w"), indent=1)
    open("feed/products.csv", "wb").write(csv_body)
    if os.path.exists("feed/quarantine.json"):
        os.remove("feed/quarantine.json")
    emit(ok="yes", count=len(items), bad=0)
    print(f"mirrored {len(items)} validated entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
