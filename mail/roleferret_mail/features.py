"""Vocabulary features, job ids and regions, matching the RoleFerret pipeline.

VENDORED: this is a minimal copy of pipeline/features.py (vocab_hash, term_ids), pipeline/fetch.py
(canonical_url, job_id) and pipeline/relevance.py + pipeline/regions.py (is_india, the remote words), so
the helper installs on its own (`pipx install ./mail`) without the pipeline's dependencies. Keep it in
sync with those files; mail/tests/test_sync.py compares the two on sample inputs and checks that the
bundled vocab.json equals shared/vocab.json.
"""
from __future__ import annotations

import functools
import hashlib
import json
import re
from pathlib import Path
from typing import List, Optional, Pattern, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_HERE = Path(__file__).resolve().parent
# In a git checkout (pip install -e mail) the repo's shared/vocab.json is used, so it is always current;
# an installed copy uses the vocab.json bundled with the package.
_REPO_VOCAB = _HERE.parent.parent / "shared" / "vocab.json"
_BUNDLED_VOCAB = _HERE / "vocab.json"
PLURAL_MIN_LEN = 4


def vocab_path() -> Path:
    return _REPO_VOCAB if _REPO_VOCAB.is_file() else _BUNDLED_VOCAB


def load_vocab(path: Optional[Path] = None) -> List[str]:
    with open(path or vocab_path(), encoding="utf-8") as f:
        return list(json.load(f))


def vocab_hash(vocab: Sequence[str]) -> str:
    return hashlib.sha1(json.dumps(list(vocab), ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def _fold(s: Optional[str]) -> str:
    return (s or "").replace("’", "'").lower()


@functools.lru_cache(maxsize=4)
def _matchers(vocab: Tuple[str, ...]) -> Tuple[Tuple[int, str, Pattern], ...]:
    out = []
    for i, term in enumerate(vocab):
        t = _fold(term).strip()
        if t:
            plural = "s?" if len(t) >= PLURAL_MIN_LEN else ""
            out.append((i, t, re.compile(r"(?<![a-z0-9])" + re.escape(t) + plural + r"(?![a-z0-9])")))
    return tuple(out)


def term_ids(text: str, vocab: Sequence[str]) -> List[int]:
    """Sorted ids of the vocabulary terms found in text (case-insensitive, word-bounded)."""
    low = _fold(text)
    return [i for i, t, rx in _matchers(tuple(vocab)) if t in low and rx.search(low)]


# ---- ids (pipeline/fetch.py) ----

_DROP_PARAMS = re.compile(r"^(?:utm_.*|gh_src|ref|source|lever-source.*)$", re.I)


def canonical_url(url: str) -> str:
    """Lowercase scheme/host, no fragment, no tracking params, sorted query, no trailing slash."""
    p = urlsplit((url or "").strip())
    query = urlencode(sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                             if not _DROP_PARAMS.match(k)))
    path = p.path.rstrip("/") or "/"
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), path, query, ""))


def job_id(url: str) -> str:
    return hashlib.sha1(canonical_url(url).encode("utf-8")).hexdigest()[:12]


# ---- regions (pipeline/relevance.py, pipeline/regions.py) ----

INDIA_CITIES = (
    "bengaluru", "bangalore", "mumbai", "navi mumbai", "thane", "delhi", "new delhi", "ncr",
    "gurgaon", "gurugram", "noida", "greater noida", "faridabad", "ghaziabad", "pune", "hyderabad",
    "chennai", "bhopal", "kolkata", "ahmedabad", "kochi", "cochin", "jaipur",
    "chandigarh", "mohali", "indore", "coimbatore", "lucknow", "bhubaneswar", "thiruvananthapuram",
    "trivandrum", "mysuru", "mysore", "nagpur", "vadodara", "surat", "visakhapatnam", "vizag",
    "goa",
)
INDIA_STATES = (
    "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "gujarat", "haryana",
    "himachal pradesh", "jharkhand", "karnataka", "kerala", "madhya pradesh", "maharashtra", "manipur",
    "meghalaya", "mizoram", "nagaland", "odisha", "orissa", "punjab", "rajasthan", "sikkim", "tamil nadu",
    "telangana", "tripura", "uttar pradesh", "uttarakhand", "west bengal",
    "puducherry", "pondicherry", "jammu and kashmir", "jammu & kashmir", "ladakh", "lakshadweep",
    "andaman and nicobar", "dadra and nagar haveli", "daman and diu",
)
INDIA_TERMS = ("india",) + INDIA_CITIES + INDIA_STATES
_NOT_INDIA_RE = re.compile(r"\b(?:pakistan|japan)\b")
_IN_CODE_RE = re.compile(r"^(?:(?i:remote|anywhere)\s*[-,/|]?\s*)?\(?IN\)?(?:\s*[-,/|]?\s*\(?(?i:remote)\)?)?$")
REMOTE_RE = re.compile(r"\b(?:remote|anywhere|worldwide|global|distributed)\b", re.I)


@functools.lru_cache(maxsize=8)
def _any_re(keywords: Tuple[str, ...]) -> Optional[Pattern]:
    kws = [k.lower() for k in keywords if k]
    if not kws:
        return None
    return re.compile(r"\b(?:" + "|".join(re.escape(k) for k in kws) + r")s?\b")


def _any_hit(text: str, keywords: Sequence[str]) -> bool:
    rx = _any_re(tuple(keywords))
    return bool(rx and rx.search(text))


def is_india(location: str) -> bool:
    """True if the location names India, an Indian city/state, or is just the code IN."""
    raw = (location or "").strip()
    loc = raw.lower()
    if not loc:
        return False
    if _any_hit(loc, INDIA_TERMS):
        return _any_hit(loc, ("india",)) or not _NOT_INDIA_RE.search(loc)
    return any(_IN_CODE_RE.match(part.strip()) for part in re.split(r"[·;]", raw))


def region(location: str, remote: bool) -> Optional[str]:
    """'in' for India, 'rm' for remote, else None (an onsite role outside India)."""
    loc = (location or "").strip()
    if loc and is_india(loc):
        return "in"
    if remote or REMOTE_RE.search(loc):
        return "rm"
    return None
