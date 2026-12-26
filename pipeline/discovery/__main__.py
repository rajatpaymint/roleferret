"""python -m pipeline.discovery {nightly,bulk,status,health,revalidate}

Companies come from registry/companies.csv, progress is kept in state/pipeline.db (discovery_state) and
found boards are appended to registry/boards.csv. All HTTP goes through a per-host rate limiter
(1 request/second per host by default, raised by robots.txt Crawl-delay).
"""
from __future__ import annotations

import argparse
import signal
import sys
import threading
from datetime import date
from pathlib import Path
from typing import List, Optional

import httpx

from pipeline import registry_io, state
from pipeline.discovery import health, run
from pipeline.ratelimit import HostLimiter, LimitedClient
from pipeline.relevance import INDIA_TERMS

HOST_INTERVAL = 1.0


def _install_stop(stop: threading.Event):
    """SIGINT/SIGTERM set the stop event (finish in-flight work, save). A second signal aborts."""
    previous = {}

    def handler(signum, frame):
        if stop.is_set():
            signal.signal(signum, signal.SIG_DFL)
            raise KeyboardInterrupt
        print("\nstop requested: finishing in-flight companies (Ctrl-C again to abort)", flush=True)
        stop.set()

    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, handler)
    return previous


def _restore(previous) -> None:
    for sig, h in previous.items():
        try:
            signal.signal(sig, h)
        except (ValueError, TypeError):
            pass


def _registry(args: argparse.Namespace) -> Optional[Path]:
    return Path(args.registry) if args.registry else None


def _run(args: argparse.Namespace, mode: str, limit: Optional[int], priorities: Optional[List[int]]) -> int:
    from pipeline.fetch import USER_AGENT
    reg = _registry(args)
    boards = registry_io.load_boards(reg)
    n_before = len(boards)
    conn = state.open_state(args.state)
    stop = threading.Event()
    previous = _install_stop(stop)
    try:
        with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
            summary = run.discover(conn, client, HostLimiter(default_interval=HOST_INTERVAL), None,
                                   companies=registry_io.load_companies(reg), boards=boards,
                                   skip=registry_io.load_skip_boards(reg), limit=limit,
                                   hours=args.hours, priorities=priorities, workers=args.workers, stop=stop,
                                   log_path=Path(args.log) if args.log else None, mode=mode,
                                   echo=lambda s: print(s, flush=True))
    finally:
        _restore(previous)
        conn.close()
    if len(boards) != n_before:
        registry_io.save_boards(boards, reg)
    for b in summary.get("new_boards") or []:
        print("new board:", b)
    print("summary:", {k: v for k, v in summary.items() if k != "new_boards"})
    return 0


def cmd_bulk(args: argparse.Namespace) -> int:
    pri = [int(p) for p in args.priority.split(",") if p.strip()] if args.priority else None
    return _run(args, "bulk", args.limit, pri)


def cmd_nightly(args: argparse.Namespace) -> int:
    return _run(args, "nightly", args.limit if args.limit is not None else run.NIGHTLY_LIMIT, None)


def _fmt(d: dict, prefix: str = "") -> str:
    return ", ".join("%s%s=%d" % (prefix, k, v) for k, v in d.items()) or "-"


def cmd_status(args: argparse.Namespace) -> int:
    reg = _registry(args)
    conn = state.open_state(args.state)
    try:
        rep = run.status_report(conn, registry_io.load_companies(reg), registry_io.load_boards(reg))
    finally:
        conn.close()
    print("discovery: %d companies" % rep["total"])
    print("by status:", _fmt(rep["status"]))
    print("by priority:", _fmt(rep["priority"], "p"))
    print("found by ats:", _fmt(rep["ats"]))
    print("found by method:", _fmt(rep["methods"]))
    for mode, when in sorted(rep["last_runs"].items()):
        print("last %s run: %s" % (mode, when))
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    reg = _registry(args)
    boards = registry_io.load_boards(reg)
    conn = state.open_state(args.state)
    try:
        h = state.board_health(conn)
    finally:
        conn.close()
    changes = health.check(boards, h, date.today().isoformat(), threshold=args.threshold)
    if changes["dead"] or changes["reactivated"]:
        registry_io.save_boards(boards, reg)
    for name in changes["dead"]:
        print("dead:", name)
    for name in changes["reactivated"]:
        print("reactivated:", name)
    print("health: %d boards with health data, %d marked dead, %d reactivated" % (
        len(h), len(changes["dead"]), len(changes["reactivated"])))
    return 0


def cmd_revalidate(args: argparse.Namespace) -> int:
    from pipeline.discovery import revalidate
    from pipeline.fetch import USER_AGENT
    reg = _registry(args)
    boards = registry_io.load_boards(reg)
    n_before = len(boards)
    names = {c["domain"].lower(): c["name"] for c in registry_io.load_companies(reg)}
    conn = state.open_state(args.state)
    try:
        with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
            failed = revalidate.revalidate_found(conn, LimitedClient(client, HostLimiter(default_interval=HOST_INTERVAL)),
                                                 list(INDIA_TERMS), boards, names, dry_run=not args.apply)
    finally:
        conn.close()
    if len(boards) != n_before:
        registry_io.save_boards(boards, reg)
    for r in failed:
        print("FAIL %s %s/%s (%s)%s" % (r["domain"], r["ats"], r["slug"], r["method"],
                                         " [board removed]" if r.get("board_deleted") else ""))
    print("revalidate: %d would fail%s" % (len(failed), "" if args.apply else " (dry run; --apply to reset)"))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.discovery")
    ap.add_argument("--state", default=state.DEFAULT_PATH)
    ap.add_argument("--registry", default=None, help="registry directory (default: registry/)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, hlp in (("bulk", cmd_bulk, "resumable bulk pass; Ctrl-C finishes in-flight work and saves"),
                          ("nightly", cmd_nightly, "top-up: new companies plus rechecks")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("--limit", type=int, default=None)
        p.add_argument("--hours", type=float, default=None)
        p.add_argument("--workers", type=int, default=24)
        p.add_argument("--log", default=None, help="append progress lines to this file")
        if name == "bulk":
            p.add_argument("--priority", default=None, help="comma-separated priorities, e.g. 1,2")
        p.set_defaults(func=fn)
    p = sub.add_parser("status", help="counts by status/priority/ats")
    p.set_defaults(func=cmd_status)
    p = sub.add_parser("health", help="mark failing boards dead, reactivate dead boards that work again")
    p.add_argument("--threshold", type=int, default=health.DEAD_AFTER)
    p.set_defaults(func=cmd_health)
    p = sub.add_parser("revalidate", help="re-check found boards (slug_guess/site_scan_*) against current rules")
    p.add_argument("--apply", action="store_true", help="reset failing rows to 'none' and remove their boards")
    p.set_defaults(func=cmd_revalidate)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
