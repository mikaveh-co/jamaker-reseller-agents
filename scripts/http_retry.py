"""Small retrying HTTP fetch: backoff on 429/5xx/network, clear final error.
Transient Shopify/feed blips should not fail the whole daily run."""
import json
import time
import urllib.error
import urllib.request

RETRYABLE = {408, 425, 429, 500, 502, 503, 504}


def fetch_bytes(url, headers=None, timeout=60, attempts=4, opener=None,
                sleep=time.sleep):
    opener = opener or urllib.request.urlopen
    last = None
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, headers=headers or {})
            with opener(req, timeout=timeout) as resp:
                return resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in RETRYABLE:
                raise RuntimeError(f"GET {url} -> HTTP {e.code} (not retryable)") from e
            delay = _retry_after(e) or min(2 ** attempt * 2, 30)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
            delay = min(2 ** attempt * 2, 30)
        if attempt < attempts - 1:
            sleep(delay)
    raise RuntimeError(f"GET {url} failed after {attempts} attempts: {last}")


def fetch_json(url, headers=None, **kw):
    body, resp_headers = fetch_bytes(url, headers=headers, **kw)
    try:
        return json.loads(body), resp_headers
    except json.JSONDecodeError as e:
        raise RuntimeError(f"GET {url} returned non-JSON body "
                           f"({len(body)} bytes): {e}") from e


def _retry_after(err):
    try:
        value = err.headers.get("Retry-After") if err.headers else None
        return min(float(value), 60) if value else None
    except (TypeError, ValueError):
        return None
