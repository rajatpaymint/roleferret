from __future__ import annotations

import httpx
import pytest

from pipeline.discovery import guess as g
from pipeline.models import RawJob

INDIA = ["india", "bengaluru", "bangalore", "mumbai", "delhi", "pune"]


def job(loc="", url="https://x.example/1", apply_url="", company=""):
    return RawJob(company=company, title="Eng", location=loc, url=url, source="t", apply_url=apply_url)


def test_variants_basic_and_unique():
    v = g.name_variants("Razorpay Software Pvt Ltd", "razorpay.com")
    assert v[0] == "razorpay"
    assert len(v) == len(set(v)) <= 5


def test_variants_forms():
    v = g.name_variants("Acme Data Labs", "getacme.io")
    assert v[0] == "getacme"
    assert "acme-data" in v and "acmedata" in v and "acme" in v


def test_variants_strip_www_and_hq():
    v = g.name_variants("Fooba", "www.foobahq.com")
    assert v[0] == "foobahq" and "fooba" in v
    # derived variants shorter than 4 chars are never produced
    assert "foo" not in g.name_variants("Foo", "www.foohq.com")


def test_variants_drop_common_first_word():
    v = g.name_variants("Pine Labs", "pinelabs.com")
    assert v[0] == "pinelabs" and "pine" not in v and "pine-labs" in v
    v = g.name_variants("Open Financial Technologies", "open.money")
    assert "open" == v[0]  # the label itself is always tried
    assert "open-financial" in v and all(len(x) >= 4 for x in v[1:])


def test_variants_first_word_kept_when_distinctive():
    v = g.name_variants("Razorpay Payments", "rzp.io")
    assert "razorpay" in v
    assert "acme" not in g.name_variants("Acme Widgets", "acmewidgets.com")  # 4 chars: too short


def test_validate_rejects_empty():
    assert not g.validate("Pine Labs", "pinelabs.com", [], INDIA)


def test_validate_rejects_unrelated():
    assert not g.validate("Pine Labs", "pinelabs.com", [job("San Francisco, CA")], INDIA, slug="pinelabs")


def test_validate_india_location_with_label_slug():
    assert g.validate("Pine Labs", "pinelabs.com", [job("Bengaluru, KA")], INDIA, slug="pinelabs")


def test_validate_india_location_needs_label_or_full_name_slug():
    # a single word lifted from the name never earns the India signal
    assert not g.validate("Pine Labs", "pinelabs.com", [job("Bengaluru, KA")], INDIA, slug="pine")
    assert not g.validate("Pine Labs", "pinelabs.com", [job("Bengaluru, KA")], INDIA)
    assert g.validate("Pine Labs", "plutus.com", [job("Bengaluru, KA")], INDIA, slug="pine-labs")


def test_validate_india_term_is_word_bounded():
    assert not g.validate("Xenon", "xenon.com", [job("Indianapolis, IN")], INDIA, slug="xenon")


def test_validate_accepts_domain_in_url():
    assert g.validate("Foo", "foo.com", [job("NYC", url="https://careers.foo.com/j/1")], INDIA)
    assert g.validate("Foo", "foo.com", [job("NYC", apply_url="https://foo.com/apply")], INDIA)


def test_validate_accepts_domain_in_description():
    j = job("NYC")
    j.description = "Learn more at www.foo.com or email jobs@foo.com"
    assert g.validate("Foo", "foo.com", [j], INDIA, slug="foobar", board="Something Else")
    j.description = "We integrate with notfoo.com"
    assert not g.validate("Foo", "foo.com", [j], INDIA, slug="foobar")


def test_validate_domain_not_substring_of_other_domain():
    assert not g.validate("Foo", "foo.com", [job("NYC", url="https://notfoo.com/1")], INDIA)


def test_validate_slug_match_needs_corroboration():
    assert g.validate("Razorpay", "razorpay.com", [job("Bengaluru")], INDIA, slug="razorpay")
    assert not g.validate("Razorpay", "razorpay.com", [job("")], INDIA, slug="razorpay")
    assert not g.validate("Scaler", "scaler.com", [job("New York")], INDIA, slug="scaler")
    assert not g.validate("Pine Labs", "pinelabs.com", [job("")], INDIA, slug="pine")


def test_validate_full_name_in_description_corroborates():
    j = job("Remote")
    j.description = "About us: Acme Robotics builds warehouse robots."
    assert g.validate("Acme Robotics Pvt Ltd", "acmerobotics.com", [j], INDIA, slug="acmerobotics")
    assert not g.validate("Acme Robotics", "acmerobotics.com", [job("Remote")], INDIA, slug="acmerobotics")


# ---- board-name signal ----

def test_board_matches():
    assert g.board_matches("Razorpay Software Private Limited", "Razorpay", "razorpay.com")
    assert g.board_matches("SigNoz Jobs", "SigNoz Inc", "signoz.io")
    assert g.board_matches("Pine Labs", "Pine Labs", "pinelabs.com")
    assert not g.board_matches("Pine", "Pine Labs", "pinelabs.com")
    assert not g.board_matches("Global Tech Solutions", "Zeta Global", "zeta.tech")
    assert g.board_matches("Zeta Global", "Zeta", "zeta.tech")  # name overlaps: other signals must decide
    assert not g.board_matches("Jobs", "Zeta", "zeta.tech")


def test_pine_labs_vs_greenhouse_pine_rejected():
    canada = [job("Toronto, Canada"), job("Vancouver, Canada")]
    assert not g.validate("Pine Labs", "pinelabs.com", canada, INDIA, slug="pine", board="Pine")
    blr = canada + [job("Bangalore, India")]
    assert not g.validate("Pine Labs", "pinelabs.com", blr, INDIA, slug="pine", board="Pine")
    assert not g.validate("Pine Labs", "pinelabs.com", blr, INDIA, slug="pine")


def test_zeta_vs_zetaglobal_rejected():
    us = [job("New York, NY"), job("Hyderabad, India")]
    assert not g.validate("Zeta", "zeta.tech", us, INDIA, slug="zetaglobal", board="Zeta Global")
    assert not g.validate("Zeta", "zeta.tech", us, INDIA, slug="zetaglobal")


def test_slice_vs_greenhouse_slice_rejected():
    mk = [job("Skopje, North Macedonia"), job("Remote - Europe")]
    assert not g.validate("Slice", "sliceit.com", mk, INDIA, slug="slice", board="Slice")
    assert not g.validate("Slice", "sliceit.com", mk, INDIA, slug="slice")


def test_real_positive_with_board_name():
    assert g.validate("Razorpay", "razorpay.com", [job("Bengaluru, India")], INDIA, slug="razorpay",
                      board="Razorpay Software Private Limited")
    # board name matches and slug == long label, but with no corroboration it is still rejected
    assert not g.validate("Razorpay", "razorpay.com", [job("Remote")], INDIA, slug="razorpay", board="Razorpay")
    assert g.validate("Razorpay", "razorpay.com", [job("Remote"), job("Pune")], INDIA, slug="razorpay",
                      board="Razorpay")
    # board name names someone else: rejected even with label slug and India jobs
    assert not g.validate("Razorpay", "razorpay.com", [job("Bengaluru")], INDIA, slug="razorpay",
                          board="Razor Pay Holdings LLC")


class R:
    def __init__(self, status=200, data=None, text=""):
        self.status_code = status
        self._d = data
        self.text = text
        self.content = text.encode()
        self.headers = {"content-type": "text/html"}
        self.url = ""

    def json(self):
        if self._d is None:
            raise ValueError("no json")
        return self._d


class HTTP:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.headers = {"User-Agent": "RoleFerret/0.1"}

    def get(self, url, **kw):
        self.calls.append(url)
        r = self.routes.get(url)
        return r if r is not None else R(404)


def test_board_name_greenhouse():
    h = HTTP({"https://boards-api.greenhouse.io/v1/boards/pine": R(200, {"name": "Pine", "content": ""})})
    assert g.board_name("greenhouse", "pine", h) == "Pine"
    assert g.board_name("greenhouse", "nope", h) is None


def test_board_name_recruitee_and_breezy_from_data():
    assert g.board_name("recruitee", "x", None, data={"offers": [{"company_name": "Acme BV"}]}) == "Acme BV"
    assert g.board_name("breezy", "x", None, data=[{"company": {"name": "Acme Inc"}}]) == "Acme Inc"
    assert g.board_name("keka", "x", HTTP({})) is None


def test_board_name_lever_respects_robots():
    from pipeline.discovery.sitescan import RobotsCache
    page = R(200, text="<html><head><title>Acme</title></head></html>")
    h = HTTP({"https://jobs.lever.co/robots.txt": R(200, text="User-agent: *\nDisallow: /\n"),
              "https://jobs.lever.co/acme": page})
    assert g.board_name("lever", "acme", h, RobotsCache()) is None
    assert "https://jobs.lever.co/acme" not in h.calls
    h = HTTP({"https://jobs.ashbyhq.com/robots.txt": R(200, text="User-agent: *\nDisallow: /api/\n"),
              "https://jobs.ashbyhq.com/acme": R(200, text="<title>Acme Jobs</title>")})
    assert g.board_name("ashby", "acme", h, RobotsCache()) == "Acme Jobs"


def test_validate_fetches_board_name_when_client_given():
    h = HTTP({"https://boards-api.greenhouse.io/v1/boards/slice": R(200, {"name": "Slice"})})
    mk = [job("Skopje, North Macedonia")]
    assert not g.validate("Slice", "sliceit.com", mk, INDIA, slug="slice", ats="greenhouse", client=h)
    assert h.calls == ["https://boards-api.greenhouse.io/v1/boards/slice"]


def test_case_sensitivity_sets():
    assert g.CASE_SENSITIVE == {"lever", "rippling"}


def fake(table, calls):
    def mk(ats):
        def f(token, company, client):
            calls.append((ats, token))
            r = table.get((ats, token))
            if r is None:
                raise ValueError("nf")
            if isinstance(r, Exception):
                raise r
            return r
        return f
    return mk


@pytest.fixture
def calls(monkeypatch):
    c = []
    monkeypatch.setattr(g, "FETCHERS", {})
    c_ = c
    return c_


def install(monkeypatch, table, calls, atses=None):
    mk = fake(table, calls)
    atses = atses or sorted({a for a, _ in table} | set(g.SAFE_ORDER) | {"workable", "smartrecruiters", "teamtailor"})
    monkeypatch.setattr(g, "FETCHERS", {a: mk(a) for a in atses})


def test_safe_order_excludes_forbidden():
    assert g.SAFE_ORDER[:3] == ["greenhouse", "lever", "ashby"]
    assert "workable" not in g.SAFE_ORDER and "smartrecruiters" not in g.SAFE_ORDER
    assert "teamtailor" not in g.SAFE_ORDER


def test_guess_finds_and_stops(monkeypatch, calls):
    install(monkeypatch, {("lever", "razorpay"): [job("Bengaluru")], ("ashby", "razorpay"): [job("Bengaluru")]}, calls)
    r = g.guess("Razorpay", "razorpay.com", object(), INDIA)
    assert (r.ats, r.slug, r.jobs_seen, r.method) == ("lever", "razorpay", 1, "slug_guess")
    assert ("ashby", "razorpay") not in calls


def test_guess_skips_invalid_board_and_continues(monkeypatch, calls):
    install(monkeypatch, {("greenhouse", "pine"): [job("San Francisco")], ("lever", "pinelabs"): [job("Pune")]}, calls)
    r = g.guess("Pine Labs", "pinelabs.com", object(), INDIA)
    assert (r.ats, r.slug) == ("lever", "pinelabs")


def test_guess_never_workable_or_smartrecruiters(monkeypatch, calls):
    install(monkeypatch, {("workable", "foo"): [job("Pune")], ("smartrecruiters", "foo"): [job("Pune")]}, calls)
    assert g.guess("Foo", "foo.com", object(), INDIA, ats_order=["workable", "smartrecruiters", "greenhouse"]) is None
    assert not any(a in ("workable", "smartrecruiters") for a, _ in calls)


def test_guess_budget(monkeypatch, calls):
    install(monkeypatch, {}, calls)
    assert g.guess("Some Long Name Inc", "somelongname.com", object(), INDIA, max_requests=7) is None
    assert len(calls) <= 7


def test_guess_default_budget_25(monkeypatch, calls):
    install(monkeypatch, {}, calls)
    g.guess("Some Long Name Inc", "somelongname.com", object(), INDIA)
    assert len(calls) <= 25


def test_guess_case_variant_for_lever(monkeypatch, calls):
    install(monkeypatch, {("lever", "Sprinto"): [job("Pune")]}, calls)
    r = g.guess("Sprinto", "sprinto.com", object(), INDIA)
    assert (r.ats, r.slug) == ("lever", "Sprinto")
    assert ("greenhouse", "Sprinto") not in calls


def test_guess_transport_error_raises(monkeypatch, calls):
    install(monkeypatch, {("greenhouse", "foo"): httpx.ConnectError("boom")}, calls)
    with pytest.raises(g.GuessTransportError):
        g.guess("Foo", "foo.com", object(), INDIA)


def test_guess_http_404_is_miss(monkeypatch, calls):
    req = httpx.Request("GET", "https://x")
    err = httpx.HTTPStatusError("nf", request=req, response=httpx.Response(404, request=req))
    install(monkeypatch, {("greenhouse", "foobarbaz"): err, ("lever", "foobarbaz"): [job("Pune")]}, calls)
    assert g.guess("Foobarbaz", "foobarbaz.com", object(), INDIA).ats == "lever"


def test_guess_429_is_retryable_error(monkeypatch, calls):
    req = httpx.Request("GET", "https://x")
    err = httpx.HTTPStatusError("rl", request=req, response=httpx.Response(429, request=req))
    install(monkeypatch, {("greenhouse", "foo"): err}, calls)
    with pytest.raises(g.GuessTransportError):
        g.guess("Foo", "foo.com", object(), INDIA)


def test_guess_board_name_counts_against_budget_and_rejects(monkeypatch, calls):
    install(monkeypatch, {("greenhouse", "slice"): [job("Skopje, North Macedonia")]}, calls)
    h = HTTP({"https://boards-api.greenhouse.io/v1/boards/slice": R(200, {"name": "Slice"})})
    assert g.guess("Slice", "sliceit.com", h, INDIA, ats_order=["greenhouse"], max_requests=3) is None
    assert calls == [("greenhouse", "sliceit"), ("greenhouse", "slice")]
    assert h.calls == ["https://boards-api.greenhouse.io/v1/boards/slice"]  # counted: 3 of 3
    calls.clear()
    h.calls.clear()
    assert g.guess("Slice", "sliceit.com", h, INDIA, ats_order=["greenhouse"], max_requests=2) is None
    assert h.calls == []  # budget exhausted: no board-name fetch, strict fallback rejects


def test_guess_accepts_with_matching_board_name(monkeypatch, calls):
    install(monkeypatch, {("greenhouse", "razorpay"): [job("Remote"), job("Bengaluru, India")]}, calls)
    h = HTTP({"https://boards-api.greenhouse.io/v1/boards/razorpay": R(200, {"name": "Razorpay"})})
    r = g.guess("Razorpay", "razorpay.com", h, INDIA, ats_order=["greenhouse"])
    assert (r.ats, r.slug) == ("greenhouse", "razorpay")


def test_confido_regression_rejected():
    # confido.health vs ashby/confido: title repeats the slug, NYC jobs, no domain mention
    jobs = [job("New York, NY"), job("Remote - US")]
    assert not g.validate("Confido Health", "confido.health", jobs, INDIA, slug="confido",
                          board="Confido Jobs", ats="ashby")


def test_rivia_regression_rejected():
    j = job("Zurich, Switzerland")
    j.description = "Learn more at https://rivia.com/about"
    assert not g.validate("Riviatech", "riviatech.ai", [j, job("Zurich")], INDIA, slug="rivia", board="Rivia Jobs",
                          ats="ashby")


def test_slug_repeating_title_is_not_a_board_name_match():
    # with India corroboration the slug==label fallback still accepts, but only through the slug rule
    assert g.validate("Riviatech", "riviatech.ai", [job("Pune")], INDIA, slug="riviatech", board="Riviatech Jobs", ats="lever")
    assert not g.validate("Riviatech", "riviatech.ai", [job("Pune")], INDIA, slug="rivia", board="Other Co", ats="lever")
    assert g._title_repeats_slug("ashby", "Careers at Rivia", "rivia")
    assert not g._title_repeats_slug("greenhouse", "Rivia", "rivia")


def test_board_name_alone_never_accepts():
    assert not g.validate("Razorpay", "razorpay.com", [job("Remote")], INDIA, slug="razorpay", board="Razorpay")


# ---------- generic-slug regressions (audit false positives) ----------

def _jd(loc, desc="", url="https://boards.example/j/1"):
    return RawJob(company="", title="Eng", location=loc, url=url, source="t", description=desc)


def test_generic_slug_helper():
    for s in ("fold", "sumeru", "cclim", "ccl", "open", "horizon"):
        assert g._is_generic_slug(s)
    for s in ("zetwerk", "truefoundry", "razorpay", "web3labs", "pine-labs"):
        assert not g._is_generic_slug(s)


def test_fold_money_vs_fold_health_rejected():
    jobs = [_jd("Pune, India", "Fold Health builds clinical AI for hospitals.")]
    assert not g.validate("Fold", "fold.money", jobs, INDIA, slug="fold", board="Fold", ats="zoho")
    assert not g.validate("Fold", "fold.money", jobs, INDIA, slug="fold")


def test_cclgroup_vs_cclim_rejected():
    jobs = [_jd("Vancouver, Canada"), _jd("Toronto, Canada", "CCLIM serves lenders.")]
    assert not g.validate("CCL Group", "cclgroup.com", jobs, INDIA, slug="cclim", board="CCLIM", ats="greenhouse")


def test_sumchattering_vs_sumeru_rejected():
    jobs = [_jd("Bengaluru, India", "Sumeru builds payroll software.")]
    assert not g.validate("Sum Chattering", "sumchattering.com", jobs, INDIA, slug="sumeru", ats="keka")


def test_generic_slug_accepted_with_strong_corroboration():
    # exact domain stem (>= 6 chars) in a description
    jobs = [_jd("Gurugram, India", "About Convin: we build conversation AI.")]
    assert g.validate("Convin", "convin.ai", jobs, INDIA, slug="convin", board="Convin", ats="keka")
    # domain in an apply URL
    assert g.validate("Fold", "fold.money", [_jd("Remote", url="https://careers.fold.money/j/1")], INDIA,
                      slug="fold")
    # full multi-word name in a description
    assert g.validate("Sum Chattering", "sumchattering.com", [_jd("Remote", "Join Sum Chattering today")], INDIA,
                      slug="sumeru", board="Sum Chattering", ats="keka")


def test_generic_slug_india_alone_not_enough_but_non_generic_is():
    assert not g.validate("Convin", "convin.ai", [_jd("Pune")], INDIA, slug="convin", board="Convin", ats="keka")
    assert g.validate("Zetwerk", "zetwerk.com", [_jd("Bengaluru")], INDIA, slug="zetwerk", board="Zetwerk",
                      ats="freshteam")


def test_strict_candidate_needs_strong_corroboration():
    jobs = [_jd("Pune")]
    assert g.validate("Acme Systems", "acmesys.com", jobs, INDIA, slug="acmesystems", board="Acme Systems")
    assert not g.validate("Acme Systems", "acmesys.com", jobs, INDIA, slug="acmesystems", board="Acme Systems",
                          strict=True)
    assert g.validate("Acme Systems", "acmesys.com", [_jd("Pune", "About Acme Systems")], INDIA,
                      slug="acmesystems", board="Acme Systems", strict=True)
