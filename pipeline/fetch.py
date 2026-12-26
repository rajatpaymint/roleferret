"""Daily fetch: every active registry board -> normalised, region-filtered, de-duplicated job dicts.

The concurrency core (host interleaving, retries with Retry-After, outage guard, time budget) is ported
from an earlier single-user prototype. Worker threads only call reader functions (HTTP + parsing); every
SQLite write (board health, Getro seen URLs and job cache, first-seen dates) happens on the main thread.

CLI: python -m pipeline.fetch [--limit N] [--ats X] [--getro-cap N] --out state/jobs.jsonl
(exits 5 after writing its output when the run was an outage)
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import re
import sys
import time
from collections import OrderedDict, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from pipeline import registry_io, state
from pipeline.models import RawJob
from pipeline.ratelimit import HostLimiter, LimitedClient
from pipeline.regions import INDIA, REMOTE, classify
from pipeline.relevance import norm
from pipeline.sources.registry import FETCHERS

USER_AGENT = "RoleFerret/0.1 (open-source startup job index; +https://roleferret.com)"
MAX_WORKERS = 16
BUDGET_SECONDS = 6600
OUTAGE_MIN_ATTEMPTED = 5
OUTAGE_TRANSPORT_SHARE = 0.8
OUTAGE_EXIT = 5  # CLI exit code when the run was an outage (output is still written)
RETRY_AFTER_CAP = 30.0
RETRY_DELAYS = (5, 15)
DEAD_RETRY_DAYS = 30
MAX_DESCRIPTION = 20000
MAX_LOCATIONS = 3
VC_PLATFORMS = ("consider", "getro", "z47", "careers_diff")
_DNS_MARKERS = ("nodename nor servname", "name or service not known", "getaddrinfo", "no address associated")

# (name, fn, board). board: {ats, token, company, region, source_type, via}
Source = Tuple[str, Callable[[], List[RawJob]], Dict[str, str]]

# Readers that call a shared ATS API host, whatever the board token is.
_API_HOSTS = {
    "greenhouse": "boards-api.greenhouse.io",
    "lever": "api.lever.co",
    "ashby": "api.ashbyhq.com",
    "smartrecruiters": "api.smartrecruiters.com",
    "workable": "apply.workable.com",
    "rippling": "api.rippling.com",
    "kula": "careers.kula.ai",
}
# Readers that call a per-company subdomain.
_SUBDOMAIN_HOSTS = {
    "keka": "{}.keka.com",
    "zoho": "{}.zohorecruit.in",
    "freshteam": "{}.freshteam.com",
    "recruitee": "{}.recruitee.com",
    "breezy": "{}.breezy.hr",
    "bamboohr": "{}.bamboohr.com",
    "teamtailor": "{}.teamtailor.com",
}


def board_host(ats: str, token: str) -> str:
    """The host a board's reader mostly requests (the rate-limiter key), used to interleave sources."""
    if ats in _API_HOSTS:
        return _API_HOSTS[ats]
    if ats in _SUBDOMAIN_HOSTS and "/" not in token:
        return _SUBDOMAIN_HOSTS[ats].format(token.strip().lower())
    if ats == "careers_diff":
        try:
            from pipeline.sources.careers_diff import SITES
            return (urlsplit(SITES[token][0]).hostname or ats).lower()
        except Exception:
            pass
    if "//" in token or "." in token:
        host = urlsplit(token if "//" in token else "https://" + token).hostname
        if host:
            return host.lower()
    return ats


def _interleave(items: List[Tuple[str, Source]]) -> List[Source]:
    """Round-robin across hosts (in first-seen order) so concurrent workers spread over many limiters."""
    queues: "OrderedDict[str, Deque[Source]]" = OrderedDict()
    for host, src in items:
        queues.setdefault(host, deque()).append(src)
    out: List[Source] = []
    while queues:
        for host in list(queues):
            q = queues[host]
            out.append(q.popleft())
            if not q:
                del queues[host]
    return out


def _round_robin(groups: "OrderedDict[str, List[Any]]", n: int) -> List[Any]:
    """Up to n items taken one at a time from each group in turn."""
    qs = OrderedDict((k, deque(v)) for k, v in groups.items() if v)
    out: List[Any] = []
    while qs and len(out) < n:
        for k in list(qs):
            if len(out) >= n:
                break
            out.append(qs[k].popleft())
            if not qs[k]:
                del qs[k]
    return out


def _is_dns_error(e: BaseException) -> bool:
    seen = 0
    cur: Optional[BaseException] = e
    while cur is not None and seen < 5:
        msg = str(cur).lower()
        if any(m in msg for m in _DNS_MARKERS):
            return True
        cur = cur.__cause__ or cur.__context__
        seen += 1
    return False


def _retryable(e: Exception) -> bool:
    if isinstance(e, httpx.ConnectError) and _is_dns_error(e):
        return False  # the host does not resolve; retrying in 5s will not change that
    if isinstance(e, httpx.TransportError):
        return True
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        return code == 429 or code >= 500
    return False


def _retry_after(e: Exception) -> Optional[float]:
    """Seconds requested by a 429's Retry-After header (delta-seconds or HTTP date), capped; None if absent/invalid."""
    if not isinstance(e, httpx.HTTPStatusError) or e.response.status_code != 429:
        return None
    value = (e.response.headers.get("Retry-After") or "").strip()
    if not value:
        return None
    try:
        secs = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return None
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        secs = (when - datetime.now(timezone.utc)).total_seconds()
    secs = max(0.0, min(secs, RETRY_AFTER_CAP))
    return int(secs) if secs == int(secs) else secs


def _attempt(fn: Callable[[], List[RawJob]], sleep: Callable[[float], None],
             delays: Tuple[float, ...]) -> Tuple[Optional[List[RawJob]], Optional[Exception], int]:
    """Call fn, retrying transient errors. Returns (jobs, None, attempts) or (None, last_error, attempts)."""
    attempt = 0
    while True:
        attempt += 1
        try:
            return fn(), None, attempt
        except Exception as e:
            if not _retryable(e) or attempt > len(delays):
                return None, e, attempt
            wait_for = _retry_after(e)
            sleep(delays[attempt - 1] if wait_for is None else wait_for)


def _fetch_with_retry(fn: Callable[[], List[RawJob]], sleep: Callable[[float], None] = time.sleep,
                      delays: Tuple[float, ...] = RETRY_DELAYS) -> Tuple[List[RawJob], int]:
    """Call fn, retrying transient network errors. Returns (jobs, attempts); re-raises the last error."""
    jobs, err, attempts = _attempt(fn, sleep, delays)
    if err is not None:
        raise err
    return jobs or [], attempts


# ---- registry -> sources ----

def _dead_retry_due(ats: str, token: str, today: date) -> bool:
    """Dead boards get one retry a month, on a day spread by a hash of the board so they don't bunch up."""
    h = int(hashlib.sha1(f"{ats}:{token}".encode()).hexdigest()[:8], 16)
    return h % DEAD_RETRY_DAYS == today.toordinal() % DEAD_RETRY_DAYS


def _boards(boards: Sequence[Dict], vc_boards: Sequence[Dict], ats: Optional[str],
            today: date) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], int]:
    """(company boards, VC boards, dead boards skipped) as normalised board dicts with a reader."""
    company: List[Dict[str, str]] = []
    dead_skipped = 0
    for b in boards:
        a = (b.get("ats") or "").strip()
        if a not in FETCHERS or (ats and a != ats) or not b.get("token"):
            continue
        if (b.get("status") or "active").strip() == "dead" and not _dead_retry_due(a, b["token"], today):
            dead_skipped += 1
            continue
        company.append({"ats": a, "token": b["token"], "company": b.get("company") or "",
                        "region": b.get("region") or "global", "source_type": "company", "via": ""})
    vc: List[Dict[str, str]] = []
    for b in vc_boards:
        a = (b.get("platform") or "").strip()
        if a not in FETCHERS or (ats and a != ats) or not b.get("url"):
            continue
        vc.append({"ats": a, "token": b["url"], "company": b.get("name") or "",
                   "region": b.get("region") or "global",
                   "source_type": "vc_board" if a in VC_PLATFORMS else "company", "via": b.get("name") or ""})
    return company, vc, dead_skipped


def _pick_sample(company: List[Dict], vc: List[Dict], limit: int) -> List[Dict]:
    """A representative sample for --limit: a few VC boards (round-robin over platforms) plus company
    boards round-robin over ATS types."""
    n_vc = min(len(vc), max(1, limit // 25)) if vc else 0
    by_platform: "OrderedDict[str, List[Dict]]" = OrderedDict()
    for b in vc:
        by_platform.setdefault(b["ats"], []).append(b)
    by_ats: "OrderedDict[str, List[Dict]]" = OrderedDict()
    for b in sorted(company, key=lambda b: b["ats"]):
        by_ats.setdefault(b["ats"], []).append(b)
    picked_vc = _round_robin(by_platform, n_vc)
    return _round_robin(by_ats, limit - len(picked_vc)) + picked_vc


def build_sources(boards: Sequence[Dict], vc_boards: Sequence[Dict], http: Any, ats: Optional[str] = None,
                  limit: Optional[int] = None, today: Optional[date] = None) -> Tuple[List[Source], Dict[str, int]]:
    """One source per fetchable board (company + VC registries), interleaved by host."""
    today = today or date.today()
    company, vc, dead_skipped = _boards(boards, vc_boards, ats, today)
    chosen = _pick_sample(company, vc, limit) if limit else company + vc
    items: List[Tuple[str, Source]] = []
    names = set()
    for b in chosen:
        prefix = "vc-board" if b["source_type"] == "vc_board" else b["ats"]
        name = f"{prefix}:{b['company'] or b['token']}"
        if name in names:
            name = f"{name}#{b['token']}"
        names.add(name)
        fn = functools.partial(FETCHERS[b["ats"]], b["token"], b["company"], http)
        items.append((board_host(b["ats"], b["token"]), (name, fn, b)))
    info = {"company_boards": len(company), "vc_boards": len(vc), "dead_skipped": dead_skipped,
            "selected": len(chosen)}
    return _interleave(items), info


# ---- normalising ----

_DROP_PARAMS = re.compile(r"^(?:utm_.*|gh_src|ref|source|lever-source.*)$", re.I)


def canonical_url(url: str) -> str:
    """Lowercase scheme/host, no fragment, no tracking params, sorted query, no trailing slash."""
    p = urlsplit((url or "").strip())
    query = urlencode(sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                             if not _DROP_PARAMS.match(k)))
    path = p.path.rstrip("/") or "/"
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), path, query, ""))


def job_id(url: str) -> str:
    return hashlib.sha1(canonical_url(url).encode("utf-8")).hexdigest()[:12]


def to_job(raw: RawJob, board: Dict[str, str], region: str) -> Dict[str, Any]:
    return {
        "id": job_id(raw.url),
        "title": (raw.title or "").strip(),
        "company": (raw.company or board.get("company") or "").strip(),
        "location": (raw.location or "").strip(),
        "remote": bool(raw.remote),
        "url": raw.url,
        "apply_url": raw.apply_url or "",
        "source": raw.source or board["ats"],
        "source_type": board["source_type"],
        "via": board["via"] if board["source_type"] == "vc_board" else "",
        "region": region,
        "description": (raw.description or "")[:MAX_DESCRIPTION],
    }


def _merge_location(existing: str, new: str) -> str:
    parts = [p for p in existing.split(" · ") if p] if existing else []
    for p in (x for x in new.split(" · ") if x) if new else ():
        if len(parts) >= MAX_LOCATIONS:
            break
        if p.lower() not in {x.lower() for x in parts}:
            parts.append(p)
    return " · ".join(parts)


def dedupe(jobs: List[Dict[str, Any]],
           groups: Optional[Dict[str, List[str]]] = None) -> Tuple[List[Dict[str, Any]], int]:
    """Collapse the same role at the same company (role key = company_key + normalised title) into one
    record: the member with the smallest id (deterministic, so "new today" does not flip between runs),
    with up to 3 locations merged as "A · B · C" (kept record's first), the remote flag OR-ed, and region
    "india" if any member is India, else "remote". Also drops exact repeat ids. The output keeps the
    position of each group's first member. When `groups` is given it is filled with kept id -> all member
    ids. Returns (jobs, merged)."""
    order: List[List[Dict[str, Any]]] = []
    by_key: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    ids = set()
    merged = 0
    for j in jobs:
        key = (registry_io.company_key(j["company"]), norm(j["title"]))
        group = by_key.get(key) if key[1] else None
        if group is not None:
            group.append(j)
            merged += 1
            continue
        if j["id"] in ids:
            merged += 1
            continue
        ids.add(j["id"])
        group = [j]
        if key[1]:
            by_key[key] = group
        order.append(group)
    out: List[Dict[str, Any]] = []
    for group in order:
        if len(group) == 1:
            out.append(group[0])
            if groups is not None:
                groups[group[0]["id"]] = [group[0]["id"]]
            continue
        keep = min(group, key=lambda m: m["id"])
        rec = dict(keep)
        for m in group:
            if m is not keep:
                rec["location"] = _merge_location(rec["location"], m["location"])
        rec["remote"] = any(bool(m["remote"]) for m in group)
        rec["region"] = INDIA if any(m.get("region") == INDIA for m in group) else REMOTE
        out.append(rec)
        if groups is not None:
            groups[rec["id"]] = list(dict.fromkeys(m["id"] for m in group))
    return out, merged


# ---- run ----

def _vc_caps(vc_boards: Sequence[Dict], getro_cap: Optional[int]) -> Dict[str, int]:
    caps: Dict[str, int] = {}
    for b in vc_boards:
        try:
            cap = int(str(b.get("cap") or "").strip() or 0)
        except ValueError:
            cap = 0
        if getro_cap:
            cap = min(cap, getro_cap) if cap > 0 else getro_cap
        if cap > 0 and b.get("url"):
            caps[b["url"]] = cap
    return caps


def run(boards: Sequence[Dict], vc_boards: Sequence[Dict], state_conn, budget_s: float = BUDGET_SECONDS,
        workers: int = MAX_WORKERS, limit: Optional[int] = None, ats: Optional[str] = None,
        getro_cap: Optional[int] = None, client: Any = None, today: Optional[str] = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Fetch every board concurrently; normalise, region-filter, de-duplicate and record health on this thread.

    Sources not started within budget_s are skipped. If more than OUTAGE_TRANSPORT_SHARE of the attempted
    boards (at least OUTAGE_MIN_ATTEMPTED) failed with a transport error, the run is an outage and those
    transport failures are not counted against board health.
    """
    today_s = today or date.today().isoformat()
    t0 = clock()
    ctx = state.load_context(state_conn)
    if getro_cap:
        ctx["getro_cap"] = int(getro_cap)
    ctx["getro_caps"] = _vc_caps(vc_boards, getro_cap)
    ctx["getro_live"] = {}
    ctx["getro_defer_seen"] = True  # parsed pages are marked seen below, once cached
    ctx["deadline"] = t0 + budget_s
    ctx["clock"] = clock
    own_client = client is None
    if own_client:
        client = httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    http = LimitedClient(client, HostLimiter(), context=ctx)
    sources, info = build_sources(boards, vc_boards, http, ats=ats, limit=limit,
                                  today=date.fromisoformat(today_s))

    summary: Dict[str, Any] = {"boards": len(sources), "ok": 0, "errors": 0, "skipped": 0, "zero_jobs": 0,
                               "fetched": 0, "dropped_region": 0, "by_ats": {}, "errored": {}}
    summary.update(info)
    collected: List[Tuple[int, int, Dict[str, Any]]] = []
    failures: List[Tuple[Dict[str, str], bool, str]] = []
    attempted = transport_failed = 0
    order = {name: i for i, (name, _, _) in enumerate(sources)}

    def work(fn):
        if clock() - t0 >= budget_s:
            return "skipped", None, 0
        jobs, err, attempts = _attempt(fn, sleep, RETRY_DELAYS)
        if err is not None:
            return "error", err, attempts
        return "ok", jobs, attempts

    pool = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="fetch")
    try:
        pending = {pool.submit(work, fn): (name, board) for name, fn, board in sources}
        while pending:
            done, _ = wait(list(pending), return_when=FIRST_COMPLETED)
            for fut in done:
                name, board = pending.pop(fut)
                kind, result, attempts = fut.result()
                agg = summary["by_ats"].setdefault(board["ats"], {"boards": 0, "ok": 0, "errors": 0, "jobs": 0})
                agg["boards"] += 1
                if kind == "skipped":
                    summary["skipped"] += 1
                    continue
                attempted += 1
                if kind == "error":
                    e = result
                    msg = f"{type(e).__name__}: {e}"[:300]
                    summary["errors"] += 1
                    agg["errors"] += 1
                    summary["errored"][name] = msg
                    is_transport = isinstance(e, httpx.TransportError)
                    transport_failed += is_transport
                    failures.append((board, is_transport, msg))
                    continue
                raw_jobs = list(result or [])
                summary["ok"] += 1
                agg["ok"] += 1
                summary["fetched"] += len(raw_jobs)
                if not raw_jobs:
                    summary["zero_jobs"] += 1
                built: List[Dict[str, Any]] = []
                for raw in raw_jobs:
                    try:
                        region = classify(raw, board["region"])
                        if board["ats"] == "getro":  # cache every parsed page, whatever its region
                            built.append(to_job(raw, board, region or ""))
                            continue
                        if region is None:
                            summary["dropped_region"] += 1
                            continue
                        built.append(to_job(raw, board, region))
                    except Exception:
                        summary.setdefault("job_errors", 0)
                        summary["job_errors"] += 1
                n_board_jobs = len(raw_jobs)
                if board["ats"] == "getro":
                    cached = state.sync_getro_jobs(state_conn, board["token"], built,
                                                   ctx["getro_live"].get(board["token"]), today_s)
                    for j in built:  # converted and now cached: only these pages count as seen relevant
                        ctx["seen_new"].put((j["url"], 1))
                    built += cached
                    n_board_jobs = len(built)  # emitted = new + cached, whatever the region
                    kept = [j for j in built if j["region"]]
                    summary["dropped_region"] += len(built) - len(kept)
                    built = kept
                agg["jobs"] += len(built)
                idx = order.get(name, 0)
                collected.extend((idx, pos, j) for pos, j in enumerate(built))
                state.record_board(state_conn, board["ats"], board["token"], True, n_board_jobs, None, today_s)
        outage = attempted >= OUTAGE_MIN_ATTEMPTED and transport_failed > OUTAGE_TRANSPORT_SHARE * attempted
        for board, is_transport, msg in failures:
            if is_transport and outage:
                continue
            state.record_board(state_conn, board["ats"], board["token"], False, 0, msg, today_s)
        if outage:
            summary["outage"] = True
        state.flush_context(state_conn, ctx, today_s)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        if own_client:
            client.close()

    collected.sort(key=lambda x: (x[0], x[1]))
    groups: Dict[str, List[str]] = {}
    jobs, merged = dedupe([j for _, _, j in collected], groups)
    first_seen = state.mark_seen(state_conn, [m for j in jobs for m in groups.get(j["id"], [j["id"]])], today_s)
    for j in jobs:  # earliest first_seen across the merged members
        j["first_seen"] = min((first_seen.get(m, today_s) for m in groups.get(j["id"], [j["id"]])),
                              default=today_s)
    by_region: Dict[str, int] = {}
    for j in jobs:
        by_region[j["region"]] = by_region.get(j["region"], 0) + 1
    summary.update({"jobs": len(jobs), "merged_duplicates": merged, "by_region": by_region,
                    "getro": ctx.get("getro_stats") or {}, "elapsed_s": round(clock() - t0, 1)})
    return jobs, summary


def write_jsonl(jobs: Sequence[Dict[str, Any]], path: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for j in jobs:
            f.write(json.dumps(j, ensure_ascii=False, separators=(",", ":")) + "\n")
    os.replace(tmp, p)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.fetch", description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=None, help="fetch a representative sample of N boards")
    ap.add_argument("--ats", default=None, help="only boards of this ATS / VC platform")
    ap.add_argument("--getro-cap", type=int, default=int(os.environ.get("ROLEFERRET_GETRO_CAP") or 0) or None,
                    help="max Getro job pages per board this run (env ROLEFERRET_GETRO_CAP)")
    ap.add_argument("--budget", type=float, default=BUDGET_SECONDS, help="seconds before unstarted boards are skipped")
    ap.add_argument("--workers", type=int, default=MAX_WORKERS)
    ap.add_argument("--state", default=state.DEFAULT_PATH)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    skip = registry_io.load_skip_boards()
    boards = [b for b in registry_io.load_boards()
              if ((b.get("ats") or "").strip(), (b.get("token") or "").strip().lower()) not in skip]
    conn = state.open_state(args.state)
    try:
        jobs, summary = run(boards, registry_io.load_vc_boards(), conn, budget_s=args.budget,
                            workers=args.workers, limit=args.limit, ats=args.ats, getro_cap=args.getro_cap)
    finally:
        conn.close()
    write_jsonl(jobs, args.out)
    errored = summary.pop("errored")
    getro = summary.pop("getro")
    print(json.dumps(summary, indent=2))
    if getro:
        print("getro:", json.dumps(getro))
    if errored:
        print(f"errored boards ({len(errored)}):")
        for name, msg in sorted(errored.items()):
            print(f"  {name}: {msg}")
    print(f"boards ok {summary['ok']}, errors {summary['errors']}, skipped {summary['skipped']}; "
          f"jobs {summary['jobs']} {summary['by_region']}; elapsed {summary['elapsed_s']}s -> {args.out}")
    if summary.get("outage"):
        print("outage: most boards failed with transport errors; partial output written", file=sys.stderr)
        return OUTAGE_EXIT
    return 0


if __name__ == "__main__":
    sys.exit(main())
