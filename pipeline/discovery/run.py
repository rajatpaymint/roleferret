"""Discovery orchestrator: pick companies, site-scan then slug-guess them concurrently, store results.

Companies come from registry/companies.csv; progress is kept in the discovery_state table of
state/pipeline.db; found boards are appended to the in-memory boards list (registry/boards.csv rows), which
the caller saves. Worker threads only do HTTP (scan, guess, board check). Every SQLite read/write and every
change to the boards list happens on the calling thread.
"""
from __future__ import annotations

import json
import random
import re
import sqlite3
import threading
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

import httpx

from pipeline.discovery import guess as guess_mod
from pipeline.discovery import sitescan
from pipeline.discovery import store as dstore
from pipeline.ratelimit import LimitedClient
from pipeline.registry_io import company_key
from pipeline.relevance import INDIA_TERMS
from pipeline.sources.registry import FETCHERS

MAX_ERROR_ATTEMPTS = 3
GRACE_SECONDS = 60.0
NIGHTLY_LIMIT = 300

# India-first ordering within a priority band, and the region of a newly found board ("india" when the
# company ranks India-first, else "global"). companies.csv has no investor column, so the source list
# carries the India signal: India-only research lists and India-focused VC job boards.
DISCOVERY_CFG: Dict[str, Any] = {
    "india_tlds": [".in"],
    "india_investors": [],
    "india_investor_keywords": [],
    "india_source_prefixes": [
        "yc_algolia", "github_isjb_", "github_india", "github_bangalore", "github_ai-startups-india",
        "github_jobradar", "kaggle_", "wikipedia_", "wikidata_",
        "consider-api:jobs.surgeahead.com", "consider-api:careers.peakxv.com", "consider-api:careers.chiratae.com",
        "getro-company-page:jobs.omnivore.vc", "getro-sitemap:jobs.3one4capital.com",
    ],
}


# ---------- India-first ordering ----------

class IndiaRules:
    def __init__(self, cfg: Optional[Dict]):
        cfg = cfg or {}
        self.tlds = [str(t).lower() for t in cfg.get("india_tlds") or [".in"]]
        terms = [str(t) for t in (cfg.get("india_investors") or [])] + \
                [str(t) for t in (cfg.get("india_investor_keywords") or [])]
        self.investor_re = None
        if terms:
            alt = "|".join(re.escape(t.lower()) for t in sorted(terms, key=len, reverse=True))
            self.investor_re = re.compile(r"(?<![a-z0-9])(?:%s)(?![a-z0-9])" % alt)
        self.source_prefixes = tuple(str(p).lower() for p in (cfg.get("india_source_prefixes") or []))


def india_rank(domain: str, investors: Iterable[str], sources: Iterable[str], rules: IndiaRules) -> int:
    d = (domain or "").lower()
    if any(d.endswith(t) for t in rules.tlds):
        return 0
    if rules.investor_re is not None and any(rules.investor_re.search((i or "").lower()) for i in investors):
        return 0
    if rules.source_prefixes and any((s or "").lower().startswith(rules.source_prefixes) for s in sources):
        return 0
    return 1


def _ago(now: str, days: float) -> str:
    return (datetime.fromisoformat(now) - timedelta(days=days)).isoformat(timespec="seconds")


def _sources(raw: Optional[str]) -> List[str]:
    return [x.strip() for x in (raw or "").split(";") if x.strip()]


def known_boards(boards: Iterable[Dict], skip: Optional[Dict] = None) -> Dict[str, Any]:
    """What the registry already covers: board domains, board company keys and (ats, token.lower()) keys,
    plus "skip": registry/skip_boards.csv keys ({(ats, token.lower()): reason}) that are never added."""
    out: Dict[str, Any] = {"domains": set(), "names": set(), "keys": set(), "skip": dict(skip or {})}
    for b in boards:
        d = (b.get("domain") or "").strip().lower()
        if d:
            out["domains"].add(d[4:] if d.startswith("www.") else d)
        k = company_key(b.get("company"))
        if k:
            out["names"].add(k)
        out["keys"].add(((b.get("ats") or "").strip(), (b.get("token") or "").strip().lower()))
    return out


def select_candidates(companies: Iterable[Dict], states: Dict[str, Dict], now: str, *,
                      known: Optional[Dict[str, Set]] = None, priorities: Optional[List[int]] = None,
                      recheck_days: float = 30, error_retry_days: float = 1, discovery_cfg: Optional[Dict] = None,
                      rng: Optional[random.Random] = None) -> List[Dict]:
    """pending companies (no state row, or status 'pending'), 'none' rows older than recheck_days and 'error'
    rows older than error_retry_days, sorted by (priority, india_rank, random within the band). A 'found' row
    whose board is not in the registry (the registry commit was lost) counts as pending, so it self-heals.
    Pending companies whose domain the registry already has a board for are left out."""
    rules = IndiaRules(discovery_cfg if discovery_cfg is not None else DISCOVERY_CFG)
    rng = rng or random.Random()
    none_cut, err_cut = _ago(now, recheck_days), _ago(now, error_retry_days)
    known = known or {"domains": set(), "names": set(), "keys": set()}
    known_keys = known.get("keys") or set()
    skip_keys = known.get("skip") or {}
    rows = []
    seen: Set[str] = set()
    for c in sorted(companies, key=lambda c: (c.get("domain") or "").lower()):
        domain = (c.get("domain") or "").strip().lower()
        if not domain or domain in seen:
            continue
        seen.add(domain)
        try:
            pri = int(c.get("priority") or 4)
        except (TypeError, ValueError):
            pri = 4
        if priorities and pri not in priorities:
            continue
        st = states.get(domain) or {}
        status = st.get("status") or "pending"
        checked = st.get("checked_at") or ""
        if status == "found":
            key = ((st.get("ats") or "").strip(), (st.get("slug") or "").strip().lower())
            if key[0] and key[1] and key not in known_keys and key not in skip_keys:
                status = "pending"  # found earlier, but the board never reached the registry
        if status == "pending":
            if domain in known["domains"]:
                continue
        elif not ((status == "none" and checked <= none_cut) or (status == "error" and checked <= err_cut)):
            continue
        d = {"domain": domain, "name": c.get("name") or "", "sector": c.get("sector") or "",
             "sources": _sources(c.get("sources")), "priority": pri, "status": status,
             "attempts": int(st.get("attempts") or 0), "checked_at": st.get("checked_at")}
        d["india_rank"] = india_rank(domain, [], d["sources"], rules)
        rows.append(d)
    keyed = [((r["priority"], r["india_rank"], rng.random()), r) for r in rows]
    keyed.sort(key=lambda kv: kv[0])
    return [r for _, r in keyed]


# ---------- worker side (no SQLite here) ----------

@dataclass
class Outcome:
    status: str  # found | none | skipped | error
    note: str = ""
    ats: Optional[str] = None
    slug: Optional[str] = None
    method: Optional[str] = None
    careers_url: Optional[str] = None
    jobs_seen: Optional[int] = None
    error: Optional[str] = None
    board_name: Optional[str] = None


MAX_AMBIGUOUS_CANDIDATES = 3


def default_jobs(ats: str, slug: str, name: str, client: Any) -> Optional[List[Any]]:
    """The board's jobs via its reader (None when the ATS has no reader). Raises ValueError/HTTPStatusError
    when the board is missing."""
    fn = FETCHERS.get(ats)
    if fn is None:
        return None
    return list(fn(slug, name or "", client) or [])


def _board_missing(e: Exception) -> bool:
    if isinstance(e, ValueError):
        return True
    return isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (404, 410)


def _err(e: BaseException) -> str:
    return ("%s: %s" % (type(e).__name__, e))[:300]


def _validate_board(name: str, domain: str, ats: str, slug: str, jobs: List[Any], india_terms: List[str],
                    http: Any, robots: Any, strict: bool = False) -> tuple:
    """(accepted, board_name). The board name is fetched (one request) only when no job mentions the domain."""
    if not jobs:
        return False, None
    board: Optional[str] = None
    if not guess_mod._domain_hit(domain, jobs):
        board = guess_mod.board_name(ats, slug, http, robots)
    # board already looked up: client=None so validate doesn't fetch it a second time
    ok = guess_mod.validate(name, domain, jobs, india_terms, slug=slug, board=board, ats=ats, client=None,
                            robots=robots, strict=strict)
    return ok, board


def process_company(row: Dict, http: Any, robots: sitescan.RobotsCache, india_terms: List[str],
                    scan_fn: Callable, guess_fn: Callable, jobs_fn: Callable) -> Outcome:
    """Site scan, then (if needed) slug guess. method records which path accepted the board:
    site_scan (slug resembles the company, board has jobs), site_scan_validated (scan found one board whose
    slug doesn't resemble the company; its jobs passed guess.validate), site_scan_candidate (scan found
    several unrelated boards; the first of up to 3 that validated), slug_guess."""
    domain, name = row["domain"], row.get("name") or ""
    try:
        res = scan_fn(domain, http, robots, name=name)
    except sitescan.RobotsError as e:
        return Outcome("error", note="robots_error", error=_err(e))
    except Exception as e:
        return Outcome("error", note="scan_error", error=_err(e))
    note = res.note or "none"
    careers_url = res.careers_url
    if note == "robots_error":
        return Outcome("error", note=note, error="robots_error")
    if note == "found" and res.ats and res.slug and not res.needs_validation:
        jobs: Optional[List[Any]] = None
        missing = False
        try:
            jobs = jobs_fn(res.ats, res.slug, name, http)
        except Exception as e:
            missing = _board_missing(e)  # transport trouble: trust the site link, count unknown
        if not missing and (jobs is None or len(jobs) > 0):
            return Outcome("found", note="found", ats=res.ats, slug=res.slug, method=res.method or "site_scan",
                           careers_url=careers_url, jobs_seen=len(jobs) if jobs is not None else None)
        note = "custom"  # stale/empty board link: treat the page as a custom careers page and guess
    elif note == "found" and res.ats and res.slug:
        # one board whose slug doesn't resemble the company: accept only if its jobs validate
        try:
            jobs = jobs_fn(res.ats, res.slug, name, http)
        except Exception as e:
            if not _board_missing(e):
                return Outcome("error", note="validate_error", careers_url=careers_url, error=_err(e))
            jobs = []
        ok, board = _validate_board(name, domain, res.ats, res.slug, jobs or [], india_terms, http, robots)
        if ok:
            return Outcome("found", note="found", ats=res.ats, slug=res.slug, method="site_scan_validated",
                           careers_url=careers_url, jobs_seen=len(jobs or []), board_name=board)
        note = "custom"
    elif note == "ambiguous":
        for ats, slug in list(res.candidates or [])[:MAX_AMBIGUOUS_CANDIDATES]:
            try:
                jobs = jobs_fn(ats, slug, name, http)
            except Exception:
                continue
            ok, board = _validate_board(name, domain, ats, slug, jobs or [], india_terms, http, robots,
                                       strict=True)
            if ok:
                return Outcome("found", note=note, ats=ats, slug=slug, method="site_scan_candidate",
                               careers_url=careers_url, jobs_seen=len(jobs or []), board_name=board)
    if note in ("robots", "challenge"):
        return Outcome("skipped", note=note, error=note)
    if note == "unreachable":
        return Outcome("error", note=note, error="unreachable")
    if note not in ("none", "custom", "ambiguous"):
        return Outcome("none", note=note, careers_url=careers_url)
    try:
        g = guess_fn(name, domain, http, india_terms, robots=robots)
    except guess_mod.GuessTransportError as e:
        return Outcome("error", note=note, careers_url=careers_url, error=_err(e))
    except Exception as e:
        return Outcome("error", note=note, careers_url=careers_url, error=_err(e))
    if g is not None:
        return Outcome("found", note=note, ats=g.ats, slug=g.slug, method=g.method or "slug_guess",
                       careers_url=careers_url, jobs_seen=g.jobs_seen, board_name=getattr(g, "board_name", None))
    return Outcome("none", note=note, careers_url=careers_url)


class _RequestCounter:
    """Thread-safe request counter in front of a client; everything else is forwarded."""

    def __init__(self, client: Any):
        self._c = client
        self._lock = threading.Lock()
        self.n = 0

    def _wrap(self, fn):
        def w(*a, **kw):
            with self._lock:
                self.n += 1
            return fn(*a, **kw)
        return w

    def __getattr__(self, name):
        attr = getattr(self._c, name)
        if name in ("get", "post", "head", "request", "stream"):
            return self._wrap(attr)
        return attr


# ---------- main-thread side ----------

def board_row(row: Dict, o: "Outcome", today: str) -> Dict[str, str]:
    """A registry/boards.csv row for a found board."""
    return {"ats": o.ats or "", "token": o.slug or "", "company": row.get("name") or row["domain"],
            "domain": row["domain"], "sector": row.get("sector") or "",
            "region": "india" if row.get("india_rank") == 0 else "global", "method": o.method or "",
            "status": "active", "last_checked": today}


def _apply(conn: sqlite3.Connection, boards: List[Dict], known: Dict[str, Set], row: Dict, o: Outcome, now: str,
           summary: Dict) -> None:
    domain = row["domain"]
    attempts = int(row.get("attempts") or 0)
    status, error = o.status, o.error
    if status == "error":
        attempts += 1
        if attempts >= MAX_ERROR_ATTEMPTS:
            status = "none"
    else:
        attempts = 0
    if status == "found" and (o.ats, (o.slug or "").lower()) in known.get("skip", {}):
        # registry/skip_boards.csv: never added; 'none' so the row is rechecked on the normal schedule
        status, error = "none", "skip_board: %s" % known["skip"][(o.ats, (o.slug or "").lower())]
        summary["skipped_boards"] = summary.get("skipped_boards", 0) + 1
    if status == "found":
        key = (o.ats, (o.slug or "").lower())
        if key in known["keys"]:
            summary["boards_linked"] += 1
        else:
            new = board_row(row, o, now[:10])
            boards.append(new)
            known["keys"].add(key)
            known["domains"].add(domain)
            summary["boards_added"] += 1
            summary["new_boards"].append("%s/%s (%s, %s)" % (o.ats, o.slug, domain, o.method))
        summary["found"] += 1
        summary["methods"][o.method] += 1
        summary["ats"][o.ats] += 1
    found = status == "found"
    dstore.save(conn, domain, {
        "status": status, "ats": o.ats if found else None, "slug": o.slug if found else None,
        "method": o.method if found else None, "careers_url": o.careers_url, "jobs_seen": o.jobs_seen,
        "checked_at": now, "attempts": attempts, "error": error, "board_name": o.board_name if found else None})
    summary["statuses"][status] += 1
    summary["notes"][o.note or status] += 1


def _fmt_counts(c: Dict[str, int]) -> str:
    return " ".join("%s=%d" % kv for kv in sorted(c.items()))


def _fmt_dur(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    return "%dh%02dm" % (h, rem // 60) if h else "%dm%02ds" % divmod(rem, 60)


def _emit(line: str, echo: Callable, log_path: Optional[Path]) -> None:
    try:
        echo(line)
    except Exception:
        pass
    if log_path is not None:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a") as f:
                f.write("%s %s\n" % (datetime.now().isoformat(timespec="seconds"), line))
        except OSError:
            pass


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def discover(conn: sqlite3.Connection, client: Any, limiter: Any = None, now: Optional[str] = None, *,
             companies: Iterable[Dict], boards: List[Dict], skip: Optional[Dict] = None,
             limit: Optional[int] = None, hours: Optional[float] = None, priorities: Optional[List[int]] = None,
             workers: int = 24, recheck_days: float = 30, error_retry_days: float = 1,
             scan_fn: Optional[Callable] = None, guess_fn: Optional[Callable] = None,
             jobs_fn: Optional[Callable] = None,
             discovery_cfg: Optional[Dict] = None, india_terms: Optional[List[str]] = None,
             stop: Optional[threading.Event] = None, clock: Callable[[], float] = time.monotonic,
             rng: Optional[random.Random] = None, log_path: Optional[Path] = None, progress_every: int = 100,
             mode: str = "bulk", grace_seconds: float = GRACE_SECONDS, echo: Callable = print) -> Dict:
    """Discover boards for the selected companies (registry/companies.csv rows). Found boards not yet in
    `boards` (registry/boards.csv rows) are appended to it; the caller saves it. Stops on limit, deadline
    (hours) or the stop event; in-flight work then gets grace_seconds to finish and is saved. Returns a
    summary dict (new_boards lists the boards added)."""
    dstore.init(conn)
    now = now or utcnow()
    started_wall = utcnow()
    if discovery_cfg is None:
        discovery_cfg = DISCOVERY_CFG
    if india_terms is None:
        india_terms = list(INDIA_TERMS)
    scan_fn = scan_fn or sitescan.scan
    jobs_fn = jobs_fn or default_jobs
    if guess_fn is None:
        def guess_fn(name, domain, http, terms, robots=None):
            return guess_mod.guess(name, domain, http, terms, robots=robots)
    stop = stop or threading.Event()

    known = known_boards(boards, skip)
    rows = select_candidates(companies, dstore.load(conn), now, known=known, priorities=priorities,
                             recheck_days=recheck_days, error_retry_days=error_retry_days,
                             discovery_cfg=discovery_cfg, rng=rng)
    if limit is not None:
        rows = rows[:max(0, int(limit))]

    http = LimitedClient(client, limiter) if limiter is not None else client
    counter = _RequestCounter(http)
    robots = sitescan.RobotsCache()
    t0 = clock()
    deadline = t0 + hours * 3600.0 if hours is not None else None
    total = len(rows)
    summary: Dict[str, Any] = {
        "mode": mode, "total": total, "processed": 0, "found": 0, "boards_added": 0, "boards_linked": 0,
        "new_boards": [], "statuses": Counter(), "notes": Counter(), "methods": Counter(), "ats": Counter(),
        "stopped": "done", "abandoned": 0,
    }

    def past_deadline() -> bool:
        return deadline is not None and clock() >= deadline

    def work(row: Dict):
        if stop.is_set() or past_deadline():
            return None
        return process_company(row, counter, robots, india_terms, scan_fn, guess_fn, jobs_fn)

    def progress() -> None:
        done = summary["processed"]
        elapsed = max(1e-6, clock() - t0)
        rate = done / elapsed * 60.0
        eta = (total - done) / rate * 60.0 if rate > 0 else 0
        _emit("discovery %s: %d/%d found=%d (%.1f%%) [%s] %.1f/min reqs=%d ETA %s" % (
            mode, done, total, summary["found"], 100.0 * summary["found"] / max(1, done),
            _fmt_counts(summary["notes"]), rate, counter.n, _fmt_dur(eta)), echo, log_path)

    _emit("discovery %s: start, %d companies selected (limit=%s hours=%s priorities=%s workers=%d)" % (
        mode, total, limit, hours, priorities, workers), echo, log_path)
    it = iter(rows)
    pending: Dict[Any, Dict] = {}
    stop_at: Optional[float] = None
    pool = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="discover")
    try:
        exhausted = False
        while True:
            halted = stop.is_set() or past_deadline()
            if halted and summary["stopped"] == "done":
                summary["stopped"] = "signal" if stop.is_set() else "deadline"
            if not halted and not exhausted:
                while len(pending) < max(1, workers) * 2:
                    row = next(it, None)
                    if row is None:
                        exhausted = True
                        break
                    pending[pool.submit(work, row)] = row
            if not pending:
                break
            if halted:
                if stop_at is None:
                    stop_at = clock()
                    _emit("discovery %s: stopping (%s), waiting for %d in-flight" % (
                        mode, summary["stopped"], len(pending)), echo, log_path)
                elif clock() - stop_at >= grace_seconds:
                    summary["abandoned"] = len(pending)
                    break
            done, _ = wait(list(pending), timeout=0.5, return_when=FIRST_COMPLETED)
            for fut in done:
                row = pending.pop(fut)
                try:
                    outcome = fut.result()
                except Exception as e:  # process_company catches everything; belt and braces
                    outcome = Outcome("error", note="worker_error", error=_err(e))
                if outcome is None:
                    continue
                _apply(conn, boards, known, row, outcome, now, summary)
                summary["processed"] += 1
                if progress_every and summary["processed"] % progress_every == 0:
                    progress()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        elapsed = clock() - t0
        summary["requests"] = counter.n
        summary["elapsed_s"] = round(elapsed, 1)
        summary["rate_per_min"] = round(summary["processed"] / elapsed * 60.0, 1) if elapsed > 0 else 0.0
        summary["requests_per_min"] = round(counter.n / elapsed * 60.0, 1) if elapsed > 0 else 0.0
        for k in ("statuses", "notes", "methods", "ats"):
            summary[k] = dict(summary[k])
        progress()
        try:
            conn.execute("INSERT INTO discovery_runs (mode, started_at, finished_at, summary) VALUES (?, ?, ?, ?)",
                         (mode, started_wall, utcnow(), json.dumps(summary)))
            conn.commit()
        except sqlite3.Error:
            pass
    _emit("discovery %s: finished (%s) processed=%d found=%d boards_added=%d linked=%d "
          "statuses[%s] methods[%s] ats[%s] elapsed=%s" % (
              mode, summary["stopped"], summary["processed"], summary["found"], summary["boards_added"],
              summary["boards_linked"], _fmt_counts(summary["statuses"]),
              _fmt_counts(summary["methods"]), _fmt_counts(summary["ats"]), _fmt_dur(summary["elapsed_s"])),
          echo, log_path)
    return summary


# ---------- status ----------

def status_report(conn: sqlite3.Connection, companies: Iterable[Dict], boards: Iterable[Dict]) -> Dict[str, Any]:
    dstore.init(conn)
    states = dstore.load(conn)
    known = known_boards(boards)
    status: Counter = Counter()
    priority: Counter = Counter()
    seen: Set[str] = set()
    for c in companies:
        d = (c.get("domain") or "").strip().lower()
        if not d or d in seen:
            continue
        seen.add(d)
        priority[str(c.get("priority") or "4")] += 1
        st = (states.get(d) or {}).get("status") or "pending"
        if st == "pending" and d in known["domains"]:
            st = "known"
        status[st] += 1
    ats = Counter(r["ats"] for r in states.values() if r["status"] == "found")
    methods = Counter(r["method"] for r in states.values() if r["status"] == "found")
    last = {r[0]: r[1] for r in conn.execute("SELECT mode, MAX(finished_at) FROM discovery_runs GROUP BY mode")}
    return {"status": dict(sorted(status.items())), "priority": dict(sorted(priority.items())),
            "ats": dict(ats.most_common()), "methods": dict(sorted(methods.items())), "last_runs": last,
            "total": sum(status.values())}
