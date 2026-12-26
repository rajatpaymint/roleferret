from __future__ import annotations

from pipeline.discovery import suggest as sg
from pipeline.discovery.guess import GuessResult
from pipeline.discovery.sitescan import ScanResult
from pipeline.models import RawJob

BODY = """### Company name

Acme Labs

### Website

https://www.acme.in/about

### Careers page URL (optional)

_No response_
"""


def _jobs(domain=""):
    url = "https://%s/apply" % domain if domain else "https://ats.example/job"
    return [RawJob(company="", title="Engineer", location="Remote", url=url, source="x")]


def test_parse_issue():
    assert sg.parse_issue(BODY) == {"name": "Acme Labs", "website": "https://www.acme.in/about", "careers_url": ""}


def test_found_by_scan_adds_india_board():
    boards = []
    res = sg.suggest(sg.parse_issue(BODY), object(), boards, "2026-12-26",
                     scan_fn=lambda d, c, r, name="": ScanResult("lever", "acme", "https://acme.in/c", note="found"),
                     guess_fn=lambda *a, **k: None, jobs_fn=lambda *a: _jobs())
    assert res["status"] == "found" and boards == [res["board"]]
    assert (res["board"]["ats"], res["board"]["token"], res["board"]["region"]) == ("lever", "acme", "india")
    assert "Site scan of acme.in: found (lever/acme)" in res["tried"]
    assert "Found a board" in sg.comment(res)


def test_careers_url_board_must_validate():
    fields = {"name": "Acme", "website": "acme.com", "careers_url": "https://jobs.lever.co/acmeco"}
    none = lambda d, c, r, name="": ScanResult(None, None, None, note="none")  # noqa: E731
    res = sg.suggest(fields, object(), [], "2026-12-26", scan_fn=none, guess_fn=lambda *a, **k: None,
                     jobs_fn=lambda *a: _jobs())
    assert res["status"] == "none" and any("did not validate" in t for t in res["tried"])
    res = sg.suggest(fields, object(), [], "2026-12-26", scan_fn=none, guess_fn=lambda *a, **k: None,
                     jobs_fn=lambda *a: _jobs("acme.com"))
    assert res["status"] == "found" and res["board"]["token"] == "acmeco"
    assert res["method"] == "site_scan_validated"


def test_existing_and_invalid():
    boards = [{"ats": "lever", "token": "acme", "company": "Acme", "domain": "acme.in"}]
    assert sg.suggest(sg.parse_issue(BODY), object(), boards, "2026-12-26")["status"] == "exists"
    assert sg.suggest({"website": "linkedin.com/company/x"}, object(), [], "2026-12-26")["status"] == "invalid"
    res = sg.suggest({"name": "Beta", "website": "beta.com"}, object(), boards, "2026-12-26",
                     scan_fn=lambda d, c, r, name="": ScanResult(None, None, None, note="none"),
                     guess_fn=lambda *a, **k: GuessResult("lever", "acme", 3))
    assert res["status"] == "exists" and len(boards) == 1
