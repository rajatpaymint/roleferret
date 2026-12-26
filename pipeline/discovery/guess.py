"""Slug guesser: try plausible board slugs on the safe ATS list and accept a board only if it validates.

Validation is deliberately strict (a wrong board pollutes the feed with another company's jobs):
  - the company's domain in a job/apply URL or a job description is enough on its own;
  - otherwise independent corroboration is ALWAYS required: an India location (slug == label/full name) or the
    full multi-word name in a description; a board-name match or slug == label never substitutes for it;
  - with a board name (board_name, ignoring lever/ashby titles that merely repeat the slug) it must match the
    company; without one the slug itself must be the domain label (>= 5 chars) or the full company name.
An India location only counts when the slug is the domain label or the full company name, never a single
word lifted from a multi-word name ("pine" for Pine Labs).
"""
from __future__ import annotations

import html as htmllib
import re
import threading
from dataclasses import dataclass
from typing import Any, List, Optional, Set
from urllib.parse import urlsplit

import httpx

from pipeline.models import RawJob
from pipeline.sources.registry import FETCHERS

# Never workable (throttles) or teamtailor; SmartRecruiters only via site-scan detection.
SAFE_ORDER = ["greenhouse", "lever", "ashby", "keka", "zoho", "freshteam", "recruitee", "kula",
              "rippling", "breezy", "bamboohr"]
# Verified live (2026-12-24): lever and rippling 404 on a wrong-case slug; ashby serves any case and kula
# 308-redirects to the lowercase slug, so both are case-insensitive.
CASE_SENSITIVE = {"lever", "rippling"}
NEVER_GUESS = {"workable", "teamtailor", "smartrecruiters"}

_NAME_NOISE = re.compile(r"\b(pvt|ltd|private|limited|technologies|technology|labs|india|solutions|software|inc|corp)\b")
_LEGAL = re.compile(r"\b(pvt|ltd|private|limited|inc|corp|corporation|llp|llc|gmbh|plc)\b")
_PREFIX = ("get", "try", "use", "join")
_SUFFIX = ("hq", "app")
MIN_VARIANT = 4
MAX_VARIANTS = 6
# Words too common to identify a company on their own (as a first-word slug or a board-name token).
STOP_WORDS = {"open", "one", "pine", "metal", "loop", "pulse", "spark", "relay", "labs", "tech", "global",
              "digital", "smart", "data", "cloud", "money", "pay", "wealth", "capital", "ventures", "health",
              "care", "edu", "learn", "go", "get", "try", "app", "hq"}
_GENERIC = STOP_WORDS | {"pvt", "ltd", "private", "limited", "technologies", "technology", "india", "solutions",
                         "software", "inc", "corp", "corporation", "llp", "llc", "the", "and", "of", "co",
                         "company", "group", "systems", "services"}
_BOARD_NOISE = {"jobs", "job", "careers", "career", "at", "openings", "opening", "board", "hiring", "current",
                "positions", "join", "us", "work", "with", "page", "home", "the"}
# Slugs that read as ordinary English words identify no one on their own (see _is_generic_slug).
COMMON_WORDS = frozenset("""able about above account action active actual advance after again agent air all alpha alpine always amber anchor angle apex apple arc arch arrow art aspect atlas aura axis bake bank base basic beam bear beat bell best beta big bird bit black blank blaze blend bliss block blue bold bolt bond boost bound brand bridge bright brook build bull burst cabin cable calm camp canvas card cargo case cedar center chain chart check chief circle city civic clean clear click cliff clock close cloud coast code coin cold color comet common compass core craft crest crown crystal cube curve cycle daily dash dawn deep delta dream drift drive eagle earth easy edge ember energy epic equal essence even event ever extra fable fair falcon fast field fire first fleet flex flow focus force forge form fort forward fox frame fresh front fuel fusion gain garden gate gem giant glass globe gold grain grand graph green grid ground grow guide harbor hawk heart helix hero high hill hive home honey horizon hub hybrid ice idea image impact index ink iron island ivory jade jet joy jump key kind king kite lake land lane laser launch leaf lemon level light lime line link lion lotus lucid lunar magic main maple mark matrix meadow mesh metro mind mint mirror mobile mono moon motion mount nano native nest net next noble north nova ocean olive omni onyx orbit origin otter oval pace panda paper path peak pearl phase pilot pivot pixel plain planet plus point polar port power prime prism pure quest quick radar rapid raven reach real red reef ridge ring rise river rock root rose round route royal ruby safe sage sail salt sand scale scout sea seed sense shift shine shore sigma signal silver simple sky slate smart snap solar solid sound source space spear speed sphere spire spot spring square stack star steel stone storm stream stride strong studio summit sun swift table tango target team terra thread tide tiger titan token tower trace track trade trail tree trek tribe true trust tulip unity urban valley vault vector velvet venture verge vertex vibe view village vision vista vital wave west wild wind wing wise wolf wood work world yield zen zenith zero zone""".split())
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


class GuessTransportError(Exception):
    """Network/transport trouble (or rate limiting): the company should be retried later, not marked a miss."""


@dataclass
class GuessResult:
    ats: str
    slug: str
    jobs_seen: int
    method: str = "slug_guess"
    board_name: Optional[str] = None


def _domain_label(domain: str) -> str:
    d = (domain or "").lower().strip()
    d = re.sub(r"^[a-z]+://", "", d).split("/")[0]
    if d.startswith("www."):
        d = d[4:]
    return d.split(".")[0]


def _clean_domain(domain: str) -> str:
    d = re.sub(r"^[a-z]+://", "", (domain or "").lower().strip()).split("/")[0]
    return d[4:] if d.startswith("www.") else d


def _clean_name(name: str) -> str:
    n = re.sub(r"\(.*?\)", " ", (name or "").lower()).replace("&", " and ")
    n = _NAME_NOISE.sub(" ", n)
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def _full_tokens(name: str) -> List[str]:
    """Name tokens with only legal suffixes removed ("Pine Labs Pvt Ltd" -> [pine, labs])."""
    n = re.sub(r"\(.*?\)", " ", (name or "").lower()).replace("&", " and ")
    n = re.sub(r"[^a-z0-9]+", " ", n)
    n = _LEGAL.sub(" ", n)
    return [t for t in n.split() if t]


def _full_forms(name: str) -> Set[str]:
    toks = _full_tokens(name)
    if not toks:
        return set()
    return {"".join(toks), "-".join(toks)}


def name_variants(name: str, domain: str) -> List[str]:
    label = _domain_label(domain)
    cleaned = _clean_name(name)
    full = _full_tokens(name)
    stripped = label
    for p in _PREFIX:
        if stripped.startswith(p) and len(stripped) - len(p) >= MIN_VARIANT:
            stripped = stripped[len(p):]
            break
    for s in _SUFFIX:
        if stripped.endswith(s) and len(stripped) - len(s) >= MIN_VARIANT:
            stripped = stripped[: -len(s)]
            break
    # (candidate, kind): kind "name" = derived from the name, "label" = derived from the domain label
    cands = [(cleaned.replace(" ", ""), "name"), (cleaned.replace(" ", "-"), "name"), (stripped, "label")]
    if len(full) >= 2:
        cands += [("".join(full), "name"), ("-".join(full), "name"), (full[0], "first")]
    out: List[str] = [label] if len(label) >= 2 else []
    for c, kind in cands:
        c = c.strip("-")
        if len(c) < MIN_VARIANT or c in out or c in STOP_WORDS:
            continue
        # a single word lifted from a multi-word name is weak: only when long and not a common word
        if kind != "label" and len(full) >= 2 and c in full and len(c) < 5:
            continue
        if kind == "first" and len(c) < 5:
            continue
        out.append(c)
    return out[:MAX_VARIANTS]


def _norm_tokens(s: str) -> List[str]:
    return [t for t in _clean_name(s).split(" ") if t]


def _host_matches(url: str, domain: str) -> bool:
    host = (urlsplit(url or "").hostname or "").lower()
    d = _clean_domain(domain)
    return bool(d) and (host == d or host.endswith("." + d))


def _india_hit(location: str, terms: List[str]) -> bool:
    loc = (location or "").lower()
    return any(re.search(r"(?<![a-z])" + re.escape(t.lower()) + r"(?![a-z])", loc) for t in terms if t)


def _domain_in_text(text: str, domain: str) -> bool:
    d = _clean_domain(domain)
    if not d or "." not in d:
        return False
    return re.search(r"(?<![a-z0-9.-])" + re.escape(d) + r"(?![a-z0-9-])", (text or "").lower()) is not None


def _domain_hit(domain: str, jobs: List[RawJob]) -> bool:
    """The company's domain in a job/apply URL host or in a description: decisive on its own."""
    return any(_host_matches(j.url, domain) or _host_matches(j.apply_url, domain)
               or _domain_in_text(j.description, domain) for j in jobs)


def _name_in_descriptions(name: str, jobs: List[RawJob]) -> bool:
    toks = _full_tokens(name)
    if len(toks) < 2:  # a single word ("Slice") appears in unrelated text too often
        return False
    pat = re.compile(r"(?<![a-z0-9])" + r"[\s-]+".join(re.escape(t) for t in toks) + r"(?![a-z0-9])")
    return any(pat.search((j.description or "").lower()) for j in jobs)


def board_matches(board: str, name: str, domain: str) -> bool:
    """Board name's tokens overlap the company name's distinctive tokens, or equal the domain label/full name."""
    bt = [t for t in _full_tokens(htmllib.unescape(board or "")) if t not in _BOARD_NOISE]
    if not bt:
        return False
    compact = "".join(bt)
    label = _domain_label(domain)
    if compact == label or compact in _full_forms(name):
        return True
    want = {t for t in _full_tokens(name) if t not in _GENERIC and len(t) >= 3}
    have = {t for t in bt if t not in _GENERIC}
    return bool(want & have)


# ---------- board names ----------

_robots_lock = threading.Lock()
_default_robots: Any = None


def _robots_cache() -> Any:
    global _default_robots
    with _robots_lock:
        if _default_robots is None:
            from pipeline.discovery.sitescan import RobotsCache  # lazy: sitescan imports this module
            _default_robots = RobotsCache()
        return _default_robots


def _json(r: Any) -> Any:
    try:
        return r.json()
    except Exception:
        return None


def board_name(ats: str, slug: str, client: Any, robots: Any = None, data: Any = None) -> Optional[str]:
    """The board's own company name, or None when the ATS doesn't expose one (or the request fails).

    greenhouse: boards API "name"; recruitee/breezy: company name in the offers payload (`data` = the payload
    already fetched by the reader, else one GET); lever/ashby: <title> of the public board page, only when
    robots.txt allows it (via `robots`, a sitescan.RobotsCache; a shared one when omitted)."""
    try:
        if ats == "greenhouse":
            r = client.get("https://boards-api.greenhouse.io/v1/boards/%s" % slug, timeout=20)
            d = _json(r) if r.status_code == 200 else None
            name = d.get("name") if isinstance(d, dict) else None
            return str(name).strip() or None if name else None
        if ats == "recruitee":
            d = data
            if not isinstance(d, dict):
                r = client.get("https://%s.recruitee.com/api/offers/" % slug, timeout=20)
                d = _json(r) if r.status_code == 200 else None
            offers = d.get("offers") if isinstance(d, dict) else None
            if offers and isinstance(offers[0], dict) and offers[0].get("company_name"):
                return str(offers[0]["company_name"]).strip() or None
            return None
        if ats == "breezy":
            d = data
            if not isinstance(d, list):
                r = client.get("https://%s.breezy.hr/json" % slug, timeout=20)
                d = _json(r) if r.status_code == 200 else None
            if d and isinstance(d, list) and isinstance(d[0], dict):
                comp = d[0].get("company")
                name = comp.get("name") if isinstance(comp, dict) else None
                return str(name).strip() or None if name else None
            return None
        if ats in ("lever", "ashby"):
            url = ("https://jobs.lever.co/%s" if ats == "lever" else "https://jobs.ashbyhq.com/%s") % slug
            rc = robots if robots is not None else _robots_cache()
            if not rc.allowed(client, url):
                return None
            r = client.get(url, timeout=20, follow_redirects=False)
            if r.status_code != 200:
                return None
            m = TITLE_RE.search(r.text or "")
            title = re.sub(r"\s+", " ", htmllib.unescape(m.group(1))).strip() if m else ""
            return title or None
    except Exception:
        return None
    return None


# ---------- validation ----------

def _title_repeats_slug(ats: str, board: str, slug: str) -> bool:
    """Lever/ashby page titles are generated from the slug ("Confido Jobs"): after dropping generic words
    like jobs/careers/hiring/at, a title equal to the slug carries no independent information."""
    if ats not in ("lever", "ashby") or not slug:
        return False
    toks = [t for t in re.sub(r"[^a-z0-9]+", " ", htmllib.unescape(board or "").lower()).split() if t not in _BOARD_NOISE]
    return bool(toks) and ("".join(toks) == re.sub(r"[^a-z0-9]", "", slug) or "-".join(toks) == slug)


def _is_generic_slug(slug: str) -> bool:
    """A single dictionary-like word (<= 6 letters, no digits), an acronym (<= 5 letters) or a common English
    word: too ambiguous to identify a company without strong corroboration."""
    s = (slug or "").lower()
    if not s:
        return False
    if s.isalpha() and len(s) <= 6:
        return True
    return s in COMMON_WORDS


def _stem_in_descriptions(domain: str, jobs: List[RawJob]) -> bool:
    """The exact domain stem (>= 6 chars, e.g. "convin" for convin.ai) as a whole word in a description."""
    stem = _domain_label(domain)
    if len(stem) < 6:
        return False
    pat = re.compile(r"(?<![a-z0-9])" + re.escape(stem) + r"(?![a-z0-9])")
    return any(pat.search((j.description or "").lower()) for j in jobs)


def strong_corroboration(name: str, domain: str, jobs: List[RawJob]) -> bool:
    """Domain in a job/apply URL or description, or the full name (>= 2 tokens) / exact domain stem (>= 6
    chars) in a description. An India location is never enough."""
    return _domain_hit(domain, jobs) or _name_in_descriptions(name, jobs) or _stem_in_descriptions(domain, jobs)


def validate(name: str, domain: str, jobs: List[RawJob], india_terms: List[str], slug: str = "",
             board: Optional[str] = None, ats: str = "", client: Any = None, robots: Any = None,
             strict: bool = False) -> bool:
    """True when `jobs` (from board ats/slug) belong to the company. `board` is the board's own name; when it
    is None and `client` and `ats` are given, it is fetched with board_name (one request)."""
    if not jobs:
        return False
    if _domain_hit(domain, jobs):
        return True
    label = _domain_label(domain)
    s = (slug or "").lower()
    forms = _full_forms(name)
    slug_is_label = bool(s) and len(label) >= 5 and s == label
    slug_is_name = bool(s) and s in forms
    india = (bool(s) and (s == label or slug_is_name)) and any(_india_hit(j.location, india_terms) for j in jobs)
    corroborated = india or _name_in_descriptions(name, jobs)
    if board is None and client is not None and ats and slug:
        board = board_name(ats, slug, client, robots)
    if board is not None and _title_repeats_slug(ats, board, s):
        board = None  # "Confido Jobs" for slug confido says nothing the slug didn't: not a board-name match
    # generic slugs, and unrelated-looking candidates (strict), need strong corroboration, not just India
    if (strict or _is_generic_slug(s)) and not strong_corroboration(name, domain, jobs):
        return False
    # Corroboration is always required: a board-name match (or slug == label) alone is never enough.
    if not corroborated:
        return False
    if board is not None:
        return board_matches(board, name, domain)
    return slug_is_label or slug_is_name


class _Counting:
    def __init__(self, client: Any):
        self._c = client
        self.n = 0
        self.last: Any = None

    def _count(self, fn):
        def w(*a, **kw):
            self.n += 1
            r = fn(*a, **kw)
            self.last = r
            return r
        return w

    def last_json(self) -> Any:
        return _json(self.last) if self.last is not None and hasattr(self.last, "json") else None

    def __getattr__(self, name):
        attr = getattr(self._c, name)
        if name in ("get", "post", "head", "request", "stream"):
            return self._count(attr)
        return attr


def _attempts(variants: List[str], ats_order: List[str]) -> List[tuple]:
    out: List[tuple] = []
    seen = set()
    for v in variants:
        for a in ats_order:
            if (a, v) not in seen:
                seen.add((a, v))
                out.append((a, v))
        cap = v[:1].upper() + v[1:]
        for a in ats_order:
            if a in CASE_SENSITIVE and cap != v and (a, cap) not in seen:
                seen.add((a, cap))
                out.append((a, cap))
    return out


def guess(name: str, domain: str, client: Any, india_terms: List[str], ats_order: Optional[List[str]] = None,
          max_requests: int = 25, robots: Any = None) -> Optional[GuessResult]:
    """`robots` (a sitescan.RobotsCache) gates the lever/ashby board-name page fetch; a shared cache is used
    when omitted. Board-name requests count against max_requests."""
    order = [a for a in (SAFE_ORDER if ats_order is None else ats_order) if a not in NEVER_GUESS]
    counting = _Counting(client)
    used = 0
    for ats, slug in _attempts(name_variants(name, domain), order):
        fn = FETCHERS.get(ats)
        if fn is None:
            continue
        if used >= max_requests:
            break
        before = counting.n
        counting.last = None
        try:
            jobs = fn(slug, "", counting)
        except ValueError:
            jobs = []
        except httpx.HTTPStatusError as e:
            code = e.response.status_code
            if code == 429:
                raise GuessTransportError("%s/%s: HTTP 429" % (ats, slug))
            jobs = []
        except httpx.TransportError as e:
            raise GuessTransportError("%s/%s: %s: %s" % (ats, slug, type(e).__name__, e)) from e
        used += max(1, counting.n - before)
        if not jobs:
            continue
        board = None
        if not _domain_hit(domain, jobs) and used < max_requests:
            before = counting.n
            board = board_name(ats, slug, counting, robots, data=counting.last_json())
            used += counting.n - before
        if validate(name, domain, jobs, india_terms, slug=slug, board=board, ats=ats):
            return GuessResult(ats=ats, slug=slug, jobs_seen=len(jobs), board_name=board)
    return None
