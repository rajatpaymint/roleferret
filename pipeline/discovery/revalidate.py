"""Re-check already-found boards against the current (stricter) guess.validate.

Boards discovered by slug_guess / site_scan_validated / site_scan_candidate were accepted under older rules.
revalidate_found re-fetches each one and reports those that would now fail; with dry_run=False it also
resets the discovery_state row to 'none' and removes the board from the boards list (registry/boards.csv
rows, saved by the caller) when discovery added it and no other found company still uses it.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Callable, Dict, List, Optional, Sequence

from pipeline.discovery import guess as guess_mod
from pipeline.discovery import sitescan
from pipeline.discovery import store as dstore

DEFAULT_METHODS = ("slug_guess", "site_scan_validated", "site_scan_candidate")
DISCOVERY_METHODS = ("site_scan",) + DEFAULT_METHODS
FAIL_ERROR = "revalidate:failed"


def _default_jobs(ats: str, slug: str, name: str, client: Any) -> Optional[List[Any]]:
    from pipeline.discovery.run import default_jobs  # lazy: run imports sitescan/guess too
    return default_jobs(ats, slug, name, client)


def _remove_board_if_safe(states: Dict[str, Dict], boards: List[Dict], domain: str, ats: str, slug: str) -> bool:
    for d, r in states.items():
        if d != domain and r.get("status") == "found" and r.get("ats") == ats and \
                (r.get("slug") or "").lower() == slug.lower():
            return False
    for i, b in enumerate(boards):
        if b.get("ats") == ats and (b.get("token") or "").lower() == slug.lower() and \
                b.get("method") in DISCOVERY_METHODS:
            del boards[i]
            return True
    return False


def revalidate_found(conn: sqlite3.Connection, client: Any, india_terms: List[str], boards: List[Dict],
                     names: Optional[Dict[str, str]] = None, methods: Sequence[str] = DEFAULT_METHODS,
                     dry_run: bool = True, jobs_fn: Optional[Callable] = None, robots: Any = None) -> List[Dict]:
    """Rows (dicts with domain) that would now fail validation. `names` maps domain -> company name
    (registry/companies.csv). Boards that can't be re-fetched (missing, empty, transport trouble) are
    skipped: there is nothing to judge them on."""
    dstore.init(conn)
    jobs_fn = jobs_fn or _default_jobs
    robots = robots if robots is not None else sitescan.RobotsCache()
    names = names or {}
    states = dstore.load(conn)
    failed: List[Dict] = []
    for domain in sorted(states):
        row = dict(states[domain], domain=domain)
        if row["status"] != "found" or row.get("method") not in tuple(methods):
            continue
        ats, slug, name = row["ats"], row["slug"], names.get(domain, "")
        try:
            jobs = jobs_fn(ats, slug, name, client)
        except Exception:
            continue
        if not jobs:
            continue
        board = None
        if not guess_mod._domain_hit(domain, jobs):
            board = guess_mod.board_name(ats, slug, client, robots)
        ok = guess_mod.validate(name, domain, jobs, india_terms, slug=slug, board=board, ats=ats, client=None,
                                robots=robots, strict=row["method"] == "site_scan_candidate")
        if ok:
            continue
        failed.append(row)
        if not dry_run:
            row["board_deleted"] = _remove_board_if_safe(states, boards, domain, ats, slug)
            reset = dict(states[domain], status="none", ats=None, slug=None, method=None, jobs_seen=None,
                         board_name=None, attempts=0, error=FAIL_ERROR)
            dstore.save(conn, domain, reset)
            states[domain] = reset
    return failed
