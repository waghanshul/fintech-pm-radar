"""Small HTTP helpers on the standard library, so the scraper needs no installs."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

USER_AGENT = "Mozilla/5.0 (compatible; FintechPMRadar/1.0; +https://github.com/waghanshul/fintech-pm-radar)"
TIMEOUT = 25


class FetchError(Exception):
    """Raised when a source cannot be read; the message is shown on the site's health panel."""


def _request(url: str, data: bytes | None = None, headers: dict | None = None, retries: int = 1):
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=hdrs, method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                body = resp.read()
                return json.loads(body.decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as e:
            last = FetchError(f"HTTP {e.code}")
            if e.code in (400, 401, 403, 404, 410, 422):
                break  # not worth retrying
            if e.code == 429 and attempt < retries:
                try:
                    wait = min(int(e.headers.get("Retry-After", "")), 60)
                except (TypeError, ValueError):
                    wait = 10 * (attempt + 1)
                time.sleep(wait)
                continue
        except (urllib.error.URLError, TimeoutError) as e:
            last = FetchError(f"network: {getattr(e, 'reason', e)}")
        except json.JSONDecodeError:
            last = FetchError("response was not JSON")
            break
        time.sleep(2 * (attempt + 1))
    raise last or FetchError("unknown error")


def get_json(url: str, headers: dict | None = None, retries: int = 1):
    return _request(url, headers=headers, retries=retries)


def post_json(url: str, payload: dict, headers: dict | None = None, retries: int = 1):
    return _request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, retries=retries)
