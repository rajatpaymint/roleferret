from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import httpx

from pipeline.models import RawJob

log = logging.getLogger(__name__)

ATS = "consider"
PAGE_SIZE = 1000
MAX_PAGES = 20
_TOKEN_RE = re.compile(r'"csrfToken"\s*:\s*"([^"]+)"')
# Every Consider board (careers.peakxv.com, jobs.lsvp.com, ...) is a CNAME of boards.consider.com, so the
# per-host limiter does not space them out. Fetched concurrently, the shared nginx front answers
# "405 Not Allowed" to whichever boards come last (seen 2026-12-24 for SoftBank Vision Fund, Celesta,
# Lightrock and Owl Ventures; each works fine fetched alone). So: one board at a time, and a 405/429
# is retried after a pause.
_BOARD_LOCK = threading.Lock()
THROTTLE_STATUSES = (405, 429)
THROTTLE_DELAYS = (10, 30)
_sleep = time.sleep
_BOARD_RE = re.compile(r'"board"\s*:\s*\{\s*"id"\s*:\s*"([^"]+)"\s*,\s*"isParent"\s*:\s*(true|false)')


def origin_of(board_url: str) -> str:
    p = urlsplit(board_url if "//" in board_url else "https://" + board_url)
    return "%s://%s" % (p.scheme or "https", p.netloc)


def extract_session(html: str) -> Tuple[str, Dict[str, Any]]:
    """Return (csrf_token, board dict) from the /jobs page HTML."""
    t = _TOKEN_RE.search(html or "")
    if not t:
        raise ValueError("consider: csrfToken not found")
    b = _BOARD_RE.search(html)
    if not b:
        raise ValueError("consider: board id not found")
    return t.group(1), {"id": b.group(1), "isParent": b.group(2) == "true"}


def parse(data: dict, board_label: str) -> List[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("unexpected Consider payload")
    out = []
    for j in data.get("jobs") or []:
        if not isinstance(j, dict):
            continue
        locs = [str(x) for x in (j.get("locations") or []) if x]
        out.append(RawJob(
            company=(j.get("companyName") or "").strip(),
            title=(j.get("title") or "").strip(),
            location="; ".join(locs),
            url=j.get("applyUrl") or j.get("url") or "",
            source="consider:%s" % board_label,
            description="",
            remote=bool(j.get("remote")),
            apply_url=j.get("applyUrl") or "",
        ))
    return out


def apply_urls(jobs: Any) -> List[str]:
    """Apply URLs from a search-jobs payload (dict with 'jobs') or a list of job dicts; deduped, in order."""
    items = jobs.get("jobs") if isinstance(jobs, dict) else jobs
    seen, out = set(), []
    for j in items or []:
        if not isinstance(j, dict):
            continue
        u = j.get("applyUrl") or j.get("url")
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


MAX_TOTAL_WAIT = 45  # seconds of throttle waits allowed per board


class _LockLost(RuntimeError):
    """Deadline hit while waiting to re-take the board lock: the caller no longer holds it."""


def _clock_deadline(client: Any) -> Tuple[Any, Optional[float]]:
    ctx = getattr(client, "context", None) or {}
    return ctx.get("clock") or time.monotonic, ctx.get("deadline")


def _check_deadline(client: Any) -> None:
    clock, deadline = _clock_deadline(client)
    if deadline is not None and clock() >= deadline:
        raise RuntimeError("consider: run deadline reached")


def _acquire(client: Any) -> None:
    """Take the board lock, giving up (RuntimeError) once the run deadline has passed."""
    clock, deadline = _clock_deadline(client)
    if deadline is None:
        _BOARD_LOCK.acquire()
        return
    remaining = deadline - clock()
    if remaining <= 0 or not _BOARD_LOCK.acquire(timeout=remaining):
        raise RuntimeError("consider: run deadline reached")


def _call(fn, client: Any = None, waited: Optional[List[float]] = None):
    """fn() -> response; retried after THROTTLE_DELAYS while the shared front answers 405/429.

    Called with _BOARD_LOCK held. The lock is released while sleeping so other boards can proceed, then
    re-acquired. Total sleeping per board (`waited`, a one-item list) is capped at MAX_TOTAL_WAIT and the
    run deadline is honoured; exhausted retries raise a non-retryable ValueError."""
    waited = waited if waited is not None else [0.0]
    for delay in THROTTLE_DELAYS + (None,):
        _check_deadline(client)
        r = fn()
        if getattr(r, "status_code", 200) not in THROTTLE_STATUSES:
            r.raise_for_status()
            return r
        if delay is None or waited[0] + delay > MAX_TOTAL_WAIT:
            raise ValueError("consider: HTTP %s persists after retries; giving up" % r.status_code)
        log.info("consider: HTTP %s, retrying in %ss", r.status_code, delay)
        waited[0] += delay
        _BOARD_LOCK.release()
        try:
            _sleep(delay)
        except BaseException:
            _BOARD_LOCK.acquire()  # keep the caller's release-in-finally balanced
            raise
        try:
            _acquire(client)
        except RuntimeError as e:
            raise _LockLost(str(e))
    raise AssertionError("unreachable")


def fetch_raw(token: str, client: Any, query: Optional[dict] = None) -> List[dict]:
    """All job dicts for a board (paged); boards are fetched one at a time (see _BOARD_LOCK), the lock
    being released only while sleeping off a 405/429.
    The GET response cookies are forwarded as an explicit `cookie` header on each POST (per-request
    `cookies=` is deprecated in httpx and the shared jar is not used)."""
    _acquire(client)
    try:
        jobs = _fetch_raw(token, client, query)
    except _LockLost as e:
        raise RuntimeError(str(e))  # lock not held any more: skip the release below
    except BaseException:
        _BOARD_LOCK.release()
        raise
    _BOARD_LOCK.release()
    return jobs


def _fetch_raw(token: str, client: Any, query: Optional[dict]) -> List[dict]:
    origin = origin_of(token)
    waited = [0.0]
    page = _call(lambda: client.get(origin + "/jobs", timeout=30), client, waited)
    csrf, board = extract_session(page.text)
    headers = {"content-type": "application/json", "x-csrf-token": csrf}
    if page.cookies is not None:
        cookie = "; ".join("%s=%s" % (k, v) for k, v in page.cookies.items())
        if cookie:
            headers["cookie"] = cookie
    jobs: List[dict] = []
    sequence = None
    exhausted = True
    for _ in range(MAX_PAGES):
        meta: Dict[str, Any] = {"size": PAGE_SIZE}
        if sequence:
            meta["sequence"] = sequence
        body = {"meta": meta, "board": board, "query": query or {"locations": ["India"]}, "grouped": False}
        r = _call(lambda: client.post(origin + "/api-boards/search-jobs", json=body, headers=headers,
                                      timeout=60), client, waited)
        data = r.json()
        if not isinstance(data, dict):
            raise ValueError("unexpected Consider payload")
        jobs.extend(data.get("jobs") or [])
        sequence = (data.get("meta") or {}).get("sequence")
        if not sequence:
            exhausted = False
            break
    if exhausted:
        log.warning("consider: truncated at MAX_PAGES=%d for %s", MAX_PAGES, origin)
    return jobs


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    return parse({"jobs": fetch_raw(token, client)}, company)
