import pytest

from pipeline.sources import ashby, greenhouse, lever

GH = {"jobs": [{
    "id": 1,
    "title": "Senior Product Manager ",
    "location": {"name": "Bengaluru, Karnataka, India"},
    "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
    "content": "&lt;p&gt;Own the &lt;b&gt;lending&lt;/b&gt; roadmap&amp;nbsp;now&lt;/p&gt;",
}]}

LEVER = [
    {"id": "a1", "text": "Product Lead - Payments", "categories": {"location": "Bangalore", "team": "Product"},
     "hostedUrl": "https://jobs.lever.co/acme/a1", "descriptionPlain": "Own the payments roadmap.", "workplaceType": "onsite"},
    {"id": "a2", "text": "Staff Engineer", "categories": {"location": "Pune"},
     "hostedUrl": "https://jobs.lever.co/acme/a2", "descriptionPlain": "Build things.", "workplaceType": "remote"},
]

ASHBY = {"jobs": [{
    "id": "x", "title": "Chief of Staff", "location": "Mumbai", "isRemote": False,
    "jobUrl": "https://jobs.ashbyhq.com/acme/x", "descriptionPlain": "Work directly with the CEO.",
}]}


def test_greenhouse_parse():
    jobs = greenhouse.parse(GH, "Acme")
    assert len(jobs) == 1
    j = jobs[0]
    assert j.company == "Acme"
    assert j.title == "Senior Product Manager"
    assert j.location == "Bengaluru, Karnataka, India"
    assert j.url == "https://boards.greenhouse.io/acme/jobs/1"
    assert j.source == "greenhouse"
    assert "lending roadmap now" in j.description
    assert "<" not in j.description


def test_lever_parse():
    jobs = lever.parse(LEVER, "Acme")
    assert [j.title for j in jobs] == ["Product Lead - Payments", "Staff Engineer"]
    assert jobs[0].location == "Bangalore"
    assert jobs[0].remote is False
    assert jobs[1].remote is True
    assert jobs[0].source == "lever"


def test_ashby_parse():
    jobs = ashby.parse(ASHBY, "Acme")
    assert jobs[0].title == "Chief of Staff"
    assert jobs[0].url == "https://jobs.ashbyhq.com/acme/x"
    assert jobs[0].description == "Work directly with the CEO."
    assert jobs[0].source == "ashby"


def test_empty_payloads():
    assert greenhouse.parse({}, "A") == []
    assert lever.parse([], "A") == []
    assert ashby.parse({}, "A") == []


def test_null_jobs_ok():
    assert greenhouse.parse({"jobs": None}, "A") == []
    assert ashby.parse({"jobs": None}, "A") == []


def test_unexpected_payload_raises():
    with pytest.raises(ValueError):
        lever.parse({"error": "x"}, "A")
    with pytest.raises(ValueError):
        greenhouse.parse([], "A")
    with pytest.raises(ValueError):
        ashby.parse([], "A")


def test_ashby_unlisted_skipped_and_secondary_locations():
    data = {"jobs": [
        {"title": "Hidden", "location": "Pune", "isListed": False, "jobUrl": "u1"},
        {"title": "PM", "location": "Mumbai", "isListed": True, "jobUrl": "u2",
         "secondaryLocations": [{"location": "Delhi"}, "Remote", {"location": ""}]},
    ]}
    jobs = ashby.parse(data, "A")
    assert [j.title for j in jobs] == ["PM"]
    assert jobs[0].location == "Mumbai; Delhi; Remote"
    assert jobs[0].remote is True
