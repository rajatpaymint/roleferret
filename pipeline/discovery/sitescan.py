"""Find a company's ATS board by reading its public website (robots.txt on every hop, no challenge bypass).

scan(domain, client, robots, name="") -> ScanResult. All HTTP goes through the passed client (a LimitedClient
in production). Redirects are followed by hand (max 5 hops), each hop checked against robots.txt and sent
through the client so it is rate-limited.

Notes: found, ambiguous, robots, robots_error (robots.txt 5xx: retry later), challenge, custom, none,
unreachable. A found board whose slug does not resemble the company sets needs_validation=True; the caller
must confirm it with guess.validate before accepting. "ambiguous" means several unrelated candidate boards
(ranked best first in `candidates`) and none resembles the company.
"""
from __future__ import annotations

import html as htmllib
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from pipeline import atsdetect
from pipeline.discovery import guess as _guess
from pipeline.sources.registry import FETCHERS

TIMEOUT = 15
MAX_BYTES = 2 * 1024 * 1024
MAX_CAREER_LINKS = 4
MAX_CRAWL_DELAY = 30.0
FALLBACK_PATHS = ("/careers", "/jobs")
MAX_REDIRECTS = 5
REDIRECT_CODES = (301, 302, 303, 307, 308)
CHALLENGE_STATUSES = (403, 429, 503)
# Path/subdomain words that are never a company's board slug (asset hosts, embeds, generic pages).
RESERVED_SLUGS = {"assets", "static", "embed", "api", "js", "css", "images", "img", "fonts", "cdn", "widget",
                  "widgets", "careers", "jobs", "www"}

CAREER_KW = re.compile(r"career|jobs|join[\s_-]*(?:us|our[\s_-]*team)|work[\s-]*with[\s-]*us|hiring|openings|vacanc",
                       re.I)
ANCHOR_RE = re.compile(r"<a\b[^>]*?\bhref\s*=\s*[\"']([^\"'#][^\"']*)[\"'][^>]*>(.*?)</a>", re.I | re.S)
ATTR_RE = re.compile(r"""<(?:a|iframe|script|link|source|embed)\b[^>]*?\b(?:href|src|data-src)\s*=\s*["']([^"']+)["']""",
                     re.I | re.S)
URLISH_RE = re.compile(r"""(?:https?:)?//[A-Za-z0-9][A-Za-z0-9._-]*\.[A-Za-z]{2,}(?:/[^\s"'<>)\\]*)?""")
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
CHALLENGE_MARKERS = ("cf-chl", "just a moment", "attention required", "cf-browser-verification",
                     "challenge-platform", "enable javascript and cookies to continue")
SKIP_EXT = re.compile(r"\.(?:pdf|png|jpe?g|gif|svg|webp|css|js|ico|zip|docx?|xml|json)(?:\?|$)", re.I)


@dataclass
class ScanResult:
    ats: Optional[str]
    slug: Optional[str]
    careers_url: Optional[str]
    method: str = "site_scan"
    note: str = ""
    needs_validation: bool = False
    candidates: List[Tuple[str, str]] = field(default_factory=list)


class RobotsError(Exception):
    """robots.txt could not be read reliably (5xx); do not crawl now."""


class RedirectError(Exception):
    """Too many redirects, or a redirect to a non-http(s) URL."""


def _origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}".lower()


def _user_agent(client: Any) -> str:
    try:
        return client.headers.get("User-Agent") or "*"
    except Exception:
        return "*"


class RobotsCache:
    """Thread-safe per-origin robots.txt parsers, fetched through the client.

    401/403 on robots.txt disallows everything; other 4xx allows everything; 5xx raises RobotsError;
    transport errors propagate. A Crawl-delay raises the host's limiter interval when the client has one;
    a Crawl-delay above MAX_CRAWL_DELAY means the host is not crawled at all.
    """

    def __init__(self) -> None:
        self._parsers: Dict[str, Any] = {}  # origin -> RobotFileParser | "deny" | "allow"
        self._lock = threading.Lock()

    def _load(self, client: Any, origin: str) -> Any:
        r = client.get(origin + "/robots.txt", timeout=TIMEOUT, follow_redirects=True)
        code = r.status_code
        if code in (401, 403):
            return "deny"
        if code >= 500:
            raise RobotsError(f"robots.txt {code} on {origin}")
        if code >= 400:
            return "allow"
        rp = RobotFileParser()
        rp.parse(_text(r).splitlines())
        limiter = getattr(client, "limiter", None)
        try:
            delay = float(rp.crawl_delay(_user_agent(client)) or 0)
        except (TypeError, ValueError):
            delay = 0.0
        if delay > MAX_CRAWL_DELAY:
            return "deny"  # we will not wait that long between requests: leave the host alone
        if delay and limiter is not None and hasattr(limiter, "set_interval"):
            host = (urlsplit(origin).hostname or "")
            try:
                limiter.set_interval(host, max(delay, limiter.interval_for(host)))
            except Exception:
                pass
        return rp

    def allowed(self, client: Any, url: str) -> bool:
        origin = _origin(url)
        with self._lock:
            entry = self._parsers.get(origin)
        if entry is None:
            entry = self._load(client, origin)
            with self._lock:
                entry = self._parsers.setdefault(origin, entry)
        if entry == "deny":
            return False
        if entry == "allow":
            return True
        return entry.can_fetch(_user_agent(client), url)


def _text(r: Any) -> str:
    content = getattr(r, "content", None)
    if isinstance(content, (bytes, bytearray)):
        return bytes(content[:MAX_BYTES]).decode("utf-8", "replace")
    return (getattr(r, "text", "") or "")[:MAX_BYTES]


class _Page:
    def __init__(self, url: str, status: int, html: str, ctype: str, challenge: bool, blocked: bool = False):
        self.url, self.status, self.html, self.ctype, self.challenge = url, status, html, ctype, challenge
        self.blocked = blocked  # a redirect pointed at a URL robots.txt disallows; nothing was fetched there

    @property
    def ok(self) -> bool:
        return self.status < 400 and not self.challenge


def _is_challenge(status: int, headers: Any, html: str) -> bool:
    low = html[:20000].lower()
    title = TITLE_RE.search(low)
    if title and ("just a moment" in title.group(1) or "attention required" in title.group(1)):
        return True
    # body markers only on blocking statuses: a normal 200 page may mention e.g. "challenge-platform" in a script
    if status in CHALLENGE_STATUSES and any(m in low for m in CHALLENGE_MARKERS):
        return True
    try:
        if str(headers.get("cf-mitigated", "")).lower() == "challenge":
            return True
    except Exception:
        pass
    return False


def _get_once(client: Any, url: str) -> Tuple[int, Any, str]:
    """(status, headers, html) for one request without following redirects; body capped at 2 MB."""
    kw = {"timeout": TIMEOUT, "follow_redirects": False}
    if hasattr(client, "stream"):
        with client.stream("GET", url, **kw) as r:
            status, headers = r.status_code, r.headers
            if status in REDIRECT_CODES:
                return status, headers, ""
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf.extend(chunk)
                if len(buf) >= MAX_BYTES:
                    break
            return status, headers, bytes(buf[:MAX_BYTES]).decode("utf-8", "replace")
    r = client.get(url, **kw)
    return r.status_code, r.headers, ("" if r.status_code in REDIRECT_CODES else _text(r))


def _header(headers: Any, name: str) -> str:
    if headers is None:
        return ""
    try:
        v = headers.get(name)
        if v is None:
            v = headers.get(name.title())
        return str(v or "")
    except Exception:
        return ""


def _get_page(client: Any, url: str, robots: Optional["RobotsCache"] = None) -> _Page:
    """GET with a 2 MB cap (streamed when the client can) and a 15 s timeout. Redirects are followed by hand,
    at most MAX_REDIRECTS hops, each through the (rate-limited) client and, when `robots` is given, only if
    robots.txt allows the next URL (else a blocked page is returned). The page's url is the final URL.
    Transport errors, RobotsError and RedirectError propagate."""
    current = url
    for hop in range(MAX_REDIRECTS + 1):
        status, headers, html = _get_once(client, current)
        loc = _header(headers, "location").strip() if status in REDIRECT_CODES else ""
        if not loc:
            ctype = _header(headers, "content-type").lower()
            return _Page(current, status, html, ctype, _is_challenge(status, headers, html))
        if hop == MAX_REDIRECTS:
            raise RedirectError(f"more than {MAX_REDIRECTS} redirects from {url}")
        nxt = urljoin(current, loc).split("#")[0]
        if urlsplit(nxt).scheme not in ("http", "https"):
            raise RedirectError(f"redirect to non-http URL {nxt!r}")
        if robots is not None and not robots.allowed(client, nxt):
            return _Page(nxt, status, "", "", False, blocked=True)
        current = nxt
    raise RedirectError(f"more than {MAX_REDIRECTS} redirects from {url}")  # pragma: no cover


def _usable(d: Optional[Tuple[str, str]]) -> Optional[Tuple[str, str]]:
    if d and d[0] in FETCHERS and d[1] and d[1].lower() not in RESERVED_SLUGS:
        return d
    return None


def _detect_urls(urls: List[str]) -> Optional[Tuple[str, str]]:
    for u in urls:
        d = _usable(atsdetect.detect(u))
        if d:
            return d
    return None


def find_all(html: str, base_url: str) -> List[Tuple[str, str, bool]]:
    """Every distinct (ats, slug, from_attribute) on the page: attribute URLs (a/iframe/script src...) first in
    document order, then URL-like strings in the body (inline-script embed snippets, JSON blobs). Only ATSes
    with a reader count; reserved slugs (assets, embed, careers...) are ignored."""
    out: List[Tuple[str, str, bool]] = []
    seen = set()

    def add(u: str, attr: bool) -> None:
        d = _usable(atsdetect.detect(u))
        if d and (d[0], d[1].lower()) not in seen:
            seen.add((d[0], d[1].lower()))
            out.append((d[0], d[1], attr))

    for u in ATTR_RE.findall(html):
        add(urljoin(base_url, htmllib.unescape(u).strip()), True)
    body = html.replace("\\/", "/")
    for m in URLISH_RE.finditer(body):
        u = m.group(0)
        add("https:" + u if u.startswith("//") else u, False)
    return out


def find_ats(html: str, base_url: str) -> Optional[Tuple[str, str]]:
    """First (ats, slug) in find_all order (attribute URLs, then loose body URLs)."""
    found = find_all(html, base_url)
    return (found[0][0], found[0][1]) if found else None


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def resembles(slug: str, name: str, domain: str) -> bool:
    """Slug looks like this company's: one of guess.name_variants, equal to / containing the domain label
    (label >= 4 chars), or within edit distance 2 of the label (both >= 5 chars)."""
    s = (slug or "").lower()
    sc = _compact(s)
    if not sc:
        return False
    variants = _guess.name_variants(name, domain)
    if s in variants or sc in {_compact(v) for v in variants}:
        return True
    label = _compact(_guess._domain_label(domain))
    if len(label) >= 4 and label in sc:
        return True
    return len(label) >= 5 and len(sc) >= 5 and _edit_distance(sc, label) <= 2


def exact_match(slug: str, name: str, domain: str) -> bool:
    """Slug equals the domain label or the full compact company name (not merely contains it)."""
    sc = _compact(slug)
    if not sc:
        return False
    forms = {_compact(_guess._domain_label(domain))} | {_compact(f) for f in _guess._full_forms(name)}
    forms.discard("")
    return sc in forms


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _site_key(host: str) -> str:
    return host[4:] if host.startswith("www.") else host


def _same_site(url: str, domain: str) -> bool:
    h = _site_key(_host(url))
    d = _site_key(domain)
    return bool(h) and (h == d or h.endswith("." + d))


def career_links(html: str, base_url: str, domain: str) -> List[str]:
    """Same-site career-looking links (same site = the company's domain or the homepage's final host)."""
    out: List[str] = []
    base_site = _site_key(_host(base_url))
    for href, text in ANCHOR_RE.findall(html):
        href = htmllib.unescape(href).strip()
        if href.lower().startswith(("mailto:", "tel:", "javascript:")):
            continue
        label = re.sub(r"<[^>]+>", " ", text)
        if not (CAREER_KW.search(href) or CAREER_KW.search(label)):
            continue
        u = urljoin(base_url, href).split("#")[0]
        if urlsplit(u).scheme not in ("http", "https") or SKIP_EXT.search(u) or not (
                _same_site(u, domain) or (base_site and _same_site(u, base_site))):
            continue
        if u not in out:
            out.append(u)
        if len(out) >= MAX_CAREER_LINKS:
            break
    return out


def _clean_domain(domain: str) -> str:
    d = (domain or "").strip().lower()
    d = re.sub(r"^[a-z]+://", "", d)
    return d.split("/")[0].split("?")[0].strip(".")


def _fetch(client: Any, robots: RobotsCache, url: str) -> Optional[_Page]:
    """Page if robots allows it; None when disallowed. Transport/robots errors propagate."""
    if not robots.allowed(client, url):
        return None
    page = _get_page(client, url, robots)
    return None if page.blocked else page


def _open_home(domain: str, client: Any, robots: RobotsCache) -> Tuple[Optional[_Page], str]:
    """(page, note). Tries https then http on the apex, then www. Note is 'robots', 'robots_error' (robots.txt
    answered 5xx: retry later rather than trying other origins) or 'unreachable' on failure."""
    hosts = [domain] if domain.startswith("www.") else [domain, "www." + domain]
    for host in hosts:
        for scheme in ("https", "http"):
            url = f"{scheme}://{host}/"
            try:
                page = _fetch(client, robots, url)
            except RobotsError:
                return None, "robots_error"
            except Exception:
                continue
            if page is None:
                return None, "robots"
            if page.status >= 400 and not page.challenge:
                continue
            return page, ""
    return None, "unreachable"


class _Det:
    def __init__(self, ats: str, slug: str, attr: bool, careers: bool, order: int, page_url: str, res: bool,
                 exact: bool = False):
        self.ats, self.slug, self.attr, self.careers, self.order = ats, slug, attr, careers, order
        self.page_url, self.res, self.exact = page_url, res, exact

    def key(self) -> tuple:
        # resembles the company > exact name/label match (not just containing it) > attribute URL > loose body match; careers page > homepage; earliest first
        return (not self.res, not self.exact, not self.attr, not self.careers, self.order)


def _decide(dets: List[_Det]) -> ScanResult:
    ranked = sorted(dets, key=_Det.key)
    best = ranked[0]
    cands: List[Tuple[str, str]] = []
    slugs: List[str] = []
    for d in ranked:
        if (d.ats, d.slug) not in cands:
            cands.append((d.ats, d.slug))
        if d.slug.lower() not in slugs:
            slugs.append(d.slug.lower())
    if best.res:
        return ScanResult(best.ats, best.slug, best.page_url, note="found", candidates=cands)
    if len(slugs) >= 2:
        return ScanResult(None, None, best.page_url, note="ambiguous", candidates=cands)
    return ScanResult(best.ats, best.slug, best.page_url, note="found", needs_validation=True, candidates=cands)


def scan(domain: str, client: Any, robots: RobotsCache, name: str = "") -> ScanResult:
    """`name` (the company name) sharpens the slug-resemblance check; without it only the domain is used."""
    domain = _clean_domain(domain)
    if not domain:
        return ScanResult(None, None, None, note="unreachable")
    home, note = _open_home(domain, client, robots)
    if home is None:
        return ScanResult(None, None, None, note=note)
    if home.challenge:
        return ScanResult(None, None, None, note="challenge")

    dets: List[_Det] = []

    def add(found: List[Tuple[str, str, bool]], page_url: str, careers: bool) -> bool:
        """Record detections; True when one resembles the company (good enough to stop crawling)."""
        hit = False
        for ats, slug, attr in found:
            r = resembles(slug, name, domain)
            dets.append(_Det(ats, slug, attr, careers, len(dets), page_url, r, r and exact_match(slug, name, domain)))
            hit = hit or r
        return hit

    def page_dets(page: _Page) -> List[Tuple[str, str, bool]]:
        if "html" in page.ctype or not page.ctype or "text" in page.ctype:
            return find_all(page.html, page.url)
        return []

    # An ATS host we landed on after a redirect is itself a detection.
    redirected = _detect_urls([home.url])
    if add(([(redirected[0], redirected[1], True)] if redirected else []) + page_dets(home), home.url, False):
        return _decide(dets)

    visited = {home.url}
    careers_page: Optional[str] = None
    challenged = False

    def visit(url: str) -> bool:
        nonlocal careers_page, challenged
        if url in visited:
            return False
        visited.add(url)
        try:
            page = _fetch(client, robots, url)
        except Exception:
            return False
        if page is None:
            return False
        if page.challenge:
            challenged = True
            return False
        if page.status >= 400:
            return False
        visited.add(page.url)
        landed = _detect_urls([page.url])  # the careers link redirected onto an ATS host
        found = ([(landed[0], landed[1], True)] if landed else []) + page_dets(page)
        if not found and careers_page is None:
            careers_page = page.url
        return add(found, page.url, True)

    careers_found = False
    for link in career_links(home.html, home.url, domain):
        direct = _detect_urls([link])
        if direct:
            careers_found = True
            if add([(direct[0], direct[1], True)], link, True):
                return _decide(dets)
            continue
        n = len(dets)
        if visit(link):
            return _decide(dets)
        careers_found = careers_found or len(dets) > n
    if careers_page is None and not careers_found:
        for path in FALLBACK_PATHS:
            n = len(dets)
            if visit(urljoin(home.url, path)):
                return _decide(dets)
            if careers_page is not None or len(dets) > n:
                break
    if dets:
        return _decide(dets)
    if careers_page:
        return ScanResult(None, None, careers_page, note="custom")
    if challenged:
        return ScanResult(None, None, None, note="challenge")
    return ScanResult(None, None, None, note="none")
