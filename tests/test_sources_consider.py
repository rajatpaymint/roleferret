from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from pipeline.sources import consider

FX = Path(__file__).parent / "fixtures" / "consider"
HTML = (FX / "jobs_page.html").read_text()
P1 = json.loads((FX / "search_page1.json").read_text())
P2 = json.loads((FX / "search_page2.json").read_text())


class Resp:
    def __init__(self, status=200, text="", data=None, cookies=None):
        self.status_code, self.text, self._d = status, text, data
        self.cookies = httpx.Cookies(cookies or {})

    def json(self):
        return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("e", request=httpx.Request("GET", "https://x"),
                                        response=httpx.Response(self.status_code))


class FakeClient:
    def __init__(self, pages, html=HTML, post_status=200):
        self.pages, self.html, self.post_status = list(pages), html, post_status
        self.posts, self.gets = [], []

    def get(self, url, **kw):
        self.gets.append(url)
        return Resp(text=self.html, cookies={"sid": "abc"})

    def post(self, url, **kw):
        self.posts.append((url, kw))
        if self.post_status != 200:
            return Resp(status=self.post_status)
        return Resp(data=self.pages.pop(0))


def test_extract_session():
    tok, board = consider.extract_session(HTML)
    assert tok and board == {"id": "sequoia-capital-india", "isParent": True}


def test_missing_token_raises():
    with pytest.raises(ValueError):
        consider.fetch("https://careers.x.com", "X", FakeClient([], html="<html>no token</html>"))


def test_pagination_two_pages_and_request_shape():
    c = FakeClient([P1, P2])
    jobs = consider.fetch("https://careers.peakxv.com/jobs", "Peak XV", c)
    assert len(jobs) == len(P1["jobs"]) + len(P2["jobs"])
    assert c.gets == ["https://careers.peakxv.com/jobs"]
    url0, kw0 = c.posts[0]
    assert url0 == "https://careers.peakxv.com/api-boards/search-jobs"
    assert kw0["json"]["meta"] == {"size": 1000}
    assert kw0["json"]["query"] == {"locations": ["India"]}
    assert kw0["headers"]["x-csrf-token"]
    assert kw0["headers"]["cookie"] == "sid=abc"
    assert "cookies" not in kw0
    assert c.posts[1][1]["json"]["meta"]["sequence"] == P1["meta"]["sequence"]


def test_page_cap():
    c = FakeClient([P1] * 50)
    consider.fetch("https://b.example.com", "B", c)
    assert len(c.posts) == consider.MAX_PAGES


def test_mapping():
    j = consider.parse(P1, "Peak XV")
    assert j[0].company == P1["jobs"][0]["companyName"]
    assert j[0].source == "consider:Peak XV"
    assert j[0].location == "; ".join(P1["jobs"][0]["locations"])
    assert j[0].url == P1["jobs"][0]["applyUrl"]
    assert j[1].url == P1["jobs"][1]["url"]  # empty applyUrl falls back to url
    assert consider.parse(P2, "x")[0].remote is True
    assert j[0].description == ""
    assert j[0].apply_url == P1["jobs"][0]["applyUrl"]
    assert j[1].apply_url == ""  # no applyUrl: nothing to mine beyond url


def test_apply_urls():
    urls = consider.apply_urls(P1)
    assert urls == [P1["jobs"][0]["applyUrl"], P1["jobs"][1]["url"]]
    assert consider.apply_urls(P1["jobs"]) == urls


def test_412_surfaces():
    with pytest.raises(httpx.HTTPStatusError):
        consider.fetch("https://b.example.com", "B", FakeClient([], post_status=412))


def test_non_dict_payload_raises():
    c = FakeClient([["not", "a", "dict"]])
    with pytest.raises(ValueError):
        consider.fetch("https://b.example.com", "B", c)


def test_page_cap_logs_truncation(caplog):
    c = FakeClient([P1] * 50)
    with caplog.at_level("WARNING"):
        consider.fetch("https://b.example.com", "B", c)
    assert any("truncated" in r.message for r in caplog.records)


def test_non_dict_items_skipped():
    out = consider.parse({"jobs": [None, "x", {"title": "T", "companyName": "C", "locations": [None, "Pune"]}]}, "B")
    assert len(out) == 1 and out[0].location == "Pune"
    assert consider.apply_urls({"jobs": [None, {"applyUrl": "u"}]}) == ["u"]


# ---- shared-backend throttling (all Consider boards CNAME to boards.consider.com) ----

class FlakyClient(FakeClient):
    """GET /jobs and POST search-jobs answer 405 a given number of times first."""

    def __init__(self, pages, get_405=0, post_405=0):
        super().__init__(pages)
        self.get_405, self.post_405 = get_405, post_405

    def get(self, url, **kw):
        if self.get_405:
            self.get_405 -= 1
            self.gets.append(url)
            return Resp(status=405)
        return super().get(url, **kw)

    def post(self, url, **kw):
        if self.post_405:
            self.post_405 -= 1
            self.posts.append((url, kw))
            return Resp(status=405)
        return super().post(url, **kw)


def test_405_on_search_is_retried(monkeypatch):
    sleeps = []
    monkeypatch.setattr(consider, "_sleep", sleeps.append)
    c = FlakyClient([P1, P2], post_405=2)
    jobs = consider.fetch("https://careers.visionfund.com", "SoftBank Vision Fund", c)
    assert len(jobs) == len(P1["jobs"]) + len(P2["jobs"])
    assert sleeps == list(consider.THROTTLE_DELAYS[:2])


def test_405_on_jobs_page_is_retried(monkeypatch):
    monkeypatch.setattr(consider, "_sleep", lambda s: None)
    c = FlakyClient([P1, P2], get_405=1)
    assert consider.fetch("https://careers.owlvc.com", "Owl Ventures", c)
    assert len(c.gets) == 2


def test_boards_fetched_one_at_a_time(monkeypatch):
    import threading
    import time
    active, peak = [0], [0]
    lock = threading.Lock()

    class Slow(FakeClient):
        def get(self, url, **kw):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.02)
            with lock:
                active[0] -= 1
            return super().get(url, **kw)

    threads = [threading.Thread(target=consider.fetch, args=("https://b%d.example.com" % i, "B", Slow([P2])))
               for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 1


# ---- lock release while sleeping, run deadline, wait cap ----

class CtxClient(FlakyClient):
    def __init__(self, pages, context=None, **kw):
        super().__init__(pages, **kw)
        self.context = context if context is not None else {}


def test_lock_released_while_sleeping(monkeypatch):
    held = []
    monkeypatch.setattr(consider, "_sleep", lambda s: held.append(consider._BOARD_LOCK.locked()))
    c = FlakyClient([P1, P2], post_405=1)
    consider.fetch("https://careers.x.com", "X", c)
    assert held == [False]
    assert not consider._BOARD_LOCK.locked()


def test_deadline_passed_before_retry(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(consider, "_sleep", lambda s: now.__setitem__(0, now[0] + s))
    c = CtxClient([P1], context={"deadline": 105.0, "clock": lambda: now[0]}, post_405=5)
    with pytest.raises(RuntimeError, match="deadline"):
        consider.fetch("https://careers.x.com", "X", c)
    assert not consider._BOARD_LOCK.locked()
    assert len(c.posts) == 1  # slept past the deadline, then gave up


def test_deadline_passed_before_start(monkeypatch):
    c = CtxClient([P1], context={"deadline": 1.0, "clock": lambda: 2.0})
    with pytest.raises(RuntimeError, match="deadline"):
        consider.fetch("https://careers.x.com", "X", c)
    assert c.gets == []
    assert not consider._BOARD_LOCK.locked()


def test_total_wait_capped_and_exhaustion_not_retryable(monkeypatch):
    sleeps = []
    monkeypatch.setattr(consider, "_sleep", sleeps.append)
    monkeypatch.setattr(consider, "THROTTLE_DELAYS", (30, 30, 30))
    c = FlakyClient([P1], post_405=99)
    with pytest.raises(ValueError, match="consider") as ei:
        consider.fetch("https://careers.x.com", "X", c)
    assert sum(sleeps) <= consider.MAX_TOTAL_WAIT == 45
    fetch = pytest.importorskip("pipeline.fetch")  # pipeline.fetch arrives in Task 5
    assert not fetch._retryable(ei.value)


def test_persistent_405_surfaces(monkeypatch):
    monkeypatch.setattr(consider, "_sleep", lambda s: None)
    c = FlakyClient([P1], post_405=99)
    with pytest.raises(ValueError):
        consider.fetch("https://careers.lightrock.com", "Lightrock", c)
    assert len(c.posts) == len(consider.THROTTLE_DELAYS) + 1
