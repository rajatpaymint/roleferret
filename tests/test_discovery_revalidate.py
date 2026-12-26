from __future__ import annotations

import pytest

from pipeline import state
from pipeline.discovery import revalidate as rv
from pipeline.discovery import store as dstore
from pipeline.models import RawJob


class Env:
    def __init__(self):
        self.db = dstore.init(state.open_state(":memory:"))
        self.boards = []
        self.names = {}


@pytest.fixture
def env():
    return Env()


def _found(env, domain, name, ats, slug, method, board_method=None, add_board=True):
    dstore.save(env.db, domain, {"status": "found", "ats": ats, "slug": slug, "method": method, "jobs_seen": 3})
    env.names[domain] = name
    if add_board and not any(b["ats"] == ats and b["token"] == slug for b in env.boards):
        env.boards.append({"ats": ats, "token": slug, "company": name, "method": board_method or method})


class NoHttp:
    def get(self, *a, **kw):
        raise RuntimeError("no network")


def _jobs_fn(table):
    def fn(ats, slug, name, client):
        v = table[(ats, slug)]
        if isinstance(v, Exception):
            raise v
        return v
    return fn


def J(loc, desc=""):
    return [RawJob(company="", title="Eng", location=loc, url="https://x.example/1", source="t", description=desc)]


TABLE = {
    ("zoho", "fold"): J("Pune, India", "Fold Health clinical AI"),
    ("keka", "convin"): J("Pune", "About Convin"),
    ("freshteam", "zetwerk"): J("Bengaluru"),
}
TERMS = ["india", "pune", "bengaluru"]


def _setup(env):
    _found(env, "fold.money", "Fold", "zoho", "fold", "slug_guess")
    _found(env, "convin.ai", "Convin", "keka", "convin", "slug_guess")
    _found(env, "zetwerk.com", "Zetwerk", "freshteam", "zetwerk", "site_scan_validated")
    _found(env, "other.com", "Other", "lever", "other", "site_scan")  # not a revalidated method


def _run(env, table=TABLE, **kw):
    return rv.revalidate_found(env.db, NoHttp(), kw.pop("terms", TERMS), env.boards, env.names,
                               jobs_fn=_jobs_fn(table), **kw)


def test_dry_run_reports_without_changes(env):
    _setup(env)
    assert [r["domain"] for r in _run(env)] == ["fold.money"]
    assert dstore.get(env.db, "fold.money")["status"] == "found"
    assert len(env.boards) == 4


def test_apply_resets_row_and_removes_discovery_board(env):
    _setup(env)
    _run(env, dry_run=False)
    r = dstore.get(env.db, "fold.money")
    assert (r["status"], r["ats"], r["slug"], r["method"], r["error"]) == ("none", None, None, None, "revalidate:failed")
    assert [b for b in env.boards if b["token"] == "fold"] == []
    assert dstore.get(env.db, "convin.ai")["status"] == "found"
    assert len([b for b in env.boards if b["token"] == "convin"]) == 1


def test_apply_keeps_non_discovery_board(env):
    _found(env, "fold.money", "Fold", "zoho", "fold", "slug_guess", board_method="research")
    _run(env, dry_run=False, terms=["india"])
    assert dstore.get(env.db, "fold.money")["status"] == "none"
    assert len(env.boards) == 1


def test_apply_keeps_board_used_by_another_found_row(env):
    _found(env, "fold.money", "Fold", "zoho", "fold", "slug_guess")
    _found(env, "fold.com", "Fold Inc", "zoho", "fold", "site_scan")
    _run(env, dry_run=False, terms=["india"])
    assert len(env.boards) == 1


def test_unfetchable_boards_are_skipped(env):
    _setup(env)
    t = dict(TABLE)
    t[("zoho", "fold")] = ValueError("gone")
    assert _run(env, t) == []


def test_candidate_method_is_strict(env):
    _found(env, "acmesys.com", "Acme Systems", "lever", "acmesystems", "site_scan_candidate")
    out = _run(env, {("lever", "acmesystems"): J("Pune")}, terms=["pune"], robots=_NoRobots())
    assert [r["domain"] for r in out] == ["acmesys.com"]


class _NoRobots:
    def allowed(self, client, url):
        return False
