from __future__ import annotations

from pipeline.discovery import health


def _b(token, status="active"):
    return {"ats": "lever", "token": token, "status": status, "last_checked": "2026-01-01"}


def test_health_marks_dead_and_reactivates():
    boards = [_b("failing"), _b("flaky"), _b("back", "dead"), _b("still", "dead"), _b("unknown")]
    h = {("lever", "failing"): {"fail_count": 35, "last_ok": "2026-10-01"},
         ("lever", "flaky"): {"fail_count": 34, "last_ok": None},
         ("lever", "back"): {"fail_count": 0, "last_ok": "2026-12-20"},
         ("lever", "still"): {"fail_count": 60, "last_ok": None}}
    out = health.check(boards, h, "2026-12-26")
    assert out == {"dead": ["lever/failing"], "reactivated": ["lever/back"]}
    assert [b["status"] for b in boards] == ["dead", "active", "active", "dead", "active"]
    assert boards[0]["last_checked"] == "2026-12-26" and boards[1]["last_checked"] == "2026-01-01"


def test_health_dead_board_with_no_success_stays_dead():
    boards = [_b("x", "dead")]
    assert health.check(boards, {("lever", "x"): {"fail_count": 0, "last_ok": None}}, "2026-12-26") == \
        {"dead": [], "reactivated": []}
