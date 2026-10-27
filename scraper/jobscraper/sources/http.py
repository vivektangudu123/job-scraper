"""Shared HTTP session with browser-like headers and polite retries."""
from __future__ import annotations

import time

import requests

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

session = requests.Session()
session.headers.update(
    {
        "User-Agent": _UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
)


def get(url: str, *, params=None, headers=None, timeout=20, retries=2, delay=2.0):
    """GET with light retry/backoff. Returns a Response or None on failure."""
    last_exc = None
    for attempt in range(retries + 1):
        try:
            resp = session.get(url, params=params, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                return resp
            # 429/403 → blocked or rate-limited; back off and retry once.
            if resp.status_code in (403, 429) and attempt < retries:
                time.sleep(delay * (attempt + 2))
                continue
            return resp  # caller can inspect non-200
        except requests.RequestException as exc:  # network hiccup
            last_exc = exc
            time.sleep(delay * (attempt + 1))
    if last_exc:
        print(f"      ! request failed: {last_exc}")
    return None


def get_json(url: str, *, timeout=20, delay=2.0):
    """GET a JSON endpoint, return parsed dict or None."""
    resp = get(url, headers={"Accept": "application/json"}, timeout=timeout, delay=delay)
    if resp is None or resp.status_code != 200:
        return None
    try:
        return resp.json()
    except ValueError:
        return None


def get_json_post(url: str, body: dict, *, timeout=20, retries=2, delay=2.0):
    """POST JSON, return parsed dict or None (used by Workday CXS)."""
    last_exc = None
    for attempt in range(retries + 1):
        try:
            resp = session.post(
                url,
                json=body,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=timeout,
            )
            if resp.status_code == 200:
                try:
                    return resp.json()
                except ValueError:
                    return None
            if resp.status_code in (403, 429) and attempt < retries:
                time.sleep(delay * (attempt + 2))
                continue
            return None
        except requests.RequestException as exc:
            last_exc = exc
            time.sleep(delay * (attempt + 1))
    if last_exc:
        print(f"      ! POST failed: {last_exc}")
    return None
