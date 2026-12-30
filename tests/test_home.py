import json

from pipeline import home, logos

FAMILIES = {
    "families": [
        {"id": "engineering", "label": "Software Engineering", "title_terms": ["software engineer", "backend"],
         "exclude_terms": ["sales engineer"]},
        {"id": "data_ml", "label": "Data & ML", "title_terms": ["data engineer", "data scientist"]},
        {"id": "product", "label": "Product", "title_terms": ["product manager"], "exclude_terms": []},
        {"id": "sales_bd", "label": "Sales & BD", "title_terms": ["sales"]},
    ],
    "sectors": {"fintech": ["fintech", "payments"], "ai": ["ai"]},
}
COMPANY_ROWS = [
    {"name": "Fakeco Alpha", "domain": "alpha.example", "sources": "github_isjb_accel;wikidata_sparql"},
    {"name": "Fakeco Beta", "domain": "beta.example", "sources": "consider-api:careers.fakevc.example"},
    {"name": "Fakeco Gamma", "domain": "gamma.example", "sources": "yc_algolia;firm-portfolio-page"},
    {"name": "Fakeco Delta", "domain": "delta.example", "sources": "kaggle_funding_2015_2020"},
]
VC_ROWS = [{"name": "Small Fake VC", "url": "https://careers.fakevc.example"}]


def job(i, company, title="Software Engineer", location="Bengaluru", day="2026-12-20", remote=False,
        vc=False, desc=""):
    return {"id": f"j{i}", "title": title, "company": company, "location": location, "remote": remote,
            "url": f"https://jobs.example/{i}", "source_type": "vc_board" if vc else "company",
            "via": "via Sequoia" if vc else "", "region": "remote" if remote else "india",
            "first_seen": day, "description": desc}


def build(jobs):
    backers = home.backers_by_company(COMPANY_ROWS, VC_ROWS)
    domains = home.domains_by_company([], COMPANY_ROWS)
    return home.build_home(jobs, FAMILIES, backers, domains)


def sample():
    jobs = [job(i, "Fakeco Alpha", day=f"2026-12-{10 + i:02d}") for i in range(5)]  # Accel, 5 roles
    jobs += [job(10 + i, "Fakeco Beta") for i in range(6)]  # non-top-tier backer only
    jobs += [job(20 + i, "Fakeco Gamma", location="Pune") for i in range(2)]  # YC but only 2 roles
    jobs += [job(30, "Fakeco Epsilon", vc=True, location="Remote", day="2026-12-01")]  # live VC backer
    jobs += [job(31 + i, "Fakeco Epsilon", title="Data Scientist", vc=True, location="Gurugram",
                 day="2026-12-02") for i in range(2)]
    jobs += [job(40, "Fakeco Delta", title="Fintech Sales Lead", desc="<p>payments</p>")]
    return jobs


def test_backer_mapping():
    b = home.backers_by_company(COMPANY_ROWS, VC_ROWS)
    assert b["fakecoalpha"] == {"Accel"}
    assert b["fakecobeta"] == {"Small Fake VC"}
    assert b["fakecogamma"] == {"Y Combinator"}
    assert "fakecodelta" not in b
    assert home.source_backer("github_isjb_someone_new", {}) == "Someone New"


def test_eligibility_and_ranking():
    out = build(sample())
    names = [c["n"] for c in out["companies"]]
    # Alpha (Accel, 5) and Epsilon (Sequoia live, 3) qualify; Beta has no top-tier backer, Gamma too few roles
    assert names == ["Fakeco Alpha", "Fakeco Epsilon"]
    alpha = out["companies"][0]
    assert alpha == {"n": "Fakeco Alpha", "k": "fakeco-alpha", "dom": "alpha.example", "logo": None,
                     "b": ["Accel"], "roles": 5, "in": 5, "rm": 0}
    assert out["companies"][1]["b"] == ["Sequoia"] and out["companies"][1]["dom"] is None
    assert home.score(2, 0, 3) > home.score(1, 1, 3)


def test_family_classification():
    classify = home.make_classifier(FAMILIES["families"])
    assert classify("Senior Backend Engineers") == "engineering"
    assert classify("Sales Engineer") == "sales_bd"  # excluded from engineering
    assert classify("Data Engineer, Platform") == "data_ml"  # longest term wins over nothing else
    assert classify("Product Manager - Payments") == "product"
    assert classify("Office Assistant") is None


def test_places():
    assert home.place_ids({"l": "Gurugram, Haryana", "r": 0}) == ["all", "delhi_ncr"]
    assert home.place_ids({"l": "Bangalore / Mumbai", "r": 0}) == ["all", "bengaluru", "mumbai"]
    assert home.place_ids({"l": "Work from home", "r": 0}) == ["all", "remote"]
    assert home.place_ids({"l": "Berlin", "r": 1}) == ["all", "remote"]
    assert home.place_ids({"l": "Punekar Street", "r": 0}) == ["all"]


def test_picks_cap_per_company_and_counts():
    out = build(sample())
    picked = [out["jobs"][i] for i in out["picks"]["all|all"]]
    by_co = {}
    for r in picked:
        by_co[r["c"]] = by_co.get(r["c"], 0) + 1
    assert max(by_co.values()) <= 2
    # top companies first, newest first (Alpha is newer than Epsilon), then filled from backed companies (Beta, Gamma)
    assert [r["c"] for r in picked[:4]] == ["Fakeco Alpha"] * 2 + ["Fakeco Epsilon"] * 2
    assert picked[0]["d"] == "2026-12-14"
    assert "Fakeco Delta" not in by_co  # no backers at all
    assert len(picked) == 8
    assert out["counts"]["all|all"] == len(sample())
    assert out["counts"]["data_ml|delhi_ncr"] == 2
    assert out["counts"]["sales_bd|all"] == 1
    assert set(picked[0]) == {"i", "t", "c", "l", "r", "u", "d"}


def test_output_shape(tmp_path):
    out = build(sample())
    assert list(out) == ["generated_at", "totals", "tabs", "places", "companies", "jobs", "picks", "counts",
                         "cats"]
    assert out["totals"] == {"jobs": 17, "india": 17, "remote": 0, "vc_board": 3, "companies": 5}
    assert out["tabs"][0] == ["all", "All roles"]
    assert [t for t, _ in out["tabs"]] == ["all", "engineering", "data_ml", "product", "sales_bd"]
    assert [p for p, _ in out["places"]][-1] == "remote"
    assert set(out["picks"]) == set(out["counts"]) and len(out["picks"]) == 5 * 7
    assert out["cats"]["fintech"] == 1 and out["cats"]["vc"] == 3 and out["cats"]["remote"] == 1
    assert out["cats"]["consulting_advisory"] == 0 and "ai" in out["cats"]
    path = home.write_home(out, str(tmp_path))
    assert json.loads(path.read_text()) == out


def test_cli_no_logos(tmp_path):
    src = tmp_path / "jobs.jsonl"
    src.write_text("\n".join(json.dumps(j) for j in sample()))
    assert home.main(["--in", str(src), "--out-dir", str(tmp_path / "data"), "--no-logos"]) == 0
    assert not (tmp_path / "data" / "logos").exists()
    assert "companies" in json.loads((tmp_path / "data" / "home.json").read_text())


def test_logo_parsing_and_validation():
    html = ('<link rel="icon" href="/f16.png" sizes="16x16"><link rel="icon" href="/f64.png" sizes="64x64">'
            '<link rel="apple-touch-icon" href="https://cdn.example/touch.png">')
    assert logos.icon_candidates(html, "https://a.example/") == [
        "https://cdn.example/touch.png", "https://a.example/f64.png", "https://a.example/f16.png",
        "https://a.example/favicon.ico"]
    assert logos.validate("image/png", b"\x89PNG\r\n\x1a\n....") == "png"
    assert logos.validate("image/png", b"<html>") is None
    assert logos.validate("text/html", b"\x89PNG\r\n\x1a\n") is None
    assert logos.validate("image/svg+xml", b"<svg xmlns='x'><path/></svg>") == "svg"
    assert logos.validate("image/svg+xml", b"<svg onload='x()'></svg>") is None
