"""Compact per-job scoring features (spec §3.3): the browser scores these, full descriptions are not shipped.

Record: {i: id, t: title, c: company, l: location, r: 1|0 remote, u: url, s: 'v'|'c', v: via|null,
g: 'in'|'rm', f: [vocab term ids], x: snippet (<=160 chars), d: first_seen YYYY-MM-DD}
"""
from __future__ import annotations

import functools
import hashlib
import html
import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Pattern, Sequence, Tuple

VOCAB_PATH = Path(__file__).resolve().parent.parent / "shared" / "vocab.json"
SNIPPET_LEN = 160
MAX_SCAN = 20000
REGION_CODES = {"india": "in", "remote": "rm"}
PLURAL_MIN_LEN = 4  # shorter terms get no optional plural "s"


def load_vocab(path: Optional[Path] = None) -> List[str]:
    with open(path or VOCAB_PATH, encoding="utf-8") as f:
        return list(json.load(f))


def vocab_hash(vocab: Sequence[str]) -> str:
    return hashlib.sha1(json.dumps(list(vocab), ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def strip_html(s: Optional[str]) -> str:
    """Unescape, drop tags, unescape again (some ATSs double-escape), collapse whitespace."""
    text = html.unescape(s or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


@functools.lru_cache(maxsize=4)
def _matchers(vocab: Tuple[str, ...]) -> Tuple[Tuple[int, str, Pattern], ...]:
    """(term id, lowercase term, word-bounded pattern) per term. Bounds are "not a letter or digit" so
    terms with punctuation (c++, node.js, p&l) match too; an optional plural s is allowed, except for terms
    of PLURAL_MIN_LEN - 1 characters or fewer (so "mis" does not match "miss")."""
    out = []
    for i, term in enumerate(vocab):
        t = _fold(term).strip()
        if t:
            plural = "s?" if len(t) >= PLURAL_MIN_LEN else ""
            out.append((i, t, re.compile(r"(?<![a-z0-9])" + re.escape(t) + plural + r"(?![a-z0-9])")))
    return tuple(out)


def _fold(s: Optional[str]) -> str:
    """Lowercase, with the curly apostrophe turned into a straight one ("founder’s" == "founder's")."""
    return (s or "").replace("\u2019", "'").lower()


def term_ids(text: str, vocab: Sequence[str]) -> List[int]:
    """Sorted ids of the vocabulary terms found in text (case-insensitive, word-bounded)."""
    low = _fold(text)
    return [i for i, t, rx in _matchers(tuple(vocab)) if t in low and rx.search(low)]


def extract(job: Dict[str, Any], vocab: Sequence[str]) -> Dict[str, Any]:
    """The compact record for one normalised job dict from pipeline.fetch."""
    desc = strip_html((job.get("description") or "")[:MAX_SCAN])
    title = job.get("title") or ""
    vc = job.get("source_type") == "vc_board"
    return {
        "i": job["id"],
        "t": title,
        "c": job.get("company") or "",
        "l": job.get("location") or "",
        "r": 1 if job.get("remote") else 0,
        "u": job.get("url") or "",
        "s": "v" if vc else "c",
        "v": (job.get("via") or None) if vc else None,
        "g": REGION_CODES.get(job.get("region") or "", "rm"),
        "f": term_ids(title + " \n " + desc, vocab),
        "x": desc[:SNIPPET_LEN].rstrip(),
        "d": job.get("first_seen") or date.today().isoformat(),
    }
