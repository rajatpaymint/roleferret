"""Pipeline state in SQLite (state/pipeline.db, persisted between CI runs with actions/cache).

Tables:
  seen_urls     Getro job URLs already evaluated (url -> first_seen, relevant 0/1)
  org_affinity  per (board_host, org_slug): pages fetched (total) and how many were in India
  job_seen      first/last date each published job id was seen ("new today")
  board_health  per (ats, token): consecutive failures, last success, last job count, last error
  getro_jobs    Getro job pages already parsed (the reader fetches each page once, so fetch re-emits
                cached jobs while their URL is still in the board's sitemap)

Readers never touch SQLite: the main thread builds a run context with load_context (same shape the
Getro reader expects: seen_urls dict, seen_new queue, org_affinity dict, affinity_new queue) and
writes the queued results back with flush_context after the run.
"""
from __future__ import annotations

import json
import queue
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

DEFAULT_PATH = "state/pipeline.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_urls (
    url TEXT PRIMARY KEY,
    first_seen TEXT,
    relevant INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS org_affinity (
    board_host TEXT NOT NULL,
    org_slug TEXT NOT NULL,
    india INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (board_host, org_slug)
);
CREATE TABLE IF NOT EXISTS job_seen (
    job_id TEXT PRIMARY KEY,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS board_health (
    ats TEXT NOT NULL,
    token TEXT NOT NULL,
    fail_count INTEGER NOT NULL DEFAULT 0,
    last_ok TEXT,
    last_jobs INTEGER,
    last_error TEXT,
    PRIMARY KEY (ats, token)
);
CREATE TABLE IF NOT EXISTS getro_jobs (
    url TEXT PRIMARY KEY,
    board TEXT NOT NULL,
    job TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS getro_jobs_board ON getro_jobs(board);
"""


def open_state(path: str = DEFAULT_PATH) -> sqlite3.Connection:
    """Open (creating if needed) the state DB in WAL mode with a 30s busy timeout."""
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def _today(today: Optional[str]) -> str:
    return today or date.today().isoformat()


def _drain(q) -> List[tuple]:
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out


def load_context(conn: sqlite3.Connection, context: Optional[Dict] = None) -> Dict:
    """Run-level data for readers, prepared on the main thread so workers never touch SQLite:
    seen_urls (dict url -> relevant), seen_new (queue of (url, relevant)), org_affinity
    (dict (board_host, org_slug) -> (india, total)), affinity_new (queue of
    (board_host, org_slug, is_india)) and getro_stats (per-board crawl counters)."""
    ctx = context if context is not None else {}
    if "seen_urls" not in ctx:
        ctx["seen_urls"] = {r[0]: int(r[1] or 0) for r in conn.execute("SELECT url, relevant FROM seen_urls")}
    if "org_affinity" not in ctx:
        ctx["org_affinity"] = {(r[0], r[1]): (int(r[2]), int(r[3]))
                               for r in conn.execute("SELECT board_host, org_slug, india, total FROM org_affinity")}
    ctx.setdefault("seen_new", queue.Queue())
    ctx.setdefault("affinity_new", queue.Queue())
    ctx.setdefault("getro_stats", {})
    return ctx


def flush_context(conn: sqlite3.Connection, ctx: Optional[Dict], today: Optional[str] = None) -> Tuple[int, int]:
    """Write the queued seen URLs and org-affinity observations to the DB (and the in-memory dicts).

    A seen URL keeps its first_seen and only ever upgrades relevant (0 -> 1). Affinity counts add up.
    Returns (seen tuples drained, affinity tuples drained).
    """
    ctx = ctx or {}
    now = _today(today)
    n_seen = n_aff = 0
    q = ctx.get("seen_new")
    if q is not None:
        rows = [(url, now, int(bool(rel))) for url, rel in _drain(q)]
        n_seen = len(rows)
        if rows:
            conn.executemany(
                """INSERT INTO seen_urls(url, first_seen, relevant) VALUES (?, ?, ?)
                   ON CONFLICT(url) DO UPDATE SET relevant = excluded.relevant
                   WHERE excluded.relevant > seen_urls.relevant""", rows)
            seen = ctx.get("seen_urls")
            if isinstance(seen, dict):
                for url, _, rel in rows:
                    seen[url] = max(rel, seen.get(url, 0))
    q = ctx.get("affinity_new")
    if q is not None:
        items = _drain(q)
        n_aff = len(items)
        agg: Dict[Tuple[str, str], List[int]] = {}
        for host, org, india in items:
            a = agg.setdefault((host, org), [0, 0])
            a[0] += int(bool(india))
            a[1] += 1
        if agg:
            conn.executemany(
                """INSERT INTO org_affinity(board_host, org_slug, india, total) VALUES (?, ?, ?, ?)
                   ON CONFLICT(board_host, org_slug) DO UPDATE SET india = india + excluded.india,
                       total = total + excluded.total""",
                [(h, o, a[0], a[1]) for (h, o), a in agg.items()])
            known = ctx.get("org_affinity")
            if isinstance(known, dict):
                for key, a in agg.items():
                    i, t = known.get(key, (0, 0))
                    known[key] = (i + a[0], t + a[1])
    conn.commit()
    return n_seen, n_aff


def mark_seen(conn: sqlite3.Connection, job_ids: Iterable[str], today: Optional[str] = None) -> Dict[str, str]:
    """Record that these job ids were seen today; returns {job_id: first_seen}."""
    now = _today(today)
    ids = list(dict.fromkeys(job_ids))
    if not ids:
        return {}
    conn.executemany(
        """INSERT INTO job_seen(job_id, first_seen, last_seen) VALUES (?, ?, ?)
           ON CONFLICT(job_id) DO UPDATE SET last_seen = excluded.last_seen""",
        [(i, now, now) for i in ids])
    conn.commit()
    out: Dict[str, str] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ",".join("?" * len(chunk))
        for job_id, first in conn.execute(f"SELECT job_id, first_seen FROM job_seen WHERE job_id IN ({marks})", chunk):
            out[job_id] = first
    return out


def record_board(conn: sqlite3.Connection, ats: str, token: str, ok: bool, n_jobs: int = 0,
                 error: Optional[str] = None, today: Optional[str] = None) -> None:
    """Update board health: success resets fail_count and stores the job count; failure increments it."""
    now = _today(today)
    if ok:
        conn.execute(
            """INSERT INTO board_health(ats, token, fail_count, last_ok, last_jobs, last_error)
               VALUES (?, ?, 0, ?, ?, NULL)
               ON CONFLICT(ats, token) DO UPDATE SET fail_count = 0, last_ok = excluded.last_ok,
                   last_jobs = excluded.last_jobs, last_error = NULL""",
            (ats, token, now, int(n_jobs)))
    else:
        conn.execute(
            """INSERT INTO board_health(ats, token, fail_count, last_ok, last_jobs, last_error)
               VALUES (?, ?, 1, NULL, NULL, ?)
               ON CONFLICT(ats, token) DO UPDATE SET fail_count = fail_count + 1,
                   last_error = excluded.last_error""",
            (ats, token, (error or "")[:500]))
    conn.commit()


def board_health(conn: sqlite3.Connection) -> Dict[Tuple[str, str], dict]:
    """(ats, token) -> {fail_count, last_ok, last_jobs, last_error}."""
    return {(r[0], r[1]): {"fail_count": r[2], "last_ok": r[3], "last_jobs": r[4], "last_error": r[5]}
            for r in conn.execute("SELECT ats, token, fail_count, last_ok, last_jobs, last_error FROM board_health")}


GETRO_SHRINK_RATIO = 0.5  # more than this share of a board's cached URLs missing = a bad sitemap day
GETRO_STALE_DAYS = 7      # on bad sitemap days, cached URLs missing for this long are still dropped


def sync_getro_jobs(conn: sqlite3.Connection, board: str, new_jobs: List[Dict[str, Any]],
                    live_urls: Optional[Set[str]], today: Optional[str] = None) -> List[Dict[str, Any]]:
    """Cache this run's freshly parsed Getro jobs (dicts with a "url") for `board`, drop cached jobs whose
    URL left the board's sitemap, and return the cached jobs still live that are not among new_jobs.

    A dropped URL also loses its seen_urls row (same transaction), so the reader fetches it again if it
    comes back; otherwise it would stay "seen relevant" with no cached job and be lost for good.

    Bad sitemap day: when live_urls is empty, or more than GETRO_SHRINK_RATIO of the board's cached URLs
    are missing from it, nothing is dropped except cached URLs not live for GETRO_STALE_DAYS (so a
    genuine mass removal still clears eventually). Missing URLs are not returned either way.

    live_urls None (the reader did not report its sitemap) keeps the cache untouched and returns [].
    """
    now = _today(today)
    with conn:  # one transaction: cache upserts, deletions and their seen_urls rows
        conn.executemany(
            """INSERT INTO getro_jobs(url, board, job, last_seen) VALUES (?, ?, ?, ?)
               ON CONFLICT(url) DO UPDATE SET board = excluded.board, job = excluded.job,
                   last_seen = excluded.last_seen""",
            [(j["url"], board, json.dumps(j), now) for j in new_jobs if j.get("url")])
        if live_urls is None:
            return []
        fresh = {j.get("url") for j in new_jobs}
        rows = conn.execute("SELECT url, job, last_seen FROM getro_jobs WHERE board = ?", (board,)).fetchall()
        out: List[Dict[str, Any]] = []
        missing: List[Tuple[str, str]] = []
        for url, job, last_seen in rows:
            if url not in live_urls:
                missing.append((url, last_seen))
            elif url not in fresh:
                out.append(json.loads(job))
        bad_day = bool(rows) and (not live_urls or len(missing) > GETRO_SHRINK_RATIO * len(rows))
        if bad_day:
            cutoff = (date.fromisoformat(now) - timedelta(days=GETRO_STALE_DAYS)).isoformat()
            gone = [(url,) for url, last_seen in missing if (last_seen or "") < cutoff]
        else:
            gone = [(url,) for url, _ in missing]
        if gone:
            conn.executemany("DELETE FROM getro_jobs WHERE url = ?", gone)
            conn.executemany("DELETE FROM seen_urls WHERE url = ?", gone)
        if out:
            conn.executemany("UPDATE getro_jobs SET last_seen = ? WHERE url = ?", [(now, j["url"]) for j in out])
    return out
