"""Thread-safe HTTP client with browser-like headers, polite retries, and per-host circuit breaker."""
from __future__ import annotations

import threading
import time
from urllib.parse import urlparse

import requests

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

_DEFAULT_HEADERS = {
    "User-Agent": _UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Only hard auth/WAF blocks trip the circuit breaker — never transient 429 rate limits.
_BLOCK_STATUSES = (401, 403, 406)
# Never circuit-break LinkedIn (our primary backbone; transient blocks recover after backoff).
_NEVER_CIRCUIT_BREAK = ("linkedin.com",)
_CONSECUTIVE_FAIL_LIMIT = 2

_tls = threading.local()
_lock = threading.Lock()
_host_failures: dict[str, int] = {}

# Backwards-compatible module-level session for callers/tests inspecting `http.session`.
session = requests.Session()
session.headers.update(_DEFAULT_HEADERS)


class HostBlockedError(RuntimeError):
    """Raised when a host repeatedly blocks or errors out during a run."""

    def __init__(self, host: str, reason: str) -> None:
        super().__init__(f"{host}: {reason}")
        self.host = host
        self.reason = reason


def reset_blocked_hosts() -> None:
    """Clear per-host failure counters at the start of a scrape run."""
    with _lock:
        _host_failures.clear()


def _get_session() -> requests.Session:
    if threading.current_thread() is threading.main_thread():
        return session
    sess = getattr(_tls, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers.update(_DEFAULT_HEADERS)
        _tls.session = sess
    return sess


def _host_of(url: str) -> str:
    try:
        return urlparse(url).netloc.lower()
    except ValueError:
        return ""


def _exempt_host(host: str) -> bool:
    return any(host == d or host.endswith("." + d) for d in _NEVER_CIRCUIT_BREAK)


def _check_circuit(url: str) -> None:
    host = _host_of(url)
    if not host or _exempt_host(host):
        return
    with _lock:
        if _host_failures.get(host, 0) >= _CONSECUTIVE_FAIL_LIMIT:
            raise HostBlockedError(host, "circuit open after repeated blocks/errors")


def _record_outcome(url: str, *, blocked: bool) -> None:
    host = _host_of(url)
    if not host or _exempt_host(host):
        return
    with _lock:
        if blocked:
            _host_failures[host] = _host_failures.get(host, 0) + 1
        else:
            _host_failures.pop(host, None)


def get(url: str, *, params=None, headers=None, timeout=20, retries=2, delay=2.0):
    """GET with polite retry/backoff and per-host circuit breaking."""
    _check_circuit(url)
    sess = _get_session()
    last_exc = None
    for attempt in range(retries + 1):
        try:
            resp = sess.get(url, params=params, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                _record_outcome(url, blocked=False)
                return resp
            if resp.status_code in (403, 429) and attempt < retries:
                # Longer backoff on 429 rate limits so LinkedIn recovers cleanly.
                mult = (attempt + 2.5) if resp.status_code == 429 else (attempt + 1.5)
                time.sleep(delay * mult)
                continue
            _record_outcome(url, blocked=resp.status_code in _BLOCK_STATUSES)
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(delay * (attempt + 1))
    _record_outcome(url, blocked=True)
    if last_exc:
        print(f"      ! request failed: {last_exc}")
    return None


def get_json(url: str, *, timeout=20, delay=2.0):
    """GET a JSON endpoint, return parsed dict/list or None."""
    resp = get(url, headers={"Accept": "application/json"}, timeout=timeout, delay=delay)
    if resp is None or resp.status_code != 200:
        return None
    try:
        return resp.json()
    except ValueError:
        return None


def get_json_post(url: str, body: dict, *, headers=None, timeout=20, retries=1, delay=2.0):
    """POST JSON, return parsed dict or None (used by Workday CXS)."""
    _check_circuit(url)
    sess = _get_session()
    merged_headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        merged_headers.update(headers)
    last_exc = None
    for attempt in range(retries + 1):
        try:
            resp = sess.post(
                url,
                json=body,
                headers=merged_headers,
                timeout=timeout,
            )
            if resp.status_code == 200:
                _record_outcome(url, blocked=False)
                try:
                    return resp.json()
                except ValueError:
                    return None
            if resp.status_code in (403, 429) and attempt < retries:
                time.sleep(delay * (attempt + 2))
                continue
            _record_outcome(url, blocked=resp.status_code in _BLOCK_STATUSES)
            return None
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(delay * (attempt + 1))
    _record_outcome(url, blocked=True)
    if last_exc:
        print(f"      ! POST failed: {last_exc}")
    return None
