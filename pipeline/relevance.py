"""Cheap title-only relevance prefilter, used by readers that must choose which pages to fetch (Getro).

RoleFerret does not score in Python (the browser does). A title is relevant when it contains any title
term of any role family in shared/families.json, or a generic leadership/startup word (head, lead,
manager, director, founder, chief, vp). Matching is word-bounded with an optional plural "s", on text
with punctuation turned into spaces, so a URL slug ("founder-s-office") matches the same terms as the
real title ("Founder's Office").
"""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

SHARED = Path(__file__).resolve().parent.parent / "shared"
FAMILIES_PATH = SHARED / "families.json"
GENERIC_TITLE_TERMS = ("head", "lead", "manager", "director", "founder", "chief", "vp")

# Indian cities, states and "India", for location checks (Getro affinity, region filter). Matched
# lowercase and word-bounded (see any_hit). "India (Remote)" etc. match through "india".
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
    # union territories (Delhi and Chandigarh are listed with the cities)
    "puducherry", "pondicherry", "jammu and kashmir", "jammu & kashmir", "ladakh", "lakshadweep",
    "andaman and nicobar", "dadra and nagar haveli", "daman and diu",
)
INDIA_TERMS = ("india",) + INDIA_CITIES + INDIA_STATES
# Place names shared with another country (Punjab and Hyderabad in Pakistan, Kochi in Japan): a location
# naming one of these countries is not India unless it also says "India". Old names that are also US
# towns (Madras OR, Bombay NY, Calcutta OH, Baroda MI) are left out.
_NOT_INDIA_RE = re.compile(r"\b(?:pakistan|japan)\b")
# The ISO code "IN" is accepted (case-sensitive) only on its own or with remote words: "IN", "Remote, IN",
# "IN (Remote)", "Remote - IN". "<City>, IN" is rejected on purpose: it is the US form for Indiana
# ("Indianapolis, IN"), and an Indian city before ", IN" already matches by name.
_IN_CODE_RE = re.compile(r"^(?:(?i:remote|anywhere)\s*[-,/|]?\s*)?\(?IN\)?(?:\s*[-,/|]?\s*\(?(?i:remote)\)?)?$")


@functools.lru_cache(maxsize=256)
def _any_re(keywords: Tuple[str, ...]) -> Optional["re.Pattern"]:
    """One word-bounded alternation (optional plural s) for a keyword list; None for an empty list."""
    kws = [k.lower() for k in keywords if k]
    if not kws:
        return None
    return re.compile(r"\b(?:" + "|".join(re.escape(k) for k in kws) + r")s?\b")


def any_hit(text: str, keywords: Sequence[str]) -> bool:
    """True if any keyword occurs word-bounded in the (already lowercased) text."""
    rx = _any_re(tuple(keywords))
    return bool(rx and rx.search(text))


def norm(s: str) -> str:
    """Lowercase and turn punctuation into spaces."""
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def load_families(path: Optional[Path] = None) -> dict:
    with open(path or FAMILIES_PATH, encoding="utf-8") as f:
        return json.load(f)


@functools.lru_cache(maxsize=1)
def _title_re() -> Optional["re.Pattern"]:
    data = load_families()
    terms: List[str] = list(data.get("generic_title_terms") or GENERIC_TITLE_TERMS)
    for fam in data.get("families", []):
        terms.extend(fam.get("title_terms") or [])
    normed = sorted({n for n in (norm(t) for t in terms) if n}, key=len, reverse=True)
    return _any_re(tuple(normed))


def title_relevant(title: str) -> bool:
    """True if the normalised title contains any role-family title term or a generic leadership term."""
    t = norm(title)
    rx = _title_re()
    return bool(t and rx and rx.search(t))


def is_india(location: str, india_terms: Sequence[str] = INDIA_TERMS) -> bool:
    """True if the location names India, an Indian city/state, or is just the code IN (see _IN_CODE_RE)."""
    raw = (location or "").strip()
    loc = raw.lower()
    if not loc:
        return False
    if any_hit(loc, india_terms):
        return any_hit(loc, ("india",)) or not _NOT_INDIA_RE.search(loc)
    return any(_IN_CODE_RE.match(part.strip()) for part in re.split(r"[·;]", raw))
