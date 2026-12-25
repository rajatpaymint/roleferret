"""Map a job/apply URL to (ats, slug) for every ATS with a reader. Pure; no network."""
from __future__ import annotations

import re
from typing import Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

# Path-based slugs on lever, ashby, kula, rippling and smartrecruiters are case-sensitive
# (api.lever.co/v0/postings/Sprinto works, /sprinto 404s), so they keep their case.
# DNS-label slugs (subdomains) and greenhouse board tokens are lowercased.
_LOCALE_RE = re.compile(r"^[a-z]{2}(-[A-Z]{2})?$")
RESERVED = {"www", "app", "api", "careers", "jobs", "help", "apply", "support", "static", "cdn", "mail", "blog"}
_BAD_SEGMENTS = {"", "embed", "api", "v1", "v0", "j", "jobs", "careers", "company", "oneclick-ui", "posting-api",
                 "job-board", "board", "postings", "platform"}


def _segments(path: str) -> list:
    return [unquote(s) for s in path.split("/") if s]


def _first(segs: list, skip=_BAD_SEGMENTS) -> Optional[str]:
    return segs[0] if segs and segs[0].lower() not in skip else None


def _sub(host: str, suffix: str) -> Optional[str]:
    """The single label in front of `suffix` (e.g. 'acme' for acme.keka.com), None if reserved or nested."""
    if not host.endswith("." + suffix):
        return None
    label = host[: -(len(suffix) + 1)]
    if not label or "." in label or label in RESERVED:
        return None
    return label


def _greenhouse(host: str, segs: list, query: dict) -> Optional[str]:
    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io", "job-boards.eu.greenhouse.io",
                "boards.eu.greenhouse.io"):
        if segs and segs[0] == "embed":
            vals = query.get("for") or []
            return vals[0] if vals else None
        return _first(segs)
    if host in ("boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"):
        if len(segs) >= 3 and segs[0] == "v1" and segs[1] == "boards":
            return segs[2]
    return None


def detect(url: str) -> Optional[Tuple[str, str]]:
    """(ats, slug) for a URL on a supported ATS, else None (linkedin, darwinbox, workday, unknown hosts)."""
    if not url or not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if not host:
        return None
    segs = _segments(parts.path)
    query = parse_qs(parts.query)

    slug = _greenhouse(host, segs, query)
    if slug:
        return "greenhouse", slug.lower()
    if host.endswith(".greenhouse.io"):
        return None
    if "gh_jid" in query and query.get("for"):  # company-site URL that names its board
        return "greenhouse", query["for"][0].lower()

    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        s = _first(segs)
        return ("lever", s) if s else None
    if host == "api.lever.co" or host == "api.eu.lever.co":
        if len(segs) >= 3 and segs[:2] == ["v0", "postings"]:
            return "lever", segs[2]
        return None
    if host == "jobs.ashbyhq.com":
        s = _first(segs)
        return ("ashby", s) if s else None
    if host == "api.ashbyhq.com":
        if len(segs) >= 3 and segs[:2] == ["posting-api", "job-board"]:
            return "ashby", segs[2]
        return None
    if host == "apply.workable.com":
        s = _first(segs)
        return ("workable", s.lower()) if s else None
    s = _sub(host, "workable.com")
    if s:
        return "workable", s.lower()
    if host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com"):
        if segs[:2] == ["oneclick-ui", "company"] and len(segs) >= 3:
            return "smartrecruiters", segs[2]
        s = _first(segs)
        return ("smartrecruiters", s) if s else None
    s = _sub(host, "recruitee.com")
    if s:
        return "recruitee", s.lower()
    s = _sub(host, "keka.com")
    if s:
        return "keka", s.lower()
    for dom in ("zohorecruit.in", "zohorecruit.com"):
        s = _sub(host, dom)
        if s:
            return "zoho", s.lower()
    s = _sub(host, "freshteam.com")
    if s:
        return "freshteam", s.lower()
    if host == "careers.kula.ai":
        s = _first(segs)
        return ("kula", s) if s else None
    if host == "ats.rippling.com":
        if segs[:3] == ["api", "v2", "board"] and len(segs) >= 4:
            return "rippling", segs[3]
        if segs and _LOCALE_RE.match(segs[0]):  # /en-GB/<slug>/jobs
            segs = segs[1:]
        s = _first(segs)
        return ("rippling", s) if s else None
    s = _sub(host, "rippling-ats.com")
    if s:
        return "rippling", s.lower()
    s = _sub(host, "breezy.hr")
    if s:
        return "breezy", s.lower()
    s = _sub(host, "bamboohr.com")
    if s:
        return "bamboohr", s.lower()
    s = _sub(host, "teamtailor.com")
    if s:
        return "teamtailor", s.lower()
    return None
