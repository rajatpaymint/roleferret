import gzip
import queue
from pathlib import Path

import httpx
import pytest

from pipeline.ratelimit import LimitedClient
from pipeline.relevance import title_relevant
from pipeline.sources import getro

FIX = Path(__file__).parent / "fixtures" / "getro"
BOARD = "https://jobs.example.vc"
JOB_HTML = (FIX / "job_truemeds.html").read_text()
ROBOTS_OK = "User-agent: *\nAllow: /\nSitemap: https://jobs.example.vc/sitemap.xml\nCrawl-delay: 1\n"


def urlset(urls):
    body = "".join(f"<url><loc>{u}</loc><lastmod>{lm}</lastmod></url>" for u, lm in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="x">{body}</urlset>'


def index(files):
    body = "".join(f"<sitemap><loc>{BOARD}/{f}</loc></sitemap>" for f in files)
    return f'<?xml version="1.0" encoding="UTF-8"?><sitemapindex xmlns="x">{body}</sitemapindex>'


def job(i, slug, org="acme-2", lastmod="2026-12-01"):
    return (f"{BOARD}/companies/{org}/jobs/{i}-{slug}", lastmod)


class FakeLimiter:
    def __init__(self):
        self.intervals = {}
        self.events = []

    def wait(self, url):
        self.events.append(("wait", url))

    def set_interval(self, host, seconds):
        self.intervals[host] = seconds
        self.events.append(("interval", host, seconds))


class Site:
    """Routes for a MockTransport; records every requested URL."""

    def __init__(self, routes, page=JOB_HTML):
        self.routes = dict(routes)
        self.page = page
        self.requested = []

    def __call__(self, request):
        url = str(request.url)
        self.requested.append(url)
        assert "api.getro.com" not in url
        if url in self.routes:
            body = self.routes[url]
            return httpx.Response(200, content=body if isinstance(body, bytes) else body.encode())
        if "/companies/" in url:
            return httpx.Response(200, text=self.page)
        return httpx.Response(404, text="nope")


def make_client(site, **ctx):
    base = httpx.Client(transport=httpx.MockTransport(site), headers={"User-Agent": "RoleFerret/1.0 (test)"})
    context = {"seen_urls": {}, "seen_new": queue.Queue(),
               "getro_stats": {}, "org_affinity": {}, "affinity_new": queue.Queue()}
    context.update(ctx)
    lim = FakeLimiter()
    return LimitedClient(base, lim, context=context), lim


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return sorted(out)


def page_fetches(site):
    return [u for u in site.requested if "/companies/" in u]


# ---------- pure parsing ----------

def test_parse_job_url_slug():
    assert getro.parse_job_url(f"{BOARD}/companies/truemeds-india-2/jobs/102913661-associate-director-hyperlocal-logistics") \
        == ("truemeds-india-2", "102913661", "associate director hyperlocal logistics")
    assert getro.parse_job_url(f"{BOARD}/companies/acme") is None
    assert getro.parse_job_url(f"{BOARD}/jobs") is None


def test_org_name_from_slug():
    assert getro.org_name("truemeds-india-2") == "Truemeds India"
    assert getro.org_name("radar-3-7750d087-ebfe-4a3e-8faa-ad4efbe0ac03") == "Radar"


def test_parse_real_job_page_jsonld():
    url = f"{BOARD}/companies/truemeds-india-2/jobs/102913661-associate-director-hyperlocal-logistics"
    j = getro.parse_job_page(JOB_HTML, url, "Accel")
    assert j.title == "Associate Director - Hyperlocal Logistics"
    assert j.company == "Truemeds India"
    assert j.location == "Mumbai, Maharashtra, India"
    assert j.source == "getro:Accel"
    assert j.url == url
    assert "hyperlocal fleet operations" in j.description and "<" not in j.description
    assert j.remote is False


def test_apply_url_from_next_data_current_job():
    url = f"{BOARD}/companies/truemeds-india-2/jobs/102913661-associate-director-hyperlocal-logistics"
    j = getro.parse_job_page(JOB_HTML, url, "Accel")
    assert j.url == url  # user-facing link stays the Getro page
    assert j.apply_url == ("https://in.linkedin.com/jobs/view/"
                           "associate-director-hyperlocal-logistics-at-truemeds-4499940813")
    no_ld = getro.LDJSON_RE.sub("", JOB_HTML)
    assert getro.parse_job_page(no_ld, url, "Accel").apply_url == j.apply_url
    assert getro.parse_job_page("<html></html>", url, "Accel").apply_url == ""


def test_jsonld_locations_list_country_and_telecommute():
    html = ('<script type="application/ld+json">{"@type":"JobPosting","title":"Head of Product",'
            '"description":"<p>null</p>","jobLocationType":"TELECOMMUTE",'
            '"hiringOrganization":{"name":"Earendil"},"jobLocation":['
            '{"@type":"Place","address":{"addressLocality":"San Francisco, CA, USA","addressCountry":"US"}},'
            '{"@type":"Place","address":{"addressLocality":"Pune","addressRegion":"MH","addressCountry":"IN"}}]}</script>')
    j = getro.parse_job_page(html, f"{BOARD}/companies/earendil-2/jobs/1-head-of-product", "Accel")
    assert j.location == "San Francisco, CA, USA; Pune, MH, India"
    assert j.description == ""
    assert j.remote is True and j.company == "Earendil"


def test_next_data_fallback_and_closed_job():
    no_ld = JOB_HTML.split('<script data-testid="job-ldjson"')[0] + JOB_HTML[JOB_HTML.index("</head>"):]
    url = f"{BOARD}/companies/truemeds-india-2/jobs/102913661-associate-director-hyperlocal-logistics"
    j = getro.parse_job_page(no_ld, url, "Accel")
    assert j.title == "Associate Director - Hyperlocal Logistics" and j.company == "Truemeds India"
    assert j.location == "Mumbai, Maharashtra, India"
    closed = JOB_HTML.replace('"status": "active"', '"status": "closed"')
    assert closed != JOB_HTML
    assert getro.parse_job_page(closed, url, "Accel") is None


def test_slug_fallback_without_page_data():
    j = getro.parse_job_page("<html></html>", f"{BOARD}/companies/acme-pay-3/jobs/9-head-of-product", "X")
    assert (j.title, j.company, j.location) == ("head of product", "Acme Pay", "")


# ---------- crawl ----------

def test_sitemap_index_followed_with_gzip_and_robots_delay():
    site = Site({
        f"{BOARD}/robots.txt": ROBOTS_OK.replace("Crawl-delay: 1", "Crawl-delay: 2"),
        f"{BOARD}/sitemap.xml": index(["sitemap_main.xml", "sitemap_companies.xml", "sitemap_jobs1.xml",
                                       "sitemap_jobs2.xml.gz"]),
        f"{BOARD}/sitemap_jobs1.xml": urlset([job(1, "head-of-product")]),
        f"{BOARD}/sitemap_jobs2.xml.gz": gzip.compress(urlset([job(2, "chief-of-staff"),
                                                              job(1, "head-of-product")]).encode()),
    })
    client, lim = make_client(site)
    urls = getro.job_urls(client, BOARD, "jobs.example.vc")
    assert [u for u, _ in urls] == [job(1, "head-of-product")[0], job(2, "chief-of-staff")[0]]
    assert f"{BOARD}/sitemap_main.xml" not in site.requested
    getro.check_robots(client, BOARD, "jobs.example.vc")
    assert lim.intervals["jobs.example.vc"] == 2.0


def _site_with(jobs_list):
    return Site({
        f"{BOARD}/robots.txt": ROBOTS_OK,
        f"{BOARD}/sitemap.xml": index(["sitemap_jobs1.xml"]),
        f"{BOARD}/sitemap_jobs1.xml": urlset(jobs_list),
    })


def test_prefilter_keeps_head_of_product_drops_irrelevant_and_records_seen():
    pm, eng = job(1, "head-of-product"), job(2, "line-cook")
    site = _site_with([pm, eng])
    client, lim = make_client(site)
    jobs = getro.fetch(BOARD, "Example", client)
    assert page_fetches(site) == [pm[0]]
    assert len(jobs) == 1 and jobs[0].url == pm[0] and jobs[0].source == "getro:Example"
    assert drain(client.context["seen_new"]) == [(pm[0], 1), (eng[0], 0)]
    assert lim.intervals["jobs.example.vc"] == 1.0
    assert title_relevant("head of product") and not title_relevant("line cook")


def test_seen_urls_skipped():
    a, b = job(1, "head-of-product"), job(2, "chief-of-staff")
    site = _site_with([a, b, job(3, "line-cook")])
    client, _ = make_client(site, seen_urls={a[0]: 1, job(3, "line-cook")[0]: 0})
    jobs = getro.fetch(BOARD, "Example", client)
    assert page_fetches(site) == [b[0]]
    assert [j.url for j in jobs] == [b[0]]
    assert drain(client.context["seen_new"]) == [(b[0], 1)]


def test_cap_respected_newest_first():
    jobs_list = [job(i, "head-of-product", lastmod=f"2026-12-{i:02d}") for i in range(1, 8)]
    site = _site_with(jobs_list)
    client, _ = make_client(site, getro_cap=3)
    out = getro.fetch(BOARD, "Example", client)
    assert len(page_fetches(site)) == 3
    assert [j.url for j in out] == [jobs_list[i][0] for i in (6, 5, 4)]
    # Relevant URLs beyond the cap are not recorded, so the next run picks them up.
    assert len(drain(client.context["seen_new"])) == 3
    assert client.context["getro_stats"]["Example"]["stopped"] == "cap"


def test_deadline_respected():
    jobs_list = [job(i, "head-of-product") for i in range(1, 6)]
    site = _site_with(jobs_list)
    ticks = iter([0, 1, 100, 100, 100])
    client, _ = make_client(site, deadline=50, clock=lambda: next(ticks))
    out = getro.fetch(BOARD, "Example", client)
    assert len(out) == 2 and len(page_fetches(site)) == 2
    assert client.context["getro_stats"]["Example"]["stopped"] == "deadline"


def test_failed_page_not_recorded_and_does_not_abort():
    a, b = job(1, "head-of-product"), job(2, "chief-of-staff")
    site = _site_with([a, b])
    orig = site.__call__

    def handler(request):
        if str(request.url) == a[0]:
            site.requested.append(a[0])
            return httpx.Response(500)
        return orig(request)

    base = httpx.Client(transport=httpx.MockTransport(handler))
    client = LimitedClient(base, FakeLimiter(), context={"seen_new": queue.Queue()})
    out = getro.fetch(BOARD, "Example", client)
    assert [j.url for j in out] == [b[0]]
    assert drain(client.context["seen_new"]) == [(b[0], 1)]


@pytest.mark.parametrize("robots", [
    "User-agent: *\nDisallow: /companies/\n",
    "User-agent: *\nDisallow: /sitemap\n",
    "User-agent: RoleFerret\nDisallow: /\n",
    "User-agent: *\nDisallow: /\n",
])
def test_robots_disallow_aborts(robots):
    site = Site({f"{BOARD}/robots.txt": robots})
    client, _ = make_client(site)
    with pytest.raises(ValueError):
        getro.fetch(BOARD, "Example", client)
    assert site.requested == [f"{BOARD}/robots.txt"]


def test_api_getro_never_called():
    site = Site({})
    client, _ = make_client(site)
    with pytest.raises(ValueError):
        getro.fetch("https://api.getro.com/v2/collections/1/jobs", "X", client)
    assert site.requested == []


def test_board_url_with_path_uses_origin():
    pm = job(1, "head-of-product")
    site = _site_with([pm])
    client, _ = make_client(site)
    assert len(getro.fetch(BOARD + "/jobs", "Example", client)) == 1
    assert site.requested[0] == f"{BOARD}/robots.txt"


def test_plain_urlset_sitemap_without_index():
    # Small boards (3one4, Antler) serve one urlset mixing board pages, companies and jobs.
    pm = job(1, "head-of-product")
    site = Site({
        f"{BOARD}/robots.txt": ROBOTS_OK,
        f"{BOARD}/sitemap.xml": urlset([(BOARD, ""), (f"{BOARD}/jobs", ""), (f"{BOARD}/companies/acme-2", ""), pm,
                                        ("https://other.example/companies/x/jobs/2-head-of-product", "")]),
    })
    client, _ = make_client(site)
    assert getro.job_urls(client, BOARD, "jobs.example.vc") == [pm]


def test_place_formatting():
    assert getro._place({"addressLocality": "Ireland", "addressCountry": "IE"}) == "Ireland"
    assert getro._place({"addressCountry": "IN"}) == "India"
    assert getro._place({"addressLocality": "Kochi", "addressCountry": "IN"}) == "Kochi, India"


# ---------- re-evaluation of irrelevant URLs ----------

def test_previously_irrelevant_url_that_is_now_relevant_is_fetched():
    # Seen as irrelevant under an older config, but "chief product officer" matches today.
    cpo, eng = job(1, "chief-product-officer"), job(2, "line-cook")
    site = _site_with([cpo, eng])
    client, _ = make_client(site, seen_urls={cpo[0]: 0, eng[0]: 0})
    out = getro.fetch(BOARD, "Example", client)
    assert page_fetches(site) == [cpo[0]] and [j.url for j in out] == [cpo[0]]
    assert drain(client.context["seen_new"]) == [(cpo[0], 1)]  # eng skipped silently, not re-recorded


# ---------- India-first ordering, affinity, per-board cap ----------

def _loc_page(city, country="IN"):
    return ('<script type="application/ld+json">{"@type":"JobPosting","title":"Head of Product",'
            '"hiringOrganization":{"name":"X"},"jobLocation":{"@type":"Place","address":'
            '{"addressLocality":"%s","addressCountry":"%s"}}}</script>' % (city, country))


def test_ordering_india_hint_then_affinity_then_lastmod_then_id():
    a = job(10, "head-of-product", org="us-co", lastmod="2026-12-20T10:00:00Z")      # known non-India org
    b = job(11, "head-of-product", org="new-co", lastmod="2026-12-01")               # unknown: 0.5
    c = job(12, "head-of-product-bengaluru", org="us-co", lastmod="2026-11-01")     # title hint: 1.0
    d = job(13, "head-of-product", org="acme-india-2", lastmod="2026-10-01")        # org hint: 1.0
    e = job(14, "head-of-product", org="desi-co", lastmod="2026-12-01")             # India-heavy org
    f = job(15, "head-of-product", org="new-co", lastmod="2026-12-01T00:00:00+00:00")  # tie with b; higher id
    site = _site_with([a, b, c, d, e, f])
    aff = {("jobs.example.vc", "us-co"): (0, 8), ("jobs.example.vc", "desi-co"): (5, 6)}
    client, _ = make_client(site, org_affinity=aff)
    getro.fetch(BOARD, "Example", client)
    assert page_fetches(site) == [c[0], d[0], e[0], f[0], b[0], a[0]]


def test_india_score_values():
    aff = {("h", "known"): (1, 2)}
    assert getro.india_score("acme-pune-3", "head of product", "h", aff) == 1.0
    assert getro.india_score("acme", "head of product new delhi", "h", aff) == 1.0
    assert getro.india_score("indiana-co", "head of product", "h", aff) == 0.5
    assert getro.india_score("known", "head of product", "h", aff) == 0.5
    assert getro.india_score("known", "head of product", "other", aff) == 0.5
    assert getro.india_score("x", "y", "h", {("h", "x"): (0, 3)}) == 0.2


def test_affinity_recorded_per_fetched_page():
    a, b = job(1, "head-of-product", org="in-co"), job(2, "head-of-product", org="us-co")
    site = _site_with([a, b])
    pages = {a[0]: _loc_page("Pune"), b[0]: _loc_page("Austin", "US")}
    orig = site.__call__

    def handler(request):
        u = str(request.url)
        if u in pages:
            site.requested.append(u)
            return httpx.Response(200, text=pages[u])
        return orig(request)

    base = httpx.Client(transport=httpx.MockTransport(handler))
    ctx = {"seen_new": queue.Queue(), "affinity_new": queue.Queue()}
    client = LimitedClient(base, FakeLimiter(), context=ctx)
    getro.fetch(BOARD, "Example", client)
    assert drain(ctx["affinity_new"]) == [("jobs.example.vc", "in-co", 1), ("jobs.example.vc", "us-co", 0)]


def test_per_board_cap_from_context():
    jobs_list = [job(i, "head-of-product") for i in range(1, 8)]
    site = _site_with(jobs_list)
    client, _ = make_client(site, getro_caps={BOARD: 2}, getro_cap=5)
    getro.fetch(BOARD, "Example", client)
    assert len(page_fetches(site)) == 2


# ---------- gone pages, redirects, robots status codes, foreign sitemaps ----------

@pytest.mark.parametrize("status", [404, 410])
def test_gone_page_recorded_seen_and_not_returned(status):
    a, b = job(1, "head-of-product"), job(2, "chief-of-staff")
    site = _site_with([a, b])
    orig = site.__call__

    def handler(request):
        if str(request.url) == a[0]:
            site.requested.append(a[0])
            return httpx.Response(status)
        return orig(request)

    base = httpx.Client(transport=httpx.MockTransport(handler))
    client = LimitedClient(base, FakeLimiter(), context={"seen_new": queue.Queue(), "getro_stats": {}})
    out = getro.fetch(BOARD, "Example", client)
    assert [j.url for j in out] == [b[0]]
    assert drain(client.context["seen_new"]) == [(a[0], 1), (b[0], 1)]
    assert client.context["getro_stats"]["Example"]["gone"] == 1


def test_redirect_to_forbidden_host_raises():
    def handler(request):
        u = str(request.url)
        if u == f"{BOARD}/robots.txt":
            return httpx.Response(200, text=ROBOTS_OK)
        if u == f"{BOARD}/sitemap.xml":
            return httpx.Response(302, headers={"Location": "https://api.getro.com/sitemap.xml"})
        return httpx.Response(200, text=urlset([]))

    base = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    client = LimitedClient(base, FakeLimiter(), context={})
    with pytest.raises(ValueError, match="api.getro.com"):
        getro.fetch(BOARD, "Example", client)


def test_job_page_redirect_to_forbidden_host_aborts_board():
    pm = job(1, "head-of-product")
    site = _site_with([pm])
    orig = site.__call__

    def handler(request):
        if str(request.url) == pm[0]:
            return httpx.Response(301, headers={"Location": "https://api.getro.com/v2/jobs/1"})
        if "api.getro.com" in str(request.url):
            return httpx.Response(200, text="{}")
        return orig(request)

    base = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    client = LimitedClient(base, FakeLimiter(), context={})
    with pytest.raises(ValueError, match="api.getro.com"):
        getro.fetch(BOARD, "Example", client)


@pytest.mark.parametrize("status", [401, 403])
def test_robots_auth_status_disallows_all(status):
    def handler(request):
        return httpx.Response(status)

    base = httpx.Client(transport=httpx.MockTransport(handler))
    client = LimitedClient(base, FakeLimiter(), context={})
    with pytest.raises(ValueError):
        getro.check_robots(client, BOARD, "jobs.example.vc")


def test_robots_404_allows():
    site = _site_with([job(1, "head-of-product")])
    del site.routes[f"{BOARD}/robots.txt"]
    client, _ = make_client(site)
    assert len(getro.fetch(BOARD, "Example", client)) == 1


def test_min_interval_set_before_robots_request():
    site = _site_with([job(1, "head-of-product")])
    client, lim = make_client(site)
    getro.fetch(BOARD, "Example", client)
    assert lim.events[0] == ("interval", "jobs.example.vc", 1.0)
    assert lim.events[1] == ("wait", f"{BOARD}/robots.txt")


def test_sitemap_files_on_other_host_ignored():
    pm = job(1, "head-of-product")
    site = Site({
        f"{BOARD}/robots.txt": ROBOTS_OK,
        f"{BOARD}/sitemap.xml": index(["sitemap_jobs1.xml"]).replace(
            "</sitemapindex>", "<sitemap><loc>https://evil.example/sitemap_jobs2.xml</loc></sitemap></sitemapindex>"),
        f"{BOARD}/sitemap_jobs1.xml": urlset([pm]),
        "https://evil.example/sitemap_jobs2.xml": urlset([("https://evil.example/companies/x/jobs/9-cto", "")]),
    })
    client, _ = make_client(site)
    assert getro.job_urls(client, BOARD, "jobs.example.vc") == [pm]
    assert "https://evil.example/sitemap_jobs2.xml" not in site.requested


# ---------- company name selection ----------

def _page(ld_name=None, next_name=None, next_slug="one-2-81d36358-b315-4251-81bc-9357c99890ad"):
    import json as _json
    parts = []
    if ld_name is not None:
        parts.append('<script type="application/ld+json">' + _json.dumps(
            {"@type": "JobPosting", "title": "Director, Payment Optimization", "description": "x",
             "hiringOrganization": {"name": ld_name},
             "jobLocation": {"address": {"addressLocality": "Folsom, CA, USA"}}}) + "</script>")
    if next_name is not None:
        nd = {"props": {"pageProps": {"initialState": {"jobs": {"currentJob": {
            "title": "Director, Payment Optimization", "status": "active",
            "organization": {"name": next_name, "slug": next_slug}, "locations": ["Folsom, CA, USA"]}}}}}}
        parts.append('<script id="__NEXT_DATA__" type="application/json">' + _json.dumps(nd) + "</script>")
    return "<html><head>" + "".join(parts) + "</head></html>"


ONE_URL = f"{BOARD}/companies/one-2-81d36358-b315-4251-81bc-9357c99890ad/jobs/101860695-director-payment-optimization"
CN = "上海有树文化传播有限公司（one·一个）"


def test_company_prefers_next_data_org_name():
    j = getro.parse_job_page(_page(ld_name="Old Name Inc", next_name="One Inc"), ONE_URL, "MassMutual Ventures")
    assert j.company == "One Inc"


def test_company_falls_back_to_jsonld_name():
    j = getro.parse_job_page(_page(ld_name="One Inc"), ONE_URL, "MassMutual Ventures")
    assert j.company == "One Inc"


def test_non_latin_company_name_uses_slug():
    j = getro.parse_job_page(_page(ld_name=CN, next_name=CN), ONE_URL, "MassMutual Ventures")
    assert j.company == "One"
    assert getro.pick_company_name([CN], "one-2-81d36358-b315-4251-81bc-9357c99890ad") == "One"


def test_pick_company_name_rules():
    assert getro.pick_company_name(["", None, "Truemeds"], "truemeds-india-2") == "Truemeds"
    assert getro.pick_company_name([], "truemeds-india-2") == "Truemeds India"
    assert getro.pick_company_name(["Société Générale"], "societe-generale") == "Société Générale"
    assert getro.pick_company_name(["株式会社"], "") == "株式会社"   # no usable slug: keep the name
