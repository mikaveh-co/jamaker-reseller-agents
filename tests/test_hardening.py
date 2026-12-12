import os
import sys
import unittest
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from feed_validation import validate_feed, parse_price, count_drift
from monitor_state import guard_overwrite, diff_products, fingerprint, normalize_product
from http_retry import fetch_bytes

GOOD = {"handle": "ackee-jam", "title": "Ackee Jam",
        "product_url": "https://shop.example.com/products/ackee-jam",
        "retail_price_usd": "9.99", "description_with_source": "Jam. Source: x"}


class FeedValidation(unittest.TestCase):
    def test_good_row_numeric_string_price(self):
        valid, bad = validate_feed([GOOD])
        self.assertEqual((len(valid), len(bad)), (1, 0))

    def test_zero_and_text_prices_quarantined(self):
        for price in ("0.00", 0, -3, "free", None, ""):
            valid, bad = validate_feed([{**GOOD, "retail_price_usd": price}])
            self.assertEqual(len(valid), 0, price)
            self.assertTrue(bad[0]["reasons"])

    def test_missing_fields_and_bad_url(self):
        valid, bad = validate_feed([{"handle": "x"}])
        self.assertEqual(len(valid), 0)
        self.assertGreaterEqual(len(bad[0]["reasons"]), 3)
        _, bad = validate_feed([{**GOOD, "product_url": "http://x/ackee-jam"}])
        self.assertTrue(any("https" in r for r in bad[0]["reasons"]))

    def test_duplicate_handle_second_quarantined(self):
        valid, bad = validate_feed([GOOD, dict(GOOD)])
        self.assertEqual((len(valid), len(bad)), (1, 1))
        self.assertIn("duplicate", bad[0]["reasons"][0])

    def test_parse_price_and_drift(self):
        self.assertEqual(parse_price("1,299.50"), 1299.50)
        self.assertIsNone(parse_price("nan"))
        self.assertIsNone(count_drift(111, 111))
        self.assertIn("112", count_drift(112, 111))


class MonitorGuard(unittest.TestCase):
    def test_empty_or_collapsed_snapshot_quarantined(self):
        old = {str(i): {} for i in range(125)}
        self.assertIsNotNone(guard_overwrite(old, {}))
        self.assertIsNotNone(guard_overwrite(old, {str(i): {} for i in range(50)}))
        self.assertIsNone(guard_overwrite(old, {str(i): {} for i in range(124)}))
        self.assertIsNone(guard_overwrite({}, {"1": {}}))  # baseline

    def test_normalize_tolerates_nulls(self):
        p = normalize_product({"title": None, "status": "active",
                               "variants": [{"price": None, "inventory_quantity": None}],
                               "images": [], "body_html": None})
        self.assertIn("a variant has no price", p["gaps"])
        self.assertEqual(p["inventory"], 0)

    def test_diff_and_fingerprint_idempotent(self):
        old = {"1": {"title": "A", "status": "active", "published": True,
                     "prices": ["9.99"], "inventory": 5, "gaps": []}}
        new = {"1": {**old["1"], "prices": ["11.99"]}}
        changes = diff_products(old, new)
        self.assertEqual(len(changes), 1)
        self.assertEqual(fingerprint(changes), fingerprint(list(reversed(changes))))
        self.assertNotEqual(fingerprint(changes), fingerprint(["other"]))


class Retry(unittest.TestCase):
    def test_retries_then_succeeds(self):
        calls = {"n": 0}

        class Resp:
            headers = {}
            def read(self): return b"ok"
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def opener(req, timeout=None):
            calls["n"] += 1
            if calls["n"] < 3:
                raise urllib.error.HTTPError(req.full_url, 503, "x", {}, None)
            return Resp()

        body, _ = fetch_bytes("https://example.com", opener=opener,
                              sleep=lambda s: None)
        self.assertEqual((body, calls["n"]), (b"ok", 3))

    def test_non_retryable_fails_fast(self):
        def opener(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 404, "x", {}, None)
        with self.assertRaises(RuntimeError):
            fetch_bytes("https://example.com", opener=opener, sleep=lambda s: None)


if __name__ == "__main__":
    unittest.main()
