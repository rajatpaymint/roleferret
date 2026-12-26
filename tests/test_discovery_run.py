from __future__ import annotations

import json
import random
import threading
from datetime import datetime, timedelta

import pytest

from pipeline import state
from pipeline.discovery import run as drun
from pipeline.discovery import store as dstore
from pipeline.discovery.guess import GuessResult, GuessTransportError
from pipeline.discovery.sitescan import RobotsError, ScanResult
from pipeline.models import RawJob

NOW = "2026-12-24T10:00:00"
DCFG = {
    "india_tlds": [".in"],
    "india_investor_keywords": ["India", "Bharat"],
    "india_investors": ["Peak XV", "Surge", "IAN", "Indian Angel Network", "Prime Venture Partners", "Blume"],
    "india_source_prefixes": ["github_isjb_", "wikidata_", "yc_algolia"],
}


class Env:
    """The discovery inputs: state DB (discovery_state), companies.csv rows and boards.csv rows."""

    def __init__(self):
        self.db = dstore.init(state.open_state(":memory:"))
        self.companies = []
        self.boards = []

    def execute(self, *a):
        return self.db.execute(*a)


@pytest.fixture
def conn():
    return Env()


def _add(conn, domain, priority=1, status="pending", name=None, sources=(), checked_at=None, attempts=0):
    conn.companies.append({"name": name or domain.split(".")[0].title(), "domain": domain, "sector": "",
                           "sources": ";".join(sources), "priority": str(priority)})
    if status != "pending":
        dstore.save(conn.db, domain, {"status": status, "checked_at": checked_at, "attempts": attempts})


def _row(conn, domain):
    return dstore.get(conn.db, domain) or {"status": "pending"}


def _boards(conn, token=None):
    return [b for b in conn.boards if token is None or b["token"] == token]


def _select(conn, **kw):
    kw.setdefault("discovery_cfg", DCFG)
    return drun.select_candidates(conn.companies, dstore.load(conn.db), NOW, **kw)


def _ago(days):
    return (datetime.fromisoformat(NOW) - timedelta(days=days)).isoformat(timespec="seconds")


class FakeScan:
    def __init__(self, results=None, default=None, on_call=None):
        self.results = results or {}
        self.default = default or ScanResult(None, None, None, note="none")
        self.calls = []
        self.names = []
        self.on_call = on_call
        self._lock = threading.Lock()

    def __call__(self, domain, client, robots, name=""):
        with self._lock:
            self.calls.append(domain)
            self.names.append(name)
        if self.on_call:
            self.on_call(domain)
        r = self.results.get(domain, self.default)
        if isinstance(r, Exception):
            raise r
        return r


class FakeGuess:
    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []
        self.robots = []

    def __call__(self, name, domain, client, india_terms, robots=None):
        self.calls.append(domain)
        self.robots.append(robots)
        r = self.results.get(domain)
        if isinstance(r, Exception):
            raise r
        return r


def _jobs(n, domain="", location="Remote", title="Engineer"):
    url = "https://%s/apply" % domain if domain else "https://ats.example/job"
    return [RawJob(company="", title="%s %d" % (title, i), location=location, url=url, source="x")
            for i in range(n)]


def _discover(conn, scan, guess=None, client=None, **kw):
    kw.setdefault("workers", 2)
    kw.setdefault("discovery_cfg", DCFG)
    kw.setdefault("india_terms", ["india"])
    kw.setdefault("jobs_fn", lambda ats, slug, name, client: _jobs(3))
    kw.setdefault("echo", lambda *a: None)
    kw.setdefault("rng", random.Random(0))
    return drun.discover(conn.db, client if client is not None else object(), None, NOW,
                         companies=conn.companies, boards=conn.boards, scan_fn=scan,
                         guess_fn=guess or FakeGuess(), **kw)


# ---------- india rank + selection ----------

@pytest.mark.parametrize("domain,investors,sources,rank", [
    ("acme.co.in", [], [], 0),
    ("acme.in", [], [], 0),
    ("acme.com", ["Surge (Peak XV)"], [], 0),
    ("acme.com", ["Indian Angel Network"], [], 0),
    ("acme.com", ["Norwest Venture Partners India"], [], 0),
    ("acme.com", ["IAN"], [], 0),
    ("acme.com", [], ["github_isjb_accel"], 0),
    ("acme.com", [], ["consider-api:jobs.bvp.com"], 1),
    ("acme.com", ["F-Prime Capital Partners"], [], 1),
    ("acme.com", ["Brian Capital"], [], 1),
    ("acme.com", ["Bessemer Venture Partners"], ["consider-api:jobs.bvp.com"], 1),
    ("acme.com", [], [], 1),
    ("india.com", [], [], 1),
])
def test_india_rank(domain, investors, sources, rank):
    assert drun.india_rank(domain, investors, sources, drun.IndiaRules(DCFG)) == rank


def test_selection_order_priority_then_india(conn):
    _add(conn, "global1.com", 1, sources=["consider-api:jobs.bvp.com"])
    _add(conn, "india1.com", 1, sources=["github_isjb_blume"])
    _add(conn, "india2.in", 2)
    _add(conn, "global2.com", 2)
    _add(conn, "done.com", 1, status="found")
    _add(conn, "skip.com", 1, status="skipped")
    rows = _select(conn, rng=random.Random(1))
    assert [r["domain"] for r in rows] == ["india1.com", "global1.com", "india2.in", "global2.com"]
    rows = _select(conn, priorities=[2], rng=random.Random(1))
    assert [r["domain"] for r in rows] == ["india2.in", "global2.com"]


def test_selection_shuffles_within_band(conn):
    for i in range(30):
        _add(conn, "c%02d.com" % i, 1)
    a = [r["domain"] for r in _select(conn, rng=random.Random(1))]
    assert a != sorted(a) and sorted(a) == sorted("c%02d.com" % i for i in range(30))


def test_recheck_after_30_days(conn):
    _add(conn, "oldnone.com", status="none", checked_at=_ago(31))
    _add(conn, "newnone.com", status="none", checked_at=_ago(5))
    _add(conn, "olderr.com", status="error", checked_at=_ago(2))
    _add(conn, "newerr.com", status="error", checked_at=NOW)
    _add(conn, "found.com", status="found", checked_at=_ago(60))
    _add(conn, "skipped.com", status="skipped", checked_at=_ago(60))
    got = {r["domain"] for r in _select(conn)}
    assert got == {"oldnone.com", "olderr.com"}
    got = {r["domain"] for r in _select(conn, recheck_days=3)}
    assert got == {"oldnone.com", "newnone.com", "olderr.com"}


# ---------- outcomes ----------

def test_found_by_site_scan_upserts_board(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult("lever", "acme", "https://acme.com/careers", note="found")})
    guess = FakeGuess()
    s = _discover(conn, scan, guess)
    r = _row(conn, "acme.com")
    assert (r["status"], r["ats"], r["slug"], r["method"], r["careers_url"], r["jobs_seen"]) == \
        ("found", "lever", "acme", "site_scan", "https://acme.com/careers", 3)
    assert r["checked_at"] == NOW and r["error"] is None
    [b] = _boards(conn, "acme")
    assert (b["ats"], b["company"], b["domain"], b["region"], b["method"], b["status"], b["last_checked"]) == \
        ("lever", "Acme", "acme.com", "global", "site_scan", "active", NOW[:10])
    assert guess.calls == []
    assert s["found"] == 1 and s["boards_added"] == 1 and s["notes"]["found"] == 1
    assert s["methods"] == {"site_scan": 1} and s["ats"] == {"lever": 1}


def test_scan_found_but_board_missing_falls_back_to_guess(conn):
    _add(conn, "acme.com")
    scan = FakeScan({"acme.com": ScanResult("greenhouse", "old", "https://acme.com/jobs", note="found")})

    def jobs(ats, slug, name, client):
        raise ValueError("board not found")

    guess = FakeGuess({"acme.com": GuessResult("ashby", "acme", 7)})
    _discover(conn, scan, guess, jobs_fn=jobs)
    r = _row(conn, "acme.com")
    assert (r["status"], r["ats"], r["slug"], r["method"]) == ("found", "ashby", "acme", "slug_guess")
    assert r["careers_url"] == "https://acme.com/jobs"


def test_smartrecruiters_needs_jobs(conn):
    _add(conn, "acme.com")
    scan = FakeScan({"acme.com": ScanResult("smartrecruiters", "Acme", "https://acme.com/c", note="found")})
    _discover(conn, scan, jobs_fn=lambda *a: [])
    assert _row(conn, "acme.com")["status"] == "none"


def test_guess_after_custom(conn):
    _add(conn, "acme.com")
    scan = FakeScan({"acme.com": ScanResult(None, None, "https://acme.com/careers", note="custom")})
    guess = FakeGuess({"acme.com": GuessResult("greenhouse", "acme", 12)})
    s = _discover(conn, scan, guess)
    r = _row(conn, "acme.com")
    assert (r["status"], r["ats"], r["slug"], r["method"], r["jobs_seen"], r["careers_url"]) == \
        ("found", "greenhouse", "acme", "slug_guess", 12, "https://acme.com/careers")
    assert s["methods"] == {"slug_guess": 1}


def test_scan_found_with_zero_jobs_falls_back_to_guess(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult("lever", "acme", "https://acme.com/careers", note="found")})
    guess = FakeGuess({"acme.com": GuessResult("greenhouse", "acme", 4)})
    _discover(conn, scan, guess, jobs_fn=lambda *a: [])
    r = _row(conn, "acme.com")
    assert (r["status"], r["ats"], r["slug"], r["method"]) == ("found", "greenhouse", "acme", "slug_guess")
    assert guess.calls == ["acme.com"]


def test_scan_gets_company_name_and_guess_gets_shared_robots(conn):
    _add(conn, "acme.com", name="Acme Corp")
    _add(conn, "beta.com", name="Beta")
    scan = FakeScan(default=ScanResult(None, None, "https://x/careers", note="custom"))
    guess = FakeGuess()
    _discover(conn, scan, guess)
    assert sorted(scan.names) == ["Acme Corp", "Beta"]
    assert len(guess.robots) == 2 and guess.robots[0] is not None and guess.robots[0] is guess.robots[1]


def test_needs_validation_accepted_when_jobs_validate(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult("greenhouse", "xyzco", "https://acme.com/careers", note="found",
                                            needs_validation=True, candidates=[("greenhouse", "xyzco")])})
    guess = FakeGuess()
    seen = []

    def jobs(ats, slug, name, client):
        seen.append((ats, slug))
        return _jobs(5, domain="careers.acme.com")

    s = _discover(conn, scan, guess, jobs_fn=jobs)
    r = _row(conn, "acme.com")
    assert (r["status"], r["ats"], r["slug"], r["method"], r["jobs_seen"]) == \
        ("found", "greenhouse", "xyzco", "site_scan_validated", 5)
    assert seen == [("greenhouse", "xyzco")] and guess.calls == []
    assert s["methods"] == {"site_scan_validated": 1}
    assert len(_boards(conn, "xyzco")) == 1


def test_needs_validation_rejected_falls_back_to_guess(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult("greenhouse", "otherco", "https://acme.com/careers", note="found",
                                            needs_validation=True, candidates=[("greenhouse", "otherco")])})
    guess = FakeGuess({"acme.com": GuessResult("lever", "acme", 2)})
    _discover(conn, scan, guess, jobs_fn=lambda *a: _jobs(5, location="Berlin"))
    r = _row(conn, "acme.com")
    assert (r["status"], r["ats"], r["slug"], r["method"]) == ("found", "lever", "acme", "slug_guess")
    assert r["careers_url"] == "https://acme.com/careers"
    assert _boards(conn, "otherco") == []


def test_needs_validation_rejected_and_no_guess_is_none(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult("greenhouse", "otherco", "https://acme.com/careers", note="found",
                                            needs_validation=True)})
    _discover(conn, scan, jobs_fn=lambda *a: _jobs(5))
    r = _row(conn, "acme.com")
    assert (r["status"], r["ats"], r["error"]) == ("none", None, None)
    assert _boards(conn) == []


def test_needs_validation_board_missing_falls_back_to_guess(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult("lever", "otherco", "https://acme.com/c", note="found",
                                            needs_validation=True)})

    def jobs(*a):
        raise ValueError("no board")

    guess = FakeGuess({"acme.com": GuessResult("ashby", "acme", 1)})
    _discover(conn, scan, guess, jobs_fn=jobs)
    assert _row(conn, "acme.com")["method"] == "slug_guess"


def test_needs_validation_board_name_stored(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult("greenhouse", "acmeworks", "https://acme.com/c", note="found",
                                            needs_validation=True)})

    class Resp:
        status_code = 200

        def json(self):
            return {"name": "Acme"}

    class Client:
        def get(self, url, **kw):
            assert "boards-api.greenhouse.io/v1/boards/acmeworks" in url
            return Resp()

    # board name matches; corroborated by the full name in a description
    jobs = _jobs(2, location="Berlin")
    jobs[0].description = "Acme is hiring. Acme ships things."
    _add(conn, "acme2.com", name="Acme Rockets")
    scan.results["acme2.com"] = ScanResult("greenhouse", "acmeworks", "https://acme2.com/c", note="found",
                                           needs_validation=True)
    jobs2 = _jobs(2, location="Berlin")
    jobs2[0].description = "Join Acme Rockets in building rockets."

    def jobs_fn(ats, slug, name, client):
        return jobs2 if name == "Acme Rockets" else jobs

    _discover(conn, scan, FakeGuess(), client=Client(), jobs_fn=jobs_fn, workers=1)
    r2 = _row(conn, "acme2.com")
    assert (r2["status"], r2["method"], r2["board_name"]) == ("found", "site_scan_validated", "Acme")
    r1 = _row(conn, "acme.com")  # single-word name: no description corroboration, slug != label -> rejected
    assert (r1["status"], r1["board_name"]) == ("none", None)


def test_needs_validation_transport_error_is_retryable(conn):
    import httpx
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult("lever", "otherco", "https://acme.com/c", note="found",
                                            needs_validation=True)})

    def jobs(*a):
        raise httpx.ConnectTimeout("slow")

    guess = FakeGuess()
    _discover(conn, scan, guess, jobs_fn=jobs)
    r = _row(conn, "acme.com")
    assert (r["status"], r["attempts"]) == ("error", 1) and "ConnectTimeout" in r["error"]
    assert guess.calls == []


def test_ambiguous_first_validating_candidate_wins(conn):
    _add(conn, "acme.com", name="Acme")
    cands = [("greenhouse", "foo"), ("lever", "bar"), ("ashby", "baz"), ("greenhouse", "qux")]
    scan = FakeScan({"acme.com": ScanResult(None, None, "https://acme.com/careers", note="ambiguous",
                                            candidates=cands)})
    tried = []

    def jobs(ats, slug, name, client):
        tried.append(slug)
        if slug == "foo":
            raise ValueError("gone")
        return _jobs(4, domain="acme.com") if slug == "baz" else _jobs(4)

    guess = FakeGuess()
    s = _discover(conn, scan, guess, jobs_fn=jobs)
    r = _row(conn, "acme.com")
    assert (r["status"], r["ats"], r["slug"], r["method"], r["jobs_seen"]) == \
        ("found", "ashby", "baz", "site_scan_candidate", 4)
    assert tried == ["foo", "bar", "baz"] and guess.calls == []
    assert s["notes"] == {"ambiguous": 1}


def test_ambiguous_tries_at_most_three_then_guesses(conn):
    _add(conn, "acme.com", name="Acme")
    cands = [("greenhouse", "a1"), ("lever", "a2"), ("ashby", "a3"), ("greenhouse", "a4")]
    scan = FakeScan({"acme.com": ScanResult(None, None, "https://acme.com/careers", note="ambiguous",
                                            candidates=cands)})
    tried = []

    def jobs(ats, slug, name, client):
        tried.append(slug)
        return _jobs(2, domain="acme.com") if slug == "a4" else _jobs(2)

    guess = FakeGuess({"acme.com": GuessResult("lever", "acme", 9)})
    _discover(conn, scan, guess, jobs_fn=jobs)
    r = _row(conn, "acme.com")
    assert tried == ["a1", "a2", "a3"]
    assert (r["status"], r["slug"], r["method"], r["careers_url"]) == \
        ("found", "acme", "slug_guess", "https://acme.com/careers")


def test_ambiguous_nothing_validates_is_none(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult(None, None, "https://acme.com/c", note="ambiguous",
                                            candidates=[("lever", "x"), ("lever", "y")])})
    s = _discover(conn, scan, jobs_fn=lambda *a: _jobs(1))
    assert _row(conn, "acme.com")["status"] == "none"
    assert s["notes"] == {"ambiguous": 1}


def test_robots_error_note_is_retryable_error(conn):
    _add(conn, "a.com")
    _add(conn, "b.com", status="error", attempts=1, checked_at=_ago(3))
    guess = FakeGuess()
    s = _discover(conn, FakeScan(default=ScanResult(None, None, None, note="robots_error")), guess)
    a, b = _row(conn, "a.com"), _row(conn, "b.com")
    assert (a["status"], a["attempts"], a["error"]) == ("error", 1, "robots_error")
    assert (b["status"], b["attempts"]) == ("error", 2)
    assert guess.calls == [] and s["notes"] == {"robots_error": 2}


def test_guess_board_name_stored(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult(None, None, None, note="none")})
    guess = FakeGuess({"acme.com": GuessResult("greenhouse", "acme", 3, board_name="Acme Inc")})
    _discover(conn, scan, guess)
    assert _row(conn, "acme.com")["board_name"] == "Acme Inc"


def test_none_and_custom_without_guess(conn):
    _add(conn, "a.com")
    _add(conn, "b.com")
    scan = FakeScan({"a.com": ScanResult(None, None, None, note="none"),
                     "b.com": ScanResult(None, None, "https://b.com/careers", note="custom")})
    _discover(conn, scan)
    assert _row(conn, "a.com")["status"] == "none"
    r = _row(conn, "b.com")
    assert (r["status"], r["careers_url"]) == ("none", "https://b.com/careers")
    assert _boards(conn) == []


@pytest.mark.parametrize("note", ["robots", "challenge"])
def test_robots_and_challenge_skipped_without_guess(conn, note):
    _add(conn, "a.com")
    guess = FakeGuess()
    _discover(conn, FakeScan({"a.com": ScanResult(None, None, None, note=note)}), guess)
    r = _row(conn, "a.com")
    assert (r["status"], r["error"]) == ("skipped", note)
    assert guess.calls == []


def test_unreachable_errors_then_none_after_three(conn):
    _add(conn, "a.com")
    _add(conn, "b.com", status="error", attempts=2, checked_at=_ago(3))
    guess = FakeGuess()
    _discover(conn, FakeScan(default=ScanResult(None, None, None, note="unreachable")), guess)
    a, b = _row(conn, "a.com"), _row(conn, "b.com")
    assert (a["status"], a["attempts"], a["error"]) == ("error", 1, "unreachable")
    assert (b["status"], b["attempts"]) == ("none", 3)
    assert guess.calls == []


def test_errors_reset_attempts_on_definitive_result(conn):
    _add(conn, "a.com", status="error", attempts=2, checked_at=_ago(3))
    _discover(conn, FakeScan())
    r = _row(conn, "a.com")
    assert (r["status"], r["attempts"]) == ("none", 0)


def test_guess_transport_error_and_robots_error_are_errors(conn):
    _add(conn, "a.com")
    _add(conn, "b.com")
    _add(conn, "c.com")
    scan = FakeScan({"b.com": RobotsError("robots.txt 503"), "c.com": RuntimeError("boom")})
    guess = FakeGuess({"a.com": GuessTransportError("lever/a: HTTP 429")})
    s = _discover(conn, scan, guess)
    for d in ("a.com", "b.com", "c.com"):
        r = _row(conn, d)
        assert r["status"] == "error" and r["attempts"] == 1 and r["error"]
    assert "429" in _row(conn, "a.com")["error"]
    assert s["statuses"]["error"] == 3


def test_existing_board_linked_not_duplicated(conn):
    conn.boards.append({"ats": "lever", "token": "Acme", "company": "Acme Holdings", "domain": "", "status": "active"})
    _add(conn, "acme.com")
    scan = FakeScan({"acme.com": ScanResult("lever", "acme", "https://acme.com/c", note="found")})
    s = _discover(conn, scan)
    assert len(_boards(conn)) == 1
    assert s["boards_added"] == 0 and s["boards_linked"] == 1
    assert _row(conn, "acme.com")["status"] == "found"


def test_limit(conn):
    for i in range(5):
        _add(conn, "c%d.com" % i)
    s = _discover(conn, FakeScan(), limit=2)
    assert s["processed"] == 2 and s["total"] == 2
    assert sum(_row(conn, "c%d.com" % i)["status"] == "pending" for i in range(5)) == 3


def test_deadline_stops_submitting(conn):
    for i in range(10):
        _add(conn, "c%d.com" % i)
    t = [0.0]

    def tick(domain):
        t[0] += 100.0

    s = _discover(conn, FakeScan(on_call=tick), workers=1, hours=250 / 3600.0, clock=lambda: t[0])
    assert 1 <= s["processed"] < 10 and s["stopped"] == "deadline"
    pend = sum(_row(conn, "c%d.com" % i)["status"] == "pending" for i in range(10))
    assert pend == 10 - s["processed"]


def test_run_recorded(conn):
    _add(conn, "a.com")
    _discover(conn, FakeScan(), mode="nightly")
    mode, finished, summary = conn.execute("SELECT mode, finished_at, summary FROM discovery_runs").fetchone()
    assert mode == "nightly" and finished
    assert json.loads(summary)["processed"] == 1


def test_empty_selection(conn):
    s = _discover(conn, FakeScan())
    assert s["processed"] == 0 and s["total"] == 0 and s["stopped"] == "done"


# ---------- status + CLI ----------

class _NamedClient:
    """Greenhouse board-name lookup returning a fixed name."""

    def __init__(self, name):
        self.name = name

    def get(self, url, **kw):
        name = self.name

        class Resp:
            status_code = 200

            def json(self):
                return {"name": name}

        return Resp()


def _run_with_client(conn, scan, client, jobs_fn):
    _discover(conn, scan, FakeGuess(), client=client, jobs_fn=jobs_fn, workers=1)


def test_needs_validation_board_name_alone_is_rejected(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult("greenhouse", "acme", "https://acme.com/c", note="found",
                                            needs_validation=True)})
    _run_with_client(conn, scan, _NamedClient("Acme"), lambda *a: _jobs(3, location="Berlin"))
    assert _row(conn, "acme.com")["status"] == "none"


def test_ambiguous_candidate_board_name_alone_is_rejected(conn):
    _add(conn, "acme.com", name="Acme")
    scan = FakeScan({"acme.com": ScanResult(None, None, "https://acme.com/c", note="ambiguous",
                                            candidates=[("greenhouse", "acme"), ("greenhouse", "acmeco")])})
    _run_with_client(conn, scan, _NamedClient("Acme"), lambda *a: _jobs(3, location="Berlin"))
    assert _row(conn, "acme.com")["status"] == "none"


def test_ambiguous_candidate_unrelated_slug_needs_strong_corroboration(conn):
    _add(conn, "cclgroup.com", name="CCL Group")
    scan = FakeScan({"cclgroup.com": ScanResult(None, None, "https://cclgroup.com/c", note="ambiguous",
                                                candidates=[("greenhouse", "cclim")])})
    s = _discover(conn, scan, jobs_fn=lambda *a: _jobs(3, location="Vancouver, Canada"), india_terms=["canada"])
    assert _row(conn, "cclgroup.com")["status"] == "none"
    assert s["methods"] == {}


# ---------- registry-specific ----------

def test_known_board_domain_not_selected(conn):
    conn.boards.append({"ats": "lever", "token": "x", "company": "Beta Pvt Ltd", "domain": "www.alpha.com"})
    _add(conn, "alpha.com", name="Alpha")
    _add(conn, "beta.io", name="Beta")  # same company name, different domain: still checked
    _add(conn, "gamma.com", name="Gamma")
    _add(conn, "beta-old.com", name="Beta", status="none", checked_at=_ago(40))  # rechecks still run
    got = sorted(r["domain"] for r in _select(conn, known=drun.known_boards(conn.boards)))
    assert got == ["beta-old.com", "beta.io", "gamma.com"]


def test_found_row_whose_board_was_lost_self_heals(conn):
    # discovery_state says found, but the registry commit never landed: rediscover and re-add the board
    _add(conn, "acme.com", name="Acme")
    _add(conn, "kept.com", name="Kept")
    dstore.save(conn.db, "acme.com", {"status": "found", "ats": "lever", "slug": "Acme", "checked_at": NOW})
    dstore.save(conn.db, "kept.com", {"status": "found", "ats": "lever", "slug": "kept", "checked_at": NOW})
    conn.boards.append({"ats": "lever", "token": "KEPT", "company": "Kept", "domain": ""})
    assert [r["domain"] for r in _select(conn, known=drun.known_boards(conn.boards))] == ["acme.com"]
    scan = FakeScan({"acme.com": ScanResult("lever", "acme", "https://acme.com/c", note="found")})
    s = _discover(conn, scan)
    assert scan.calls == ["acme.com"] and s["boards_added"] == 1
    assert [b["token"] for b in _boards(conn, "acme")] == ["acme"]
    assert _select(conn, known=drun.known_boards(conn.boards)) == []


def test_india_company_gets_india_board_region(conn):
    _add(conn, "acme.in", name="Acme")
    _add(conn, "zeta.com", name="Zeta", sources=["github_isjb_accel"])
    scan = FakeScan({"acme.in": ScanResult("lever", "acme", "https://acme.in/c", note="found"),
                     "zeta.com": ScanResult("ashby", "zeta", "https://zeta.com/c", note="found")})
    s = _discover(conn, scan)
    assert {b["token"]: b["region"] for b in conn.boards} == {"acme": "india", "zeta": "india"}
    assert len(s["new_boards"]) == 2


def test_two_companies_same_board_added_once(conn):
    _add(conn, "acme.com", name="Acme")
    _add(conn, "acme.io", name="Acme")
    scan = FakeScan(default=ScanResult("lever", "acme", "https://acme.com/c", note="found"))
    s = _discover(conn, scan, workers=1)
    assert len(conn.boards) == 1 and s["boards_added"] == 1 and s["boards_linked"] == 1
