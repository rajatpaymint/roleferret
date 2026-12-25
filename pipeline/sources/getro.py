"""Getro VC portfolio boards, read through the board's own sitemap (spec §3, §4.4).

api.getro.com is disallowed by its robots.txt, so it is never called. Instead:
robots.txt (honour Disallow + Crawl-delay) -> sitemap.xml -> sitemap_jobs*.xml -> job URLs
(/companies/<org>/jobs/<id>-<title-slug>) -> prefilter the slug title with relevance.title_relevant ->
fetch only new, relevant job pages (newest first, capped per run) and parse their JobPosting JSON-LD.

Run-level state comes from the LimitedClient context (workers never touch SQLite):
  seen_urls  dict url -> relevant (0/1) of URLs already evaluated (preloaded by state.load_context).
             A URL is skipped if it was seen relevant, or seen irrelevant and is still irrelevant
             under today's role families (so a families change re-evaluates old irrelevant URLs).
  seen_new   queue.Queue that receives (url, relevant) tuples; fetch.run flushes it into seen_urls
  org_affinity  dict (board_host, org_slug) -> (india, total) of earlier fetched pages
  affinity_new  queue.Queue that receives (board_host, org_slug, is_india) per fetched page
  getro_caps dict board url -> max job-page fetches per run for that board (vc_boards.csv `cap`)
  getro_cap  default for boards without their own cap (default 400)
  deadline   clock() value after which no more pages are fetched; clock defaults to time.monotonic
  getro_stats  dict filled with per-board counters (urls, relevant, fetched, ...)
  getro_live   dict filled with board url -> set of job URLs currently in the sitemap

Fetch order within the cap: India-likely first (slug hint, then the org's India share so far),
then newest lastmod, then highest job id.
"""
from __future__ import annotations

import gzip
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from pipeline.models import RawJob
from pipeline.relevance import INDIA_TERMS, any_hit, title_relevant
from pipeline.sources.util import html_to_text, is_remote

ATS = "getro"
DEFAULT_CAP = 400
MIN_INTERVAL = 1.0  # spec: 1 request/sec per board host, or the robots Crawl-delay if larger
FORBIDDEN_HOSTS = ("api.getro.com",)
log = logging.getLogger(__name__)

JOB_PATH_RE = re.compile(r"^/companies/([^/]+)/jobs/(\d+)-([^/?#]+)/?$")
URL_BLOCK_RE = re.compile(r"<(?:url|sitemap)>(.*?)</(?:url|sitemap)>", re.S)
LOC_RE = re.compile(r"<loc>\s*(.*?)\s*</loc>", re.S)
LASTMOD_RE = re.compile(r"<lastmod>\s*(.*?)\s*</lastmod>", re.S)
JOBS_SITEMAP_RE = re.compile(r"/sitemap_jobs[^/]*\.xml(\.gz)?$")
LDJSON_RE = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S)
NEXT_RE = re.compile(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
UUID_SUFFIX_RE = re.compile(r"-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
INDIA_SLUG_RE = re.compile(
    r"\b(india|bengaluru|bangalore|mumbai|gurugram|gurgaon|delhi|noida|pune|hyderabad|chennai)\b")
_MIN_DT = datetime.min.replace(tzinfo=timezone.utc)
COUNTRIES = {"IN": "India", "US": "United States", "GB": "United Kingdom", "SG": "Singapore", "AE": "UAE"}


# ---------- pure helpers ----------

def parse_job_url(url: str) -> Optional[Tuple[str, str, str]]:
    """(org_slug, job_id, title_words) for a /companies/<org>/jobs/<id>-<slug> URL, else None."""
    m = JOB_PATH_RE.match(urlsplit(url).path)
    if not m:
        return None
    org, job_id, slug = m.groups()
    return org, job_id, re.sub(r"\s+", " ", slug.replace("-", " ")).strip()


def org_name(slug: str) -> str:
    """'truemeds-india-2' -> 'Truemeds India'; 'radar-3-<uuid>' -> 'Radar'."""
    s = UUID_SUFFIX_RE.sub("", slug or "")
    s = re.sub(r"(-\d+)+$", "", s)
    return " ".join(w.capitalize() for w in s.split("-") if w)


def _mostly_non_latin(name: str) -> bool:
    """True when most letters are outside Latin script (e.g. a Chinese legal name)."""
    letters = [c for c in name if c.isalpha()]
    non_latin = sum(1 for c in letters if ord(c) > 0x24F)
    return bool(letters) and non_latin * 2 > len(letters)


def pick_company_name(candidates: Iterable[Optional[str]], org_slug: str) -> str:
    """First non-empty candidate (callers pass __NEXT_DATA__ organization.name, then JSON-LD
    hiringOrganization.name), else the titled org slug. A mostly non-Latin name
    ("上海有树文化传播有限公司（one·一个）") gives way to the slug ("One") when the slug has ASCII letters."""
    slug_name = org_name(org_slug)
    for c in candidates:
        name = (c or "").strip() if isinstance(c, str) else ""
        if not name:
            continue
        if _mostly_non_latin(name) and re.search(r"[A-Za-z]", slug_name):
            return slug_name
        return name
    return slug_name


def _decode(content: bytes) -> str:
    if content[:2] == b"\x1f\x8b":
        content = gzip.decompress(content)
    return content.decode("utf-8", "replace")


def parse_sitemap(xml: str) -> List[Tuple[str, str]]:
    """[(loc, lastmod)] from a urlset or sitemapindex (regex, so no XML entity expansion)."""
    out = []
    for block in URL_BLOCK_RE.findall(xml):
        m = LOC_RE.search(block)
        if not m:
            continue
        lm = LASTMOD_RE.search(block)
        out.append((m.group(1).replace("&amp;", "&"), lm.group(1) if lm else ""))
    return out


def _walk(o: Any) -> Iterator[dict]:
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _is_posting(d: dict) -> bool:
    t = d.get("@type")
    return t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t)


def _clean_desc(s: Optional[str]) -> str:
    text = html_to_text(s)
    return "" if text.lower() in ("null", "none") else text


def _place(addr: dict) -> str:
    """'Mumbai, Maharashtra, India' stays as is; a bare city gets its region and country appended
    ('Pune' + 'MH' + 'IN' -> 'Pune, MH, India') so the region filter can tell where it is."""
    locality = (addr.get("addressLocality") or "").strip()
    region = (addr.get("addressRegion") or "").strip()
    country = addr.get("addressCountry") or ""
    if isinstance(country, dict):
        country = country.get("name") or ""
    country = str(country).strip()
    country = COUNTRIES.get(country.upper(), country)
    if "," in locality:
        return locality
    parts = [locality] if locality else []
    if len(country) == 2 and parts:
        country = ""  # an unmapped ISO code adds nothing next to a place name
    for extra in (region, country):
        if extra and extra.lower() not in ", ".join(parts).lower():
            parts.append(extra)
    return ", ".join(parts)


def _jsonld_job(html: str) -> Optional[dict]:
    for raw in LDJSON_RE.findall(html):
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        for d in _walk(data):
            if _is_posting(d):
                return d
    return None


def _next_job(html: str) -> Optional[dict]:
    m = NEXT_RE.search(html)
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return None
    for d in _walk(data):
        cj = d.get("currentJob")
        if isinstance(cj, dict) and cj.get("title"):
            return cj
    return None


def parse_job_page(html: str, url: str, board_label: str) -> Optional[RawJob]:
    """RawJob from a job page: JSON-LD JobPosting first, then the __NEXT_DATA__ currentJob, then the URL.

    Returns None when __NEXT_DATA__ says the job is no longer active.
    """
    parsed = parse_job_url(url)
    org_slug, slug_title = (parsed[0], parsed[2]) if parsed else ("", "")
    cj = _next_job(html)
    if cj and ((cj.get("status") or "active") != "active" or cj.get("closedAt") or cj.get("deactivatedAt")):
        return None
    source = f"getro:{board_label}"
    # currentJob.url is the company's apply link (its ATS); JSON-LD url/sameAs are not.
    apply_url = (cj.get("url") or "").strip() if cj and isinstance(cj.get("url"), str) else ""
    ld = _jsonld_job(html)
    cj_org = (cj.get("organization") or {}) if cj else {}
    cj_org = cj_org if isinstance(cj_org, dict) else {}
    if cj_org.get("slug") and not org_slug:
        org_slug = str(cj_org.get("slug"))
    if ld:
        org = ld.get("hiringOrganization") or {}
        ld_name = org.get("name") if isinstance(org, dict) else ""
        places = ld.get("jobLocation") or []
        if isinstance(places, dict):
            places = [places]
        locs = []
        for p in places:
            addr = (p or {}).get("address") if isinstance(p, dict) else None
            if isinstance(addr, dict):
                loc = _place(addr)
                if loc and loc not in locs:
                    locs.append(loc)
        location = "; ".join(locs)
        lt = ld.get("jobLocationType") or ""
        lt = " ".join(lt) if isinstance(lt, list) else str(lt)
        desc = _clean_desc(ld.get("description"))
        if not desc and cj:
            desc = _clean_desc(cj.get("description"))
        return RawJob(
            company=pick_company_name([cj_org.get("name"), ld_name], org_slug),
            title=(html_to_text(ld.get("title")) or slug_title).strip(),
            location=location,
            url=url,
            source=source,
            description=desc,
            remote="TELECOMMUTE" in lt.upper() or is_remote(location),
            apply_url=apply_url,
        )
    if cj:
        names = [(l.get("name") or "") if isinstance(l, dict) else str(l) for l in cj.get("locations") or [] if l]
        location = "; ".join(n for n in names if n)
        return RawJob(
            company=pick_company_name([cj_org.get("name")], cj_org.get("slug") or org_slug),
            title=(cj.get("title") or slug_title).strip(),
            location=location,
            url=url,
            source=source,
            description=_clean_desc(cj.get("description")),
            remote=bool(cj.get("remote")) or is_remote(location),
            apply_url=apply_url,
        )
    return RawJob(company=org_name(org_slug), title=slug_title, location="", url=url, source=source)


def india_score(org_slug: str, title_words: str, host: str, affinity: Dict) -> float:
    """1.0 for an Indian place in the org or title slug; else the org's smoothed India share on this
    board, (india + 1) / (total + 2); 0.5 for an org not fetched before."""
    if INDIA_SLUG_RE.search((org_slug or "").replace("-", " ")) or INDIA_SLUG_RE.search(title_words or ""):
        return 1.0
    known = (affinity or {}).get((host, org_slug))
    if not known:
        return 0.5
    india, total = known
    return (india + 1) / (total + 2)


def parse_lastmod(s: str) -> datetime:
    """Sitemap lastmod as an aware datetime (naive -> UTC); unparseable -> datetime.min (UTC)."""
    try:
        dt = datetime.fromisoformat((s or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return _MIN_DT
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_india(location: str, india_terms: Iterable[str] = INDIA_TERMS) -> bool:
    loc = (location or "").lower()
    return bool(loc) and any_hit(loc, tuple(india_terms))


# ---------- network ----------

class ForbiddenHost(ValueError):
    pass


def _guard(r: Any) -> Any:
    """Redirect defence: refuse a response that was served by (or passed through) a forbidden host."""
    try:
        hosts = [h.url.host for h in (getattr(r, "history", None) or [])] + [r.url.host]
    except Exception:  # a response object without a request (tests, fakes)
        return r
    for h in hosts:
        if (h or "").lower() in FORBIDDEN_HOSTS:
            raise ForbiddenHost(f"getro: redirected to {h}, which is never called")
    return r


def _get(client: Any, url: str, **kw) -> Any:
    return _guard(client.get(url, **kw))


def _origin(board_url: str) -> Tuple[str, str]:
    p = urlsplit(board_url if "//" in board_url else "https://" + board_url)
    host = (p.hostname or "").lower()
    if not host:
        raise ValueError(f"getro: bad board url {board_url!r}")
    if host in FORBIDDEN_HOSTS:
        raise ValueError(f"getro: {host} is disallowed by robots.txt and is never called")
    return f"{p.scheme or 'https'}://{p.netloc}", host


def _user_agent(client: Any) -> str:
    try:
        return client.headers.get("User-Agent") or "*"
    except Exception:
        return "*"


def check_robots(client: Any, origin: str, host: str) -> None:
    """Raise ValueError if robots.txt disallows job pages or the sitemap; apply Crawl-delay (min 1s).

    401/403 on robots.txt means disallow-all (as urllib.robotparser treats it); other 4xx allow all;
    5xx raises (retried by fetch.run). MIN_INTERVAL is applied before the robots request so even the
    first sitemap request is spaced out.
    """
    limiter = getattr(client, "limiter", None)
    can_set = limiter is not None and hasattr(limiter, "set_interval")
    if can_set:
        limiter.set_interval(host, MIN_INTERVAL)
    r = _get(client, origin + "/robots.txt", timeout=30)
    delay = None
    if r.status_code in (401, 403):
        raise ValueError(f"getro: robots.txt on {host} returned {r.status_code}; treating as disallow-all")
    if r.status_code < 400:
        rp = RobotFileParser()
        rp.parse(r.text.splitlines())
        ua = _user_agent(client)
        for path in ("/companies/x/jobs/1-x", "/sitemap.xml", "/sitemap_jobs1.xml"):
            if not rp.can_fetch(ua, origin + path):
                raise ValueError(f"getro: robots.txt disallows {path} on {host}")
        delay = rp.crawl_delay(ua)
    elif r.status_code >= 500:
        r.raise_for_status()  # robots unavailable: do not crawl now (retried by fetch.run)
    if can_set:
        limiter.set_interval(host, max(MIN_INTERVAL, float(delay or 0)))


def _get_sitemap(client: Any, url: str) -> str:
    r = _get(client, url, timeout=60)
    r.raise_for_status()
    return _decode(r.content)


def job_urls(client: Any, origin: str, host: str) -> List[Tuple[str, str]]:
    """[(job_url, lastmod)] from sitemap.xml, following sitemap_jobs*.xml when it is an index."""
    root = _get_sitemap(client, origin + "/sitemap.xml")
    entries = parse_sitemap(root)
    if "<sitemapindex" in root:
        files = [loc for loc, _ in entries
                 if (urlsplit(loc).hostname or "").lower() == host and JOBS_SITEMAP_RE.search(urlsplit(loc).path)]
        entries = []
        for f in files:
            entries.extend(parse_sitemap(_get_sitemap(client, f)))
    out, seen = [], set()
    for loc, lastmod in entries:
        if loc in seen or (urlsplit(loc).hostname or "").lower() != host or not parse_job_url(loc):
            continue
        seen.add(loc)
        out.append((loc, lastmod))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    """token = board URL (e.g. https://jobs.accel.com), company = board label (e.g. 'Accel')."""
    ctx: Dict = getattr(client, "context", None) or {}
    origin, host = _origin(token)
    check_robots(client, origin, host)
    urls = job_urls(client, origin, host)
    live = ctx.get("getro_live")
    if isinstance(live, dict):  # fetch.run re-emits cached jobs whose URL is still in the sitemap
        live[token] = {u for u, _ in urls}

    seen = ctx.get("seen_urls") or {}
    if not isinstance(seen, dict):  # a plain set: every URL in it counts as seen relevant
        seen = {u: 1 for u in seen}
    sink = ctx.get("seen_new")
    aff_sink = ctx.get("affinity_new")
    affinity = ctx.get("org_affinity") or {}
    caps = ctx.get("getro_caps") or {}
    cap = int(caps.get(token) or ctx.get("getro_cap", DEFAULT_CAP))
    deadline = ctx.get("deadline")
    clock = ctx.get("clock") or time.monotonic

    # fetch.run sets getro_defer_seen: a parsed job page is then marked seen-relevant by fetch.run only
    # once its job is converted and cached, so a page lost later (to_job error, ForbiddenHost aborting the
    # board midway) is fetched again next run. Closed and gone pages are final and recorded here.
    defer_jobs = bool(ctx.get("getro_defer_seen"))

    def record(url: str, relevant: int) -> None:
        if sink is not None:
            sink.put((url, relevant))

    todo: List[Tuple[Tuple[float, datetime, int], str]] = []
    n_relevant = 0
    for url, lastmod in urls:
        org, job_id, words = parse_job_url(url)
        relevant = int(title_relevant(words))
        n_relevant += relevant
        prev = seen.get(url)
        if prev is not None and (prev or not relevant):
            continue  # seen relevant, or seen irrelevant and still irrelevant
        if relevant:
            todo.append(((india_score(org, words, host, affinity), parse_lastmod(lastmod), int(job_id)), url))
        else:
            record(url, 0)
    todo.sort(key=lambda x: x[0], reverse=True)  # India-likely, then newest, then highest id

    jobs: List[RawJob] = []
    fetched = failed = non_india = closed = gone = 0
    stopped = None
    for _, url in todo:
        if fetched + failed + gone >= cap:
            stopped = "cap"
            break
        if deadline is not None and clock() >= deadline:
            stopped = "deadline"
            break
        try:
            r = _get(client, url, timeout=30)
            if r.status_code in (404, 410):
                gone += 1
                record(url, 1)  # the posting is gone for good: never fetch it again
                continue
            r.raise_for_status()
            job = parse_job_page(r.text, url, company)
        except ForbiddenHost:
            raise
        except Exception as e:  # one bad page must not cost the board (and is retried next run)
            failed += 1
            log.warning("getro: %s: %s", url, e)
            continue
        fetched += 1
        if job is None:
            closed += 1
            record(url, 1)
            continue
        if not defer_jobs:
            record(url, 1)
        india = is_india(job.location)
        if aff_sink is not None:
            aff_sink.put((host, parse_job_url(url)[0], int(india)))
        if job.location and not job.remote and not india:
            non_india += 1  # still returned: the region filter in fetch decides
        jobs.append(job)
    stats = ctx.get("getro_stats")
    if isinstance(stats, dict):
        stats[company or host] = {"urls": len(urls), "relevant": n_relevant, "new_relevant": len(todo),
                                  "fetched": fetched, "failed": failed, "closed": closed, "gone": gone,
                                  "non_india": non_india, "stopped": stopped, "cap": cap}
    return jobs
