from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from pipeline.sources import bamboohr, breezy, careers_diff, kula, rippling, teamtailor, z47
from pipeline.sources.registry import FETCHERS

FX = Path(__file__).parent / "fixtures"


def _read(rel):
    return (FX / rel).read_text(encoding="utf-8")


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _serving(body, status=200, seen=None):
    def h(req):
        if seen is not None:
            seen.append(str(req.url))
        return httpx.Response(status, content=body if isinstance(body, bytes) else body.encode())
    return _client(h)


def test_registered():
    for name in ("kula", "rippling", "breezy", "bamboohr", "teamtailor", "z47", "careers_diff"):
        assert name in FETCHERS


# kula
def test_kula_cards_parse_title_location_url():
    jobs = kula.parse(_read("kula/plumhq.html"), "plumhq", "Plum")
    assert len(jobs) == 3
    j = jobs[1]
    assert j.title == "Cashless Claims Specialist"
    assert j.location == "Bengaluru, Karnataka, India"
    assert j.url == "https://careers.kula.ai/plumhq/14860-cashless-claims-specialist"
    assert j.company == "Plum" and j.source == "kula"
    assert "css-" not in jobs[0].location  # inline <style> must not leak into text


def test_kula_accordion_layout_and_fetch_url():
    jobs = kula.parse(_read("kula/clevertap.html"), "clevertap", "CleverTap")
    assert jobs and all(j.url.startswith("https://careers.kula.ai/clevertap/") for j in jobs)
    assert all(j.title and "Apply Now" not in j.title for j in jobs)
    assert any("India" in j.location for j in jobs)
    seen = []
    out = kula.fetch("plumhq", "Plum", _serving(_read("kula/plumhq.html"), seen=seen))
    assert seen == ["https://careers.kula.ai/plumhq"] and len(out) == 3


def test_kula_http_error_raises():
    with pytest.raises(httpx.HTTPStatusError):
        kula.fetch("nope", "X", _serving("", status=404))


# rippling
def test_rippling_parse():
    jobs = rippling.parse(json.loads(_read("rippling/asite.json")), "Asite")
    assert len(jobs) == 3
    assert jobs[0].title == "Customer Success Manager (Secure Projects)"
    assert jobs[0].location == "London, United Kingdom"
    assert jobs[0].url.startswith("https://ats.rippling.com/asite/jobs/")
    assert jobs[0].description == ""


def test_rippling_fetch_url_and_bad_payload():
    seen = []
    out = rippling.fetch("asite", "Asite", _serving(_read("rippling/asite.json"), seen=seen))
    assert seen == ["https://api.rippling.com/platform/api/ats/v1/board/asite/jobs"] and len(out) == 3
    with pytest.raises(ValueError):
        rippling.parse({"error": "x"}, "Asite")


# breezy
def test_breezy_parse_location_from_city_country():
    data = json.loads(_read("breezy/stake.json"))
    jobs = breezy.parse(data, "Stake")
    assert len(jobs) == 3
    assert jobs[0].title == "Engineering Technical Lead - Banking"
    assert jobs[0].location == "Sydney, NSW"
    assert jobs[0].url.startswith("https://stake.breezy.hr/p/")


def test_breezy_location_name_and_remote_flag():
    jobs = breezy.parse([{"name": "A", "url": "u", "location": {"name": "Remote - India", "is_remote": True}}], "X")
    assert jobs[0].location == "Remote - India" and jobs[0].remote is True
    seen = []
    breezy.fetch("stake", "Stake", _serving(_read("breezy/stake.json"), seen=seen))
    assert seen == ["https://stake.breezy.hr/json"]


# bamboohr
def test_bamboohr_parse_builds_url():
    jobs = bamboohr.parse(json.loads(_read("bamboohr/iqgeo.json")), "iqgeo", "IQGeo")
    assert len(jobs) == 3
    assert jobs[0].title == "General Applications"
    assert jobs[0].location == "Denver, Colorado"
    assert jobs[0].url == "https://iqgeo.bamboohr.com/careers/96"


def test_bamboohr_fetch_and_bad_payload():
    seen = []
    out = bamboohr.fetch("iqgeo", "IQGeo", _serving(_read("bamboohr/iqgeo.json"), seen=seen))
    assert seen == ["https://iqgeo.bamboohr.com/careers/list"] and len(out) == 3
    with pytest.raises(ValueError):
        bamboohr.parse([], "iqgeo", "X")


# teamtailor
def test_teamtailor_parse_rss():
    jobs = teamtailor.parse(_read("teamtailor/clarisights.rss"), "Clarisights")
    assert len(jobs) == 1
    j = jobs[0]
    assert j.title == "Forward Deployed Engineer"
    assert j.url == "https://clarisights.teamtailor.com/jobs/8890627-forward-deployed-engineer"
    assert j.location == "Bengaluru, India"
    assert j.description == "Short description."


def test_teamtailor_fetch_and_bad_xml():
    seen = []
    out = teamtailor.fetch("clarisights", "Clarisights", _serving(_read("teamtailor/clarisights.rss").encode(), seen=seen))
    assert seen == ["https://clarisights.teamtailor.com/jobs.rss"] and len(out) == 1
    with pytest.raises(ValueError):
        teamtailor.parse("<html><nope", "X")


# z47
def test_z47_company_mapping():
    jobs = z47.parse(json.loads(_read("z47/jobs.json")))
    assert jobs[0].company == "Z47" and jobs[0].title == "Executive Assistant"
    assert jobs[1].company == "Z47 portfolio company"
    assert all(j.source == "z47:Z47" for j in jobs)


def test_z47_fetch_ignores_token():
    seen = []
    out = z47.fetch("whatever", "ignored", _serving(_read("z47/jobs.json"), seen=seen))
    assert seen == ["https://careers-api.z47.com/jobs.json"] and len(out) == 4


# careers_diff
def test_careers_blume():
    jobs = careers_diff.parse_blume(_read("careers_diff/blume.html"))
    assert [j.title for j in jobs] == ["Growth Investments", "Analyst — Investor Success"]
    assert jobs[0].url == "https://binary.so/PzvLYa4"
    assert jobs[1].url == "https://watson-intake.onrender.com/apply/analyst-investor-success"
    assert all(j.company == "Blume Ventures" for j in jobs)
    assert all(j.source == "careers_diff:Blume Ventures" for j in jobs)


def test_careers_antler_jazzhr():
    jobs = careers_diff.parse_antler(_read("careers_diff/antler.html"))
    assert [j.title for j in jobs] == ["Investment Team", "Scouting Manager/ASC", "Analyst"]
    assert jobs[0].location == "Berlin, Berlin, Germany"
    assert jobs[0].url == "https://antler.applytojob.com/apply/hOqBGzZ1Mt/Investment-Team"
    assert jobs[2].remote is True and jobs[0].company == "Antler"
    assert jobs[0].source == "careers_diff:Antler"


def test_careers_together_placeholder_vs_changed():
    assert careers_diff.parse_together(_read("careers_diff/together_placeholder.html")) == []
    jobs = careers_diff.parse_together(_read("careers_diff/together_changed.html"))
    assert len(jobs) == 1
    assert jobs[0].title == "Careers page updated — check manually"
    assert jobs[0].url == "https://www.together.fund/careers" and jobs[0].company == "Together Fund"
    assert jobs[0].source == "careers_diff:Together Fund"


def test_careers_diff_fetch_dispatch_and_unknown_key():
    seen = []
    out = careers_diff.fetch("antler_jazzhr", "Antler", _serving(_read("careers_diff/antler.html"), seen=seen))
    assert seen == ["https://antler.applytojob.com/apply"] and len(out) == 3
    with pytest.raises(ValueError):
        careers_diff.fetch("nope", "X", _serving(""))


def test_bamboohr_skips_no_id_and_adds_country():
    data = {"result": [{"jobOpeningName": "NoId"}, None,
                       {"id": "5", "jobOpeningName": "A", "location": {"city": "Pune", "state": "MH"}, "atsLocation": {"country": "India"}},
                       {"id": "6", "jobOpeningName": "B", "location": {"city": "Cork"}, "atsLocation": {"city": None, "state": None, "country": "Ireland"}}]}
    jobs = bamboohr.parse(data, "t", "T")
    assert [j.title for j in jobs] == ["A", "B"]
    assert jobs[0].location == "Pune, MH, India" and jobs[1].location == "Cork, Ireland"


def test_rippling_skips_non_dict():
    assert len(rippling.parse([None, {"name": "A", "url": "u"}], "X")) == 1


def test_teamtailor_rejects_entities():
    bad = '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "b">]><rss><channel><item><title>&a;</title></item></channel></rss>'
    with pytest.raises(ValueError):
        teamtailor.parse(bad, "X")
    with pytest.raises(ValueError):
        teamtailor.parse(bad.encode(), "X")
