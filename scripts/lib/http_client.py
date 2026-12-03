#!/usr/bin/env python3
"""Thread-safe, rate-limited, robots.txt-respecting HTTP client with disk cache.

Rules enforced:
- Descriptive User-Agent
- Minimum 3.05 seconds between requests to the same host (or robots.txt crawl-delay if higher)
- Honours robots.txt disallow rules
- UTF-8 decoding for text responses
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from pathlib import Path
from typing import Any

USER_AGENT = "PoleFormulaArchiveBot/1.0 (https://poleformula.com; archive@poleformula.com)"
DEFAULT_MIN_DELAY = 3.05

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CACHE_DIR = REPO_ROOT / ".cache" / "http"

_global_lock = threading.Lock()
_host_locks: dict[str, threading.Lock] = {}
_last_request_by_host: dict[str, float] = {}
_robots_by_origin: dict[str, tuple[urllib.robotparser.RobotFileParser | None, float]] = {}
_halted_hosts: dict[str, str] = {}


class HostRateLimitedError(RuntimeError):
    """Raised when a host responds with HTTP 429 and must be halted for the run."""


def get_halted_hosts() -> dict[str, str]:
    with _global_lock:
        return dict(_halted_hosts)


def _get_host_lock(host: str) -> threading.Lock:
    with _global_lock:
        if host not in _host_locks:
            _host_locks[host] = threading.Lock()
        return _host_locks[host]


def _wait_for_host_unlocked(host: str, min_delay: float) -> None:
    now = time.monotonic()
    prev = _last_request_by_host.get(host)
    if prev is not None:
        elapsed = now - prev
        if elapsed < min_delay:
            time.sleep(min_delay - elapsed)
    _last_request_by_host[host] = time.monotonic()


def _get_robots(origin: str, host: str) -> tuple[urllib.robotparser.RobotFileParser | None, float]:
    with _global_lock:
        if origin in _robots_by_origin:
            return _robots_by_origin[origin]
    robots_url = f"{origin}/robots.txt"
    rp = urllib.robotparser.RobotFileParser()
    crawl_delay = DEFAULT_MIN_DELAY
    try:
        lock = _get_host_lock(host)
        with lock:
            _wait_for_host_unlocked(host, DEFAULT_MIN_DELAY)
            req = urllib.request.Request(robots_url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        rp.parse(raw.splitlines())
        delay = rp.crawl_delay(USER_AGENT) or rp.crawl_delay("*")
        if delay is not None:
            crawl_delay = max(DEFAULT_MIN_DELAY, float(delay))
        res = (rp, crawl_delay)
    except Exception:
        res = (None, DEFAULT_MIN_DELAY)
    with _global_lock:
        _robots_by_origin[origin] = res
    return res


def _cache_path(url: str) -> Path:
    h = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{h}.json"


def _normalize_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    path = urllib.parse.quote(urllib.parse.unquote(parts.path), safe="/:@!$&'()*+,;=-._~")
    query = urllib.parse.quote(urllib.parse.unquote(parts.query), safe="=&/:@!$'()*+,;=-._~")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, query, parts.fragment))


def fetch_bytes(
    url: str,
    *,
    use_cache: bool = True,
    accept: str | None = None,
    max_retries: int = 4,
) -> tuple[bytes, dict[str, Any]]:
    """Fetch raw bytes from URL, honouring robots.txt and per-host rate limits."""
    url = _normalize_url(url)
    parsed = urllib.parse.urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    host = parsed.netloc.lower()

    if use_cache:
        cpath = _cache_path(url)
        if cpath.exists():
            try:
                meta = json.loads(cpath.read_text(encoding="utf-8"))
                bpath = cpath.with_suffix(".bin")
                if bpath.exists():
                    return bpath.read_bytes(), meta
            except Exception:
                pass

    with _global_lock:
        if host in _halted_hosts:
            raise HostRateLimitedError(f"Host {host} halted for this run: {_halted_hosts[host]}")

    rp, min_delay = _get_robots(origin, host)
    if rp is not None and not rp.can_fetch(USER_AGENT, url):
        raise PermissionError(f"Blocked by robots.txt for {USER_AGENT}: {url}")

    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept

    lock = _get_host_lock(host)
    last_err: Exception | None = None
    for attempt in range(max_retries):
        with lock:
            with _global_lock:
                if host in _halted_hosts:
                    raise HostRateLimitedError(f"Host {host} halted for this run: {_halted_hosts[host]}")
            _wait_for_host_unlocked(host, min_delay)
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = resp.read()
                    meta = {
                        "url": url,
                        "final_url": resp.geturl(),
                        "status": resp.status,
                        "content_type": resp.headers.get("Content-Type", ""),
                        "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    }
                    if use_cache:
                        CACHE_DIR.mkdir(parents=True, exist_ok=True)
                        cpath = _cache_path(url)
                        cpath.with_suffix(".bin").write_bytes(data)
                        cpath.write_text(json.dumps(meta, indent=2), encoding="utf-8")
                    return data, meta
            except urllib.error.HTTPError as e:
                last_err = e
                if e.code == 429:
                    msg = f"HTTP 429 received from {host} at {url}; stopping host for this run."
                    with _global_lock:
                        _halted_hosts[host] = msg
                    print(f"[429 HALT] {msg}", flush=True)
                    raise HostRateLimitedError(msg) from e
                if e.code in (500, 502, 503, 504):
                    retry_after = e.headers.get("Retry-After")
                    wait_s = float(retry_after) if (retry_after and retry_after.isdigit()) else (min_delay * (2 ** (attempt + 1)))
                    time.sleep(min(wait_s, 60.0))
                    continue
                raise
            except Exception as e:
                last_err = e
                time.sleep(min_delay * (attempt + 1))

    raise RuntimeError(f"Failed to fetch {url} after {max_retries} retries: {last_err}")


def fetch_text(url: str, *, use_cache: bool = True, accept: str | None = None) -> tuple[str, dict[str, Any]]:
    data, meta = fetch_bytes(url, use_cache=use_cache, accept=accept)
    return data.decode("utf-8", errors="replace"), meta


def fetch_json(url: str, *, use_cache: bool = True) -> tuple[Any, dict[str, Any]]:
    text, meta = fetch_text(url, use_cache=use_cache, accept="application/json")
    return json.loads(text), meta
