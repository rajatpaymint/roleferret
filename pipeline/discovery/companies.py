"""Company-list helpers for discovery: domain normalisation and name cleaning.

The company list itself is registry/companies.csv (name, domain, sector, sources, priority); per-company
discovery progress lives in the discovery_state table of state/pipeline.db (pipeline.discovery.store).
"""
from __future__ import annotations

import ipaddress
import re
from typing import Optional, Tuple
from urllib.parse import urlparse

# Hosts that are never a startup's own site (aggregators, social, big tech, government).
REJECT_DOMAINS = {
    "linkedin.com", "lnkd.in", "facebook.com", "twitter.com", "x.com", "instagram.com", "crunchbase.com",
    "angel.co", "wellfound.com", "github.com", "medium.com", "youtube.com", "youtu.be",
    "play.google.com", "apps.apple.com", "itunes.apple.com", "wikipedia.org", "wikimedia.org",
    "wikidata.org", "tracxn.com", "t.me", "linktr.ee", "bit.ly", "gov.in", "nic.in", "sites.google.com",
    "amazon.com", "apple.com", "microsoft.com", "google.com",
}
# Shared hosting: every customer gets its own subdomain, so the full host identifies the company.
PLATFORM_SUFFIXES = (
    "vercel.app", "netlify.app", "herokuapp.com", "business.site", "github.io", "web.app", "firebaseapp.com",
    "wixsite.com", "webflow.io", "framer.website", "carrd.co", "notion.site", "blogspot.com", "wordpress.com",
)
# Two-level public suffixes: the registrable domain is one label plus the suffix.
PUBLIC_SUFFIXES_2 = {"co.in", "co.uk", "co.nz", "co.jp", "co.th", "co.za", "com.au", "com.sg", "org.in", "net.in",
                     "ac.in", "gov.in", "nic.in", "edu.in"}
_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "edu", "ac", "nic", "res", "ltd", "or", "ne", "in"}

# ---------- names ----------

MAX_NAME_LEN = 60
MAX_NAME_WORDS = 5
_UUID_TAIL = re.compile(r"\s+\d+\s+[0-9a-f]{8}(?:\s+[0-9a-f]{4}){3}\s+[0-9a-f]{12}\s*$", re.I)
_MARKERS = re.compile(
    r"\(opens in a new tab\)|[-–—]\s*link to website|\bfund\s*\d+\b|\bacquired\b|\bexited\b|\bclosed\b"
    r"|\blogo\b|\bwebsite\b|\bvisit\b", re.I)
_SEPARATORS = re.compile(r"\s+[|–—-]\s+|\s*\|\s*")
NAV_NAMES = {"login", "log in", "sign in", "signin", "investor login", "blog", "portal", "home", "careers",
             "career", "jobs", "read more", "learn more", "apply", "apply now", "contact", "contact us", "about",
             "about us", "website", "visit", "visit website", "link", "click here", "here", "more", "view",
             "news", "press", "portfolio"}


def clean_name(raw: Optional[str]) -> Tuple[str, str]:
    """(name, status): status 'ok' (unchanged), 'cleaned' (markers stripped), 'nav' (a navigation label such as
    'Investor Login', not a company) or 'junk' (empty, too long or a tagline: use the domain fallback)."""
    orig = re.sub(r"\s+", " ", (raw or "")).strip()
    if not orig:
        return "", "junk"
    if orig.lower().strip(" .:>»") in NAV_NAMES:
        return "", "nav"
    n = _UUID_TAIL.sub("", orig)
    n = _MARKERS.sub(" ", n)
    parts = [p for p in _SEPARATORS.split(n) if p.strip()]
    n = parts[0] if parts else ""
    n = re.sub(r"\s+", " ", n).strip(" -–—|:,.")
    if not n:
        return "", "junk"
    if n.lower() in NAV_NAMES:
        return "", "nav"
    if len(n) > MAX_NAME_LEN or len(n.split()) > MAX_NAME_WORDS:
        return "", "junk"
    return n, ("ok" if n == orig else "cleaned")


def fallback_name(domain: str) -> str:
    return domain.split(".")[0].replace("-", " ").title()


# ---------- domains ----------

def normalise_domain(value: Optional[str]) -> Optional[str]:
    """Registrable domain (or the full host on shared-hosting platforms), lowercased, without www/scheme/path.
    None for empty values, IPs, bare public suffixes and rejected hosts."""
    v = (value or "").strip().lower()
    if not v:
        return None
    if "//" not in v:
        v = "//" + v
    try:
        host = (urlparse(v).hostname or "").strip(".")
    except ValueError:
        return None
    if not host or "." not in host:
        return None
    try:
        ipaddress.ip_address(host)
        return None
    except ValueError:
        pass
    if host.startswith("www."):
        host = host[4:]
    if any(host == r or host.endswith("." + r) for r in REJECT_DOMAINS):
        return None
    labels = host.split(".")
    for suf in PLATFORM_SUFFIXES:
        if host == suf:
            return None
        if host.endswith("." + suf):
            n = suf.count(".") + 2
            return ".".join(labels[-n:])
    last2 = ".".join(labels[-2:])
    if last2 in PUBLIC_SUFFIXES_2:
        return ".".join(labels[-3:]) if len(labels) >= 3 else None
    if len(labels[-1]) == 2 and len(labels) >= 3 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    if len(labels[-1]) == 2 and len(labels) == 2 and labels[0] in _SECOND_LEVEL:
        return None  # e.g. "co.id": a suffix on its own
    return last2


def is_platform_host(domain: str) -> bool:
    return any(domain.endswith("." + s) for s in PLATFORM_SUFFIXES)
