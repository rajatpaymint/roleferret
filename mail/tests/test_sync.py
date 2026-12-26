"""The vendored helpers in roleferret_mail/features.py must match the pipeline they copy."""
import json
import sys
from pathlib import Path

import pytest

from roleferret_mail import features

REPO = Path(__file__).resolve().parents[2]


def test_bundled_vocab_matches_shared():
    shared = REPO / "shared" / "vocab.json"
    if not shared.exists():
        pytest.skip("not in a RoleFerret checkout")
    bundled = Path(features.__file__).parent / "vocab.json"
    assert json.loads(bundled.read_text("utf-8")) == json.loads(shared.read_text("utf-8")), \
        "copy shared/vocab.json to mail/roleferret_mail/vocab.json"


def test_vendored_logic_matches_pipeline():
    sys.path.insert(0, str(REPO))
    try:
        pf = pytest.importorskip("pipeline.features")
        rel = pytest.importorskip("pipeline.relevance")
    finally:
        sys.path.remove(str(REPO))
    vocab = pf.load_vocab()
    assert features.vocab_hash(vocab) == pf.vocab_hash(vocab)
    for text in ["Senior Product Manager, Payments", "Head of Growth (B2B SaaS, P&L)", "Founder’s Office – Strategy",
                 "Data Engineer: Python, SQL, Airflow"]:
        assert features.term_ids(text, vocab) == pf.term_ids(text, vocab)
    for loc in ["Bengaluru, Karnataka, India", "Remote, IN", "Indianapolis, IN", "Hyderabad, Pakistan", "London", "Pune"]:
        assert features.is_india(loc) == rel.is_india(loc), loc
    src = (REPO / "pipeline" / "fetch.py").read_text("utf-8")
    assert features._DROP_PARAMS.pattern in src  # canonical_url drops the same tracking params
