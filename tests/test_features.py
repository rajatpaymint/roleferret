import json

from pipeline import features

VOCAB = ["b2b saas", "c++", "fintech", "p&l", "p&l ownership", "python", "saas", "sql"]


def job(**kw):
    base = {"id": "a1b2c3d4e5f6", "title": "Senior Backend Engineer", "company": "Acme Pay",
            "location": "Bengaluru", "remote": False,
            "url": "https://job-boards.greenhouse.io/acmepay/jobs/4321987",
            "source_type": "company", "via": "", "region": "india", "first_seen": "2026-12-25",
            "description": ""}
    base.update(kw)
    return base


def test_term_ids_word_bounded_and_case_insensitive():
    text = "We are a FinTech building B2B SaaS. Python, SQLite and C++; you own the P&L."
    ids = features.term_ids(text, VOCAB)
    assert [VOCAB[i] for i in ids] == ["b2b saas", "c++", "fintech", "p&l", "python", "saas"]
    assert "sql" not in [VOCAB[i] for i in ids]  # "SQLite" is not "sql"


def test_extract_uses_title_and_description_html():
    rec = features.extract(job(title="Python Developer", description="<p>Our <b>fintech</b> platform</p>"), VOCAB)
    assert [VOCAB[i] for i in rec["f"]] == ["fintech", "python"]
    assert rec["x"] == "Our fintech platform"
    assert rec["s"] == "c" and rec["v"] is None and rec["g"] == "in" and rec["r"] == 0


def test_vc_board_and_remote_fields():
    rec = features.extract(job(source_type="vc_board", via="Accel", region="remote", remote=True), VOCAB)
    assert (rec["s"], rec["v"], rec["g"], rec["r"]) == ("v", "Accel", "rm", 1)


def test_snippet_cap_and_whitespace():
    rec = features.extract(job(description="<div>word\n\n   </div>" + "lorem ipsum " * 100), VOCAB)
    assert len(rec["x"]) <= 160
    assert "  " not in rec["x"] and "<" not in rec["x"]
    assert rec["x"].startswith("word lorem ipsum")


def test_typical_record_size():
    desc = ("<p>Acme Pay is a fintech company building B2B SaaS payments infrastructure for Indian "
            "merchants. You will design Python services, own SQL data models and mentor engineers.</p>" * 20)
    rec = features.extract(job(description=desc), features.load_vocab())
    size = len(json.dumps(rec, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    assert size <= 400, size
