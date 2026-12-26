from __future__ import annotations

from pathlib import Path

from pipeline.discovery import sitescan
from pipeline.discovery.sitescan import RobotsCache, ScanResult, scan

FIX = Path(__file__).parent / "fixtures" / "discovery"


def fx(name):
    return (FIX / name).read_text()


class Resp:
    def __init__(self, status=200, text="", url="", headers=None):
        self.status_code = status
        self.content = text.encode()
        self.text = text
        self.url = url
        self.headers = headers if headers is not None else {"content-type": "text/html"}


class FakeClient:
    """get-only fake: routes maps url -> Resp | str | Exception; unknown urls 404. Records requests."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.headers = {"User-Agent": "RoleFerret/0.1"}

    def get(self, url, **kw):
        self.calls.append(url)
        r = self.routes.get(url)
        if isinstance(r, Exception):
            raise r
        if r is None:
            return Resp(404, "", url)
        if isinstance(r, str):
            r = Resp(200, r, url)
        if not r.url:
            r.url = url
        return r


def run(routes, domain="x.com"):
    c = FakeClient(routes)
    return scan(domain, c, RobotsCache()), c


def test_anchor_detection():
    r, _ = run({"https://acme.com/": fx("home_anchor.html")}, "acme.com")
    assert (r.ats, r.slug, r.note, r.method) == ("keka", "acme", "found", "site_scan")
    assert r.careers_url == "https://acme.com/"


def test_iframe_detection():
    r, _ = run({"https://beta.com/": fx("home_iframe.html")}, "beta.com")
    assert (r.ats, r.slug) == ("greenhouse", "betalabs")


def test_script_tag_detection():
    r, _ = run({"https://gamma.com/": fx("home_script.html")}, "gamma.com")
    # both resemble the company; the exact label match beats the earlier slug that merely contains it
    assert (r.ats, r.slug) == ("ashby", "gamma")


def test_prefers_exact_name_over_containing_slug():
    home = ('<a href="https://boards.greenhouse.io/talkspacetherapist">a</a>'
            '<a href="https://job-boards.greenhouse.io/talkspacepsychiatry">b</a>'
            '<a href="https://boards.greenhouse.io/talkspace">c</a>')
    r, _ = run({"https://talkspace.com/": home}, "talkspace.com")
    assert (r.ats, r.slug, r.note, r.needs_validation) == ("greenhouse", "talkspace", "found", False)
    r2, _ = run({"https://talkspace.com/": home}, "talkspace.com")
    assert sitescan.exact_match("talkspace", "Talkspace", "talkspace.com")
    assert not sitescan.exact_match("talkspacetherapist", "Talkspace", "talkspace.com")


def test_inline_script_embed_snippet():
    r, _ = run({"https://delta.com/": fx("home_inline_embed.html")}, "delta.com")
    assert (r.ats, r.slug) == ("ashby", "deltaco")


def test_lever_link():
    r, _ = run({"https://theta.com/": fx("home_lever_freshteam.html")}, "theta.com")
    assert (r.ats, r.slug) == ("lever", "theta")


def test_follows_careers_link_and_ignores_offsite():
    routes = {"https://epsilon.com/": fx("home_careers_link.html"),
              "https://epsilon.com/company/work-with-us": fx("careers_zoho.html")}
    r, c = run(routes, "epsilon.com")
    assert (r.ats, r.slug, r.note) == ("zoho", "epsilon", "found")
    assert r.careers_url == "https://epsilon.com/company/work-with-us"
    assert not any("other.example.org" in u for u in c.calls)


def test_careers_fallback_path():
    routes = {"https://zeta.example/": fx("home_plain.html"), "https://zeta.example/careers": fx("careers_zoho.html")}
    r, c = run(routes, "zeta.example")
    assert (r.ats, r.slug) == ("zoho", "epsilon")
    assert r.careers_url == "https://zeta.example/careers"


def test_https_falls_back_to_http():
    routes = {"https://eta.com/": OSError("tls"), "https://www.eta.com/": OSError("tls"),
              "https://eta.com/robots.txt": OSError("tls"), "https://www.eta.com/robots.txt": OSError("tls"),
              "http://eta.com/": fx("home_anchor.html")}
    r, _ = run(routes, "eta.com")
    assert r.ats == "keka"


def test_robots_disallow_home():
    routes = {"https://acme.com/robots.txt": "User-agent: *\nDisallow: /\n", "https://acme.com/": fx("home_anchor.html")}
    r, c = run(routes, "acme.com")
    assert (r.ats, r.note) == (None, "robots")
    assert "https://acme.com/" not in c.calls


def test_robots_403_means_disallow():
    r, _ = run({"https://acme.com/robots.txt": Resp(403, "", ""), "https://acme.com/": fx("home_anchor.html")}, "acme.com")
    assert r.note == "robots"


def test_robots_disallow_careers_only_skips_that_page():
    routes = {"https://zeta.example/robots.txt": "User-agent: *\nDisallow: /careers\n",
              "https://zeta.example/": fx("home_plain.html"), "https://zeta.example/careers": fx("careers_zoho.html")}
    r, c = run(routes, "zeta.example")
    assert r.ats is None and "https://zeta.example/careers" not in c.calls


def test_challenge_page():
    r, _ = run({"https://acme.com/": Resp(503, fx("challenge.html"), "")}, "acme.com")
    assert (r.ats, r.note) == (None, "challenge")


def test_custom_careers_page_without_ats():
    routes = {"https://zeta.example/": '<a href="/careers">Careers</a>', "https://zeta.example/careers": fx("careers_custom.html")}
    r, _ = run(routes, "zeta.example")
    assert (r.ats, r.note, r.careers_url) == (None, "custom", "https://zeta.example/careers")


def test_none_when_no_careers_page():
    r, _ = run({"https://eta.com/": fx("home_plain.html")}, "eta.com")
    assert (r.ats, r.slug, r.careers_url, r.note) == (None, None, None, "none")


def test_unreachable_does_not_raise():
    err = OSError("dns")
    r, _ = run({u: err for u in ["https://eta.com/robots.txt", "http://eta.com/robots.txt",
                                 "https://www.eta.com/robots.txt", "http://www.eta.com/robots.txt"]}, "eta.com")
    assert (r.ats, r.note) == (None, "unreachable")


def test_unsupported_ats_ignored_then_none():
    html = '<a href="https://acme.darwinbox.in/ms/candidate/careers">Careers</a>'
    r, _ = run({"https://acme.com/": html}, "acme.com")
    assert r.ats is None and r.note != "found"


def test_robots_cache_fetches_once_and_5xx_raises():
    c = FakeClient({"https://a.com/robots.txt": "User-agent: *\nDisallow: /x\n", "https://b.com/robots.txt": Resp(500, "", "")})
    rc = RobotsCache()
    assert rc.allowed(c, "https://a.com/y") and not rc.allowed(c, "https://a.com/x/1")
    assert c.calls.count("https://a.com/robots.txt") == 1
    try:
        rc.allowed(c, "https://b.com/")
        assert False
    except sitescan.RobotsError:
        pass


def test_size_cap_with_stream():
    big = b"<html>" + b"a" * (3 * 1024 * 1024) + b'<a href="https://late.keka.com/">x</a>'

    class S:
        status_code, url, headers = 200, "https://big.com/", {"content-type": "text/html"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_bytes(self):
            for i in range(0, len(big), 65536):
                yield big[i:i + 65536]

    class C(FakeClient):
        def stream(self, method, url, **kw):
            return S()

    page = sitescan._get_page(C({}), "https://big.com/")
    assert len(page.html) <= sitescan.MAX_BYTES and "late.keka" not in page.html


# ---------- redirects (compliance) ----------

class KwClient(FakeClient):
    def __init__(self, routes):
        super().__init__(routes)
        self.kwargs = []

    def get(self, url, **kw):
        self.kwargs.append(kw)
        return super().get(url, **kw)


def redirect(to, status=301):
    return Resp(status, "", "", {"location": to})


def test_redirects_followed_by_hand_with_robots_check():
    routes = {"https://acme.com/": redirect("https://www.acme.com/"),
              "https://www.acme.com/robots.txt": "User-agent: *\nAllow: /\n",
              "https://www.acme.com/": fx("home_anchor.html")}
    c = KwClient(routes)
    r = scan("acme.com", c, RobotsCache())
    assert (r.ats, r.slug, r.careers_url) == ("keka", "acme", "https://www.acme.com/")
    page_kw = [kw for u, kw in zip(c.calls, c.kwargs) if not u.endswith("robots.txt")]
    assert page_kw and all(kw.get("follow_redirects") is False for kw in page_kw)
    # robots.txt of the redirect target was consulted before the hop
    assert c.calls.index("https://www.acme.com/robots.txt") < c.calls.index("https://www.acme.com/")


def test_redirect_to_disallowed_url_is_not_fetched():
    routes = {"https://acme.com/": redirect("https://www.acme.com/home"),
              "https://www.acme.com/robots.txt": "User-agent: *\nDisallow: /home\n",
              "https://www.acme.com/home": fx("home_anchor.html")}
    r, c = run(routes, "acme.com")
    assert r.note == "robots" and "https://www.acme.com/home" not in c.calls


def test_relative_redirect_and_final_url_recorded():
    routes = {"https://acme.com/": redirect("/en/", 302), "https://acme.com/en/": fx("home_anchor.html")}
    r, _ = run(routes, "acme.com")
    assert r.careers_url == "https://acme.com/en/"


def test_redirect_loop_capped():
    routes = {"https://acme.com/": redirect("https://acme.com/a")}
    for i in range(10):
        routes["https://acme.com/" + "a" * (i + 1)] = redirect("https://acme.com/" + "a" * (i + 2))
    r, c = run(routes, "acme.com")
    assert r.note == "unreachable"
    assert sum(1 for u in c.calls if u.startswith("https://acme.com/a")) <= sitescan.MAX_REDIRECTS


# ---------- robots: crawl-delay and 5xx ----------

class Limiter:
    def __init__(self):
        self.set = {}

    def set_interval(self, host, seconds):
        self.set[host] = seconds

    def interval_for(self, host):
        return self.set.get(host, 0.5)


def test_crawl_delay_honoured():
    c = FakeClient({"https://acme.com/robots.txt": "User-agent: *\nCrawl-delay: 10\n",
                    "https://acme.com/": fx("home_anchor.html")})
    c.limiter = Limiter()
    r = scan("acme.com", c, RobotsCache())
    assert r.ats == "keka" and c.limiter.set["acme.com"] == 10.0


def test_crawl_delay_above_max_means_no_crawl():
    c = FakeClient({"https://acme.com/robots.txt": "User-agent: *\nCrawl-delay: 120\n",
                    "https://acme.com/": fx("home_anchor.html")})
    c.limiter = Limiter()
    r = scan("acme.com", c, RobotsCache())
    assert r.note == "robots" and "https://acme.com/" not in c.calls


def test_robots_5xx_is_retryable_error_without_page_fetch():
    r, c = run({"https://acme.com/robots.txt": Resp(503, "", ""), "https://acme.com/": fx("home_anchor.html"),
                "https://www.acme.com/": fx("home_anchor.html")}, "acme.com")
    assert (r.ats, r.note) == (None, "robots_error")
    assert c.calls == ["https://acme.com/robots.txt"]


# ---------- detection ranking ----------

def test_homepage_unrelated_board_loses_to_careers_page_board():
    home = ('<a href="https://jobs.lever.co/othercompany">Our customer</a>'
            '<a href="/careers">Careers</a>')
    careers = '<iframe src="https://boards.greenhouse.io/embed/job_board?for=acmetech"></iframe>'
    r, _ = run({"https://acme.com/": home, "https://acme.com/careers": careers}, "acme.com")
    assert (r.ats, r.slug, r.note) == ("greenhouse", "acmetech", "found")
    assert r.careers_url == "https://acme.com/careers" and not r.needs_validation


def test_name_param_drives_resemblance():
    home = '<a href="https://jobs.lever.co/zentrum">Jobs</a><a href="https://jobs.ashbyhq.com/foo">x</a>'
    r, _ = run({"https://zt.io/": home}, "zt.io")
    assert r.note == "ambiguous"
    c = FakeClient({"https://zt.io/": home})
    r = scan("zt.io", c, RobotsCache(), name="Zentrum")
    assert (r.ats, r.slug, r.note, r.needs_validation) == ("lever", "zentrum", "found", False)


def test_reserved_slug_ignored():
    home = ('<script src="https://jobs.ashbyhq.com/static/embed.js"></script>'
            '<link href="https://jobs.lever.co/assets/x.css">'
            '<a href="https://acme.keka.com/careers/">Jobs</a>')
    r, _ = run({"https://acme.com/": home}, "acme.com")
    assert (r.ats, r.slug) == ("keka", "acme")
    assert sitescan.find_all('<a href="https://jobs.lever.co/widgets">x</a>', "https://a.com/") == []


def test_ambiguous_when_several_unrelated_boards():
    home = ('<a href="https://jobs.lever.co/foocorp">a</a>'
            '<script>var u="https://jobs.ashbyhq.com/barinc";</script>')
    r, _ = run({"https://acme.com/": home}, "acme.com")
    assert (r.ats, r.slug, r.note) == (None, None, "ambiguous")
    assert r.candidates[0] == ("lever", "foocorp") and ("ashby", "barinc") in r.candidates


def test_single_unrelated_board_needs_validation():
    r, _ = run({"https://acme.com/": '<a href="https://jobs.lever.co/foocorp">Jobs</a>'}, "acme.com")
    assert (r.ats, r.slug, r.note, r.needs_validation) == ("lever", "foocorp", "found", True)
    assert r.candidates == [("lever", "foocorp")]


def test_resembles():
    assert sitescan.resembles("acmetech", "", "acme.com")
    assert sitescan.resembles("razorpay", "Razorpay", "rzp.io")
    assert sitescan.resembles("razorpai", "", "razorpay.com")  # edit distance 1
    assert not sitescan.resembles("othercompany", "Acme", "acme.com")
    assert not sitescan.resembles("beta", "", "zeta.com")  # short labels: no fuzzy match


# ---------- minor ----------

def test_challenge_body_marker_ignored_on_200():
    html = '<script src="/cdn-cgi/challenge-platform/x.js"></script><a href="https://acme.keka.com/">Jobs</a>'
    r, _ = run({"https://acme.com/": html}, "acme.com")
    assert (r.ats, r.note) == ("keka", "found")


def test_bare_join_is_not_a_careers_link():
    home = '<a href="/join">Join</a><a href="/join-us">x</a>'
    links = sitescan.career_links(home, "https://acme.com/", "acme.com")
    assert links == ["https://acme.com/join-us"]
    assert sitescan.career_links('<a href="/team">Join our team</a>', "https://acme.com/", "acme.com") == \
        ["https://acme.com/team"]


def test_career_links_accept_homepage_final_host():
    routes = {"https://acme.com/": redirect("https://acme.io/"),
              "https://acme.io/": '<a href="https://acme.io/careers">Careers</a>',
              "https://acme.io/careers": fx("careers_zoho.html")}
    r, _ = run(routes, "acme.com")
    assert (r.ats, r.careers_url) == ("zoho", "https://acme.io/careers")


def test_careers_link_redirecting_to_ats_is_detected():
    routes = {"https://acme.com/": '<a href="/careers">Careers</a>',
              "https://acme.com/careers": redirect("https://jobs.lever.co/acme"),
              "https://jobs.lever.co/acme": "<html>jobs</html>"}
    r, _ = run(routes, "acme.com")
    assert (r.ats, r.slug, r.careers_url) == ("lever", "acme", "https://jobs.lever.co/acme")
