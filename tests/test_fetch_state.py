import httpx

from pipeline import fetch, state
from pipeline.models import RawJob

BOARD = "https://jobs.example.vc"
VC = [{"platform": "getro", "url": BOARD, "name": "Example VC"}]


def url(i):
    return f"{BOARD}/companies/acme/jobs/{i}-head-of-product-{i}"


class FakeGetro:
    """Stands in for the Getro reader: reports the sitemap, fetches every URL not seen relevant."""

    def __init__(self):
        self.live = []
        self.fetched = []

    def __call__(self, token, company, client):
        ctx = client.context
        ctx["getro_live"][token] = set(self.live)
        out = []
        for u in self.live:
            if ctx["seen_urls"].get(u):
                continue
            self.fetched.append(u)
            out.append(RawJob(company="Acme", title=f"Head of Product {u[-1]}", location="Bengaluru", url=u,
                              source="getro"))
        return out


def run_day(conn, reader, monkeypatch, day):
    monkeypatch.setitem(fetch.FETCHERS, "getro", reader)
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    jobs, _ = fetch.run([], VC, conn, client=client, today=day, sleep=lambda s: None)
    return sorted(j["url"] for j in jobs)


def test_getro_cache_survives_bad_sitemap_day_and_removed_urls_are_refetched(monkeypatch):
    conn = state.open_state(":memory:")
    reader = FakeGetro()
    reader.live = [url(i) for i in range(1, 5)]
    assert run_day(conn, reader, monkeypatch, "2026-12-01") == reader.live

    reader.live, reader.fetched = [], []  # bad sitemap day: cache kept
    run_day(conn, reader, monkeypatch, "2026-12-02")
    reader.live = [url(i) for i in range(1, 5)]
    assert run_day(conn, reader, monkeypatch, "2026-12-03") == reader.live  # still emitted, from cache
    assert reader.fetched == []

    reader.live = [url(i) for i in range(1, 4)]  # url(4) genuinely removed (25% shrink)
    assert run_day(conn, reader, monkeypatch, "2026-12-04") == reader.live
    reader.live = [url(i) for i in range(1, 5)]  # ... and back: refetched, not lost
    assert run_day(conn, reader, monkeypatch, "2026-12-05") == reader.live
    assert reader.fetched == [url(4)]


def test_dedupe_keeps_india_region_and_smallest_id():
    base = {"company": "Acme", "title": "Head of Product", "remote": False, "url": "", "source": "x",
            "source_type": "company", "via": "", "description": ""}
    us = dict(base, id="aaa", location="Remote - US", remote=True, region="remote")
    blr = dict(base, id="bbb", location="Bengaluru", region="india")
    groups = {}
    out, merged = fetch.dedupe([blr, us], groups)
    assert merged == 1 and len(out) == 1
    assert out[0]["id"] == "aaa" and out[0]["region"] == "india" and out[0]["remote"] is True
    assert out[0]["location"] == "Remote - US · Bengaluru"
    assert groups == {"aaa": ["bbb", "aaa"]}
