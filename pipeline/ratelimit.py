from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlsplit


def _host(url: str) -> str:
    return (urlsplit(str(url)).hostname or "").lower()


class HostLimiter:
    """Thread-safe minimum gap between requests to the same host. Different hosts never block each other."""

    def __init__(self, default_interval: float = 0.5, per_host: Optional[Dict[str, float]] = None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.default_interval = default_interval
        self._per_host = {h.lower(): float(v) for h, v in (per_host or {}).items()}
        self._next: Dict[str, float] = {}
        self._lock = threading.Lock()
        self._clock = clock
        self._sleep = sleep

    def set_interval(self, host: str, seconds: float) -> None:
        with self._lock:
            self._per_host[host.lower()] = float(seconds)

    def interval_for(self, host: str) -> float:
        with self._lock:
            return self._per_host.get(host.lower(), self.default_interval)

    def wait(self, url: str) -> None:
        host = _host(url)
        with self._lock:
            now = self._clock()
            slot = max(now, self._next.get(host, now))
            self._next[host] = slot + self._per_host.get(host, self.default_interval)
        delay = slot - now
        if delay > 0:
            self._sleep(delay)  # outside the lock, so other hosts proceed


class LimitedClient:
    """Wraps an httpx.Client: get/post/head/request/stream wait on the limiter first; everything else is forwarded.

    `limiter` and `context` are public so source modules can adjust per-host intervals
    (e.g. robots.txt Crawl-delay) or read run-level settings.
    """

    def __init__(self, client: Any, limiter: Any, context: Optional[Dict[str, Any]] = None):
        if client is None:
            raise ValueError("LimitedClient needs a client")
        self._client = client
        self.limiter = limiter
        self.context = context if context is not None else {}

    def get(self, url, **kw):
        self.limiter.wait(str(url))
        return self._client.get(url, **kw)

    def post(self, url, **kw):
        self.limiter.wait(str(url))
        return self._client.post(url, **kw)

    def head(self, url, **kw):
        self.limiter.wait(str(url))
        return self._client.head(url, **kw)

    def stream(self, method, url, **kw):
        self.limiter.wait(str(url))
        return self._client.stream(method, url, **kw)

    def request(self, method, url, **kw):
        self.limiter.wait(str(url))
        return self._client.request(method, url, **kw)

    def __getattr__(self, name):
        return getattr(self._client, name)
