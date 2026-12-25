import threading
import time

from pipeline.ratelimit import HostLimiter, LimitedClient


class FakeTime:
    def __init__(self):
        self.t = 100.0
        self.sleeps = []

    def clock(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(round(s, 6))
        self.t += s


def test_same_host_spaced_by_interval():
    ft = FakeTime()
    lim = HostLimiter(default_interval=0.5, clock=ft.clock, sleep=ft.sleep)
    lim.wait("https://a.com/x")
    lim.wait("https://a.com/y")
    lim.wait("https://a.com/z")
    assert ft.sleeps == [0.5, 0.5]


def test_no_wait_after_interval_passed():
    ft = FakeTime()
    lim = HostLimiter(default_interval=0.5, clock=ft.clock, sleep=ft.sleep)
    lim.wait("https://a.com/x")
    ft.t += 2
    lim.wait("https://a.com/y")
    assert ft.sleeps == []


def test_different_hosts_independent():
    ft = FakeTime()
    lim = HostLimiter(default_interval=0.5, clock=ft.clock, sleep=ft.sleep)
    lim.wait("https://a.com/x")
    lim.wait("https://b.com/x")
    lim.wait("https://C.com/x")
    assert ft.sleeps == []


def test_per_host_override_and_set_interval():
    ft = FakeTime()
    lim = HostLimiter(default_interval=0.5, per_host={"slow.com": 2.0}, clock=ft.clock, sleep=ft.sleep)
    lim.wait("https://slow.com/1")
    lim.wait("https://slow.com/2")
    assert ft.sleeps == [2.0]
    lim.set_interval("board.example", 1.0)
    assert lim.interval_for("board.example") == 1.0
    assert lim.interval_for("other.example") == 0.5
    lim.wait("https://board.example/1")
    lim.wait("https://board.example/2")
    assert ft.sleeps == [2.0, 1.0]


def test_thread_safe_real_time():
    lim = HostLimiter(default_interval=0.05)
    t0 = time.monotonic()
    threads = [threading.Thread(target=lim.wait, args=("https://same.com/",)) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert time.monotonic() - t0 >= 0.19  # 5 calls, 4 gaps of 0.05


def test_different_hosts_do_not_block_each_other_real_time():
    lim = HostLimiter(default_interval=1.0)
    lim.wait("https://a.com/")
    t0 = time.monotonic()
    t = threading.Thread(target=lim.wait, args=("https://a.com/",))
    t.start()
    time.sleep(0.02)
    lim.wait("https://b.com/")
    assert time.monotonic() - t0 < 0.5
    t.join()


class FakeHttp:
    def __init__(self):
        self.calls = []
        self.headers = {"User-Agent": "ua"}

    def get(self, url, **kw):
        self.calls.append(("get", url, kw))
        return "G"

    def post(self, url, **kw):
        self.calls.append(("post", url, kw))
        return "P"


class RecLimiter:
    def __init__(self):
        self.urls = []

    def wait(self, url):
        self.urls.append(url)


def test_limited_client_waits_then_forwards():
    http, lim = FakeHttp(), RecLimiter()
    c = LimitedClient(http, lim)
    assert c.get("https://a.com/1", timeout=5) == "G"
    assert c.post("https://b.com/2", json={"x": 1}) == "P"
    assert lim.urls == ["https://a.com/1", "https://b.com/2"]
    assert http.calls == [("get", "https://a.com/1", {"timeout": 5}), ("post", "https://b.com/2", {"json": {"x": 1}})]
    assert c.headers == {"User-Agent": "ua"}  # other attributes forwarded
    assert c.limiter is lim
    assert c.context == {}


class FakeHttp2(FakeHttp):
    def head(self, url, **kw):
        self.calls.append(("head", url, kw))
        return "H"

    def stream(self, method, url, **kw):
        self.calls.append(("stream", method, url, kw))
        return "S"


def test_limited_client_limits_head_and_stream():
    http, lim = FakeHttp2(), RecLimiter()
    c = LimitedClient(http, lim)
    assert c.head("https://a.com/h") == "H"
    assert c.stream("GET", "https://b.com/s", timeout=3) == "S"
    assert lim.urls == ["https://a.com/h", "https://b.com/s"]
    assert http.calls[-1] == ("stream", "GET", "https://b.com/s", {"timeout": 3})


def test_limited_client_rejects_none_client():
    import pytest
    with pytest.raises(ValueError):
        LimitedClient(None, RecLimiter())
