from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from pipeline.sources import freshteam, keka, recruitee, smartrecruiters, workable, zoho

FX = Path(__file__).parent / "fixtures"


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _json(path):
    return json.loads((FX / path).read_text())


# keka
def test_keka_parse():
    jobs = keka.parse(_json("keka/active.json"), "Jupiter", "jupiter")
    assert len(jobs) == 3
    assert jobs[0].title == "Director - Legal & Compliance"  # unescaped from "&amp;"
    assert jobs[0].location == ""
    assert jobs[1].url == "https://jupiter.keka.com/careers/jobdetails/148284"
    assert jobs[1].location == "Bengaluru, India"
    assert jobs[0].description.startswith("About the Company")


def test_keka_tolerates_none_items():
    data = [None, {"id": 1, "title": "T", "jobLocations": [None, {"city": "Pune", "countryName": "India"}]}]
    jobs = keka.parse(data, "C", "c")
    assert len(jobs) == 1 and jobs[0].location == "Pune, India"


def test_keka_fetch_ok():
    c = _client(lambda r: httpx.Response(200, json=_json("keka/active.json")))
    assert len(keka.fetch("jup", "Jup", c)) == 3


def test_keka_no_tenant_redirect():
    seen = {}

    def h(r):
        seen["u"] = str(r.url)
        return httpx.Response(302, headers={"location": "https://keka.com/"})
    with pytest.raises(ValueError, match="no tenant"):
        keka.fetch("nope", "X", _client(h))


@pytest.mark.parametrize("code", [500, 403])
def test_keka_portal_disabled(code):
    with pytest.raises(ValueError, match="disabled"):
        keka.fetch("jup", "X", _client(lambda r: httpx.Response(code, json={"message": "An error occurred"})))


def test_keka_embed_fallback():
    uid = "123e4567-e89b-12d3-a456-426614174000"

    def h(r):
        p = r.url.path
        if p.endswith("/jobs/default/active"):
            return httpx.Response(200, text="<html>not json</html>")
        if p == "/careers/":
            return httpx.Response(200, text='<script src="/ats/documents/%s/x.js"></script>' % uid)
        if uid in p:
            return httpx.Response(200, json=_json("keka/active.json"))
        return httpx.Response(404)
    assert len(keka.fetch("jup", "Jup", _client(h))) == 3


def test_keka_fallback_page_follows_redirects():
    uid = "123e4567-e89b-12d3-a456-426614174000"

    def h(r):
        p = r.url.path
        if p.endswith("/jobs/default/active"):
            return httpx.Response(200, text="<html>not json</html>")
        if p == "/careers":
            return httpx.Response(200, text='<script src="/ats/documents/%s/x.js"></script>' % uid)
        if p == "/careers/":
            return httpx.Response(301, headers={"location": "/careers"})
        if uid in p:
            return httpx.Response(200, json=_json("keka/active.json"))
        return httpx.Response(404)
    assert len(keka.fetch("jup", "Jup", _client(h))) == 3


# zoho
def test_zoho_parse_real_shape():
    page = (FX / "zoho/careers.html").read_text()
    jobs = zoho.parse(zoho._extract(page), "Leegality", "leegality.zohorecruit.in")
    assert [j.title for j in jobs] == ["Enterprise Partnerships Lead - BFSI (Leegality)", "Senior Copywriting Specialist"]
    assert jobs[0].url == "https://leegality.zohorecruit.in/jobs/Careers/10926000065174099"
    assert jobs[0].location == "Gurugram, Mumbai, Bengaluru, India"
    assert jobs[1].remote is True


def test_zoho_skips_unpublished_and_non_dict():
    data = [None, {"Posting_Title": "A", "Publish": False}, {"Posting_Title": "B", "Publish": True, "id": "1"}]
    assert [j.title for j in zoho.parse(data, "C", "h")] == ["B"]


def test_zoho_falls_back_to_com_then_not_found():
    page = (FX / "zoho/careers.html").read_text()
    hosts = []

    def h(r):
        hosts.append(r.url.host)
        return httpx.Response(200, text=page) if r.url.host.endswith(".com") else httpx.Response(404)
    assert len(zoho.fetch("leegality", "C", _client(h))) == 2
    assert hosts == ["leegality.zohorecruit.in", "leegality.zohorecruit.com"]
    with pytest.raises(ValueError):
        zoho.fetch("none", "C", _client(lambda r: httpx.Response(404)))


# smartrecruiters
def test_smartrecruiters_parse():
    jobs = smartrecruiters.parse(_json("smartrecruiters/postings.json"), "ixigo", "ixigo")
    assert len(jobs) == 3
    assert jobs[0].title == "Growth Engineer (Full stack)"
    assert jobs[0].url == "https://jobs.smartrecruiters.com/ixigo/744000168853789"
    assert jobs[0].location == "Gurgaon, India"
    assert jobs[1].location == "New Delhi, DL, India"


def test_smartrecruiters_hard_page_cap():
    calls = []

    def h(r):
        calls.append(1)
        return httpx.Response(200, json={"totalFound": 10 ** 9, "content": [{"id": "1", "name": "T", "location": {}}]})
    smartrecruiters.fetch("X", "X", _client(h))
    assert len(calls) == 50


def test_smartrecruiters_skips_non_dict():
    assert smartrecruiters.parse({"content": [None, {"id": "1", "name": "T"}]}, "C", "t")[0].title == "T"


def test_smartrecruiters_paginates_and_not_found():
    calls = []

    def h(r):
        off = int(r.url.params["offset"])
        calls.append(off)
        n = 100 if off == 0 else 20
        return httpx.Response(200, json={"totalFound": 120, "content": [
            {"id": str(off + i), "name": "T", "location": {}} for i in range(n)]})
    assert len(smartrecruiters.fetch("X", "X", _client(h))) == 120
    assert calls == [0, 100]
    with pytest.raises(ValueError):
        smartrecruiters.fetch("X", "X", _client(lambda r: httpx.Response(404)))
    assert smartrecruiters.fetch("X", "X", _client(lambda r: httpx.Response(200, json={"totalFound": 0, "content": []}))) == []


# workable
def test_workable_parse():
    jobs = workable.parse(_json("workable/widget.json"), "Lokal", "lokal-app")
    assert len(jobs) == 3
    assert jobs[0].title == "Ad Creative Writer- Posters"
    assert jobs[0].url == "https://apply.workable.com/j/2C77EB8436"
    assert jobs[0].location == "Bengaluru, Karnataka, India"


def test_workable_skips_non_dict():
    assert len(workable.parse({"jobs": [None, {"title": "T", "shortcode": "X"}]}, "C", "c")) == 1


def test_workable_not_found():
    with pytest.raises(ValueError):
        workable.fetch("zzz", "Z", _client(lambda r: httpx.Response(404, text="Not Found")))


# freshteam
def test_freshteam_parse_real_shape():
    jobs = freshteam.parse(_json("freshteam/jobs.json"), "Zolve")
    assert len(jobs) == 3
    assert jobs[0].title == "Brand Strategist & Copywriter"
    assert jobs[0].location == "Bengaluru, India"  # branch `location` field
    assert jobs[0].url.startswith("https://zolve.freshteam.com/jobs/")
    assert jobs[0].description.startswith("ABOUT ZOLVE")


def test_freshteam_location_fallback_and_deleted():
    data = {"branches": [{"id": 1, "city": "Pune", "state": "MH", "country_code": "IN"}],
            "jobs": [{"title": "A", "branch_id": 1, "url": "u1"},
                     {"title": "B", "branch_id": 1, "deleted": True, "url": "u2"},
                     None]}
    jobs = freshteam.parse(data, "Z")
    assert [j.title for j in jobs] == ["A"] and jobs[0].location == "Pune, MH, IN"


def test_freshteam_html_is_not_found():
    with pytest.raises(ValueError):
        freshteam.fetch("zzz", "Z", _client(lambda r: httpx.Response(200, text="<html>jobs</html>")))
    ok = _client(lambda r: httpx.Response(200, text=(FX / "freshteam/jobs.json").read_text()))
    assert len(freshteam.fetch("zolve", "Zolve", ok)) == 3


# recruitee
def test_recruitee_parse():
    jobs = recruitee.parse(_json("recruitee/offers.json"), "Aftershoot")
    assert len(jobs) == 2
    assert jobs[0].url == "https://careers.aftershoot.com/o/talent-acquisition-intern"
    assert jobs[0].location == "Delhi, Delhi, India"
    assert jobs[0].description.startswith("About Aftershoot")
    assert jobs[1].remote is True


def test_recruitee_skips_non_dict():
    assert len(recruitee.parse({"offers": [None, {"title": "T"}]}, "C")) == 1


def test_recruitee_not_found():
    with pytest.raises(ValueError):
        recruitee.fetch("zzz", "Z", _client(lambda r: httpx.Response(404, json={"error": "Not Found"})))
