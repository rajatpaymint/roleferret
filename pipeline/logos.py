"""Company logos for the homepage, fetched at build time and served from our own site (no third-party
logo service sees the visitor).

fetch_logos(companies, cache_dir, out_dir) -> {slug: "logos/<slug>.<ext>"}

For each company with a domain: GET https://<domain>/ (robots.txt respected via sitescan.RobotsCache on
the company's own site; see fetch_icon), read <link rel=...> tags: apple-touch-icon first, then icon /
shortcut icon by largest `sizes` (svg ok), then /favicon.ico. A download is accepted only if it is at most
MAX_BYTES, has an image content type in CONTENT_TYPES, and its bytes look like that kind of image (magic
bytes; for svg "<svg" in the first 2 KB and no script, event handlers or foreignObject, since the file is
served from our origin).

Cache: cache_dir/<slug>.<ext> plus cache_dir/index.json {slug: {dom, date, file|null}}; a result
(including "no logo", file null) is reused for CACHE_DAYS days. out_dir/logos/ is rebuilt from the cache
on every run. Any failure means no logo; nothing here raises. The whole fetch stops after DEADLINE seconds.

Manual logos: registry/logos/<slug>.<png|svg|jpg|webp|ico> (checked in, reviewed in a PR) wins over anything
fetched, for companies whose site blocks us or has no usable icon. It passes the same validation.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlsplit

import httpx

from pipeline.ratelimit import HostLimiter, LimitedClient

CACHE_DAYS = 30
FETCHER = 2  # bump when the fetcher gets better, so cached misses from older versions are retried
MISS_DAYS = 7  # a "no logo" result is retried sooner: many misses are a timeout or a site that was down
TIMEOUT = 10
MAX_BYTES = 300 * 1024
MAX_HTML = 2 * 1024 * 1024  # some homepages inline megabytes of CSS before their <link rel=icon> tags
WORKERS = 8
DEADLINE = 180.0
MAX_CANDIDATES = 4
INDEX = "index.json"
CONTENT_TYPES = {
    "image/png": "png", "image/svg+xml": "svg", "image/x-icon": "ico", "image/vnd.microsoft.icon": "ico",
    "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif",
}
LINK_RE = re.compile(r"<link\b[^>]*>", re.I)
ATTR_RE = re.compile(r"""([a-zA-Z:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")
SVG_UNSAFE_RE = re.compile(r"<script|<foreignobject|\son[a-z]+\s*=|javascript:|<!entity", re.I)


# --- parsing and validation (pure) ---------------------------------------------------------------------

def _attrs(tag: str) -> Dict[str, str]:
    return {m.group(1).lower(): (m.group(2) if m.group(2) is not None else m.group(3) if m.group(3) is not None
                                 else m.group(4)) for m in ATTR_RE.finditer(tag)}


def _size(sizes: str, href: str) -> int:
    """Largest edge in a `sizes` attribute; "any" or an .svg counts as 512, unknown as 16."""
    s = (sizes or "").lower()
    if "any" in s or href.lower().split("?")[0].endswith(".svg"):
        return 512
    edges = [int(a) for a, _ in re.findall(r"(\d+)\s*x\s*(\d+)", s)]
    return max(edges) if edges else 16


def icon_candidates(html: str, base_url: str) -> List[str]:
    """Absolute icon URLs, best first: apple-touch-icon(s), then icons by size, then /favicon.ico."""
    found: List[Tuple[int, int, str]] = []
    for tag in LINK_RE.findall(html or ""):
        a = _attrs(tag)
        rel = set((a.get("rel") or "").lower().split())
        href = (a.get("href") or "").strip()
        if not href or href.startswith("data:"):
            continue
        if rel & {"apple-touch-icon", "apple-touch-icon-precomposed"}:
            kind = 0
        elif "icon" in rel:
            kind = 1
        else:
            continue
        url = urljoin(base_url, href)
        if urlsplit(url).scheme in ("http", "https"):
            found.append((kind, -_size(a.get("sizes") or "", href), url))
    out: List[str] = []
    for _, _, url in sorted(found):
        if url not in out:
            out.append(url)
    fav = urljoin(base_url, "/favicon.ico")
    if fav not in out:
        out.append(fav)
    return out


def sniff(data: bytes) -> Optional[str]:
    """The image kind the bytes start with (png, jpg, gif, webp, ico) or None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:4] == b"\x00\x00\x01\x00":
        return "ico"
    return None


def validate(content_type: str, data: bytes) -> Optional[str]:
    """The file extension to save the image under, or None if it is not an acceptable image."""
    ctype = (content_type or "").split(";")[0].strip().lower()
    ext = CONTENT_TYPES.get(ctype)
    if not ext or not data or len(data) > MAX_BYTES:
        return None
    if ext == "svg":
        text = data.decode("utf-8", "replace")
        if "<svg" not in text[:2048].lower() or SVG_UNSAFE_RE.search(text):
            return None
        return "svg"
    return sniff(data)  # servers often label a PNG favicon image/x-icon: trust the bytes for the extension


# --- network -------------------------------------------------------------------------------------------

def _download(client: Any, url: str, limit: int, truncate: bool) -> Optional[Tuple[str, bytes, str]]:
    """(content type, body, final URL) for a 200 response, or None. Bodies over `limit` are cut
    (truncate=True) or rejected."""
    with client.stream("GET", url, timeout=TIMEOUT) as r:
        if r.status_code != 200:
            return None
        buf = bytearray()
        for chunk in r.iter_bytes():
            buf += chunk
            if len(buf) > limit:
                if not truncate:
                    return None
                del buf[limit:]
                break
        return r.headers.get("content-type", ""), bytes(buf), str(r.url)


def _on_site(url: str, domain: str, base: str) -> bool:
    """True for a URL on the company's own site (its domain, a subdomain, or the homepage's final host)."""
    host = (urlsplit(url).hostname or "").lower()
    d = domain.lower()
    return host == d or host.endswith("." + d) or host == (urlsplit(base).hostname or "").lower()


def fetch_icon(client: Any, robots: Any, domain: str, deadline: float) -> Optional[Tuple[str, bytes]]:
    """(extension, bytes) of the best acceptable icon for a domain, or None. robots.txt is checked for every
    URL on the company's own site; an icon the (allowed) homepage links to on another host, such as an asset
    CDN, is fetched like a browser rendering that page would, without a robots check (CDNs often answer
    /robots.txt with 403, which RobotsCache reads as disallow-all)."""
    home = f"https://{domain}/"
    base, html, got = home, "", None
    hosts = [domain] if domain.startswith("www.") else [domain, "www." + domain]
    for host in hosts:  # some bare domains have no server at all (getpostman.com): try www. only then
        url = f"https://{host}/"
        try:
            got = _download(client, url, MAX_HTML, truncate=True) if robots.allowed(client, url) else None
        except httpx.TransportError:
            continue
        except Exception:
            pass
        base = url
        break
    if got:
        ctype, body, base = got
        if "html" in ctype.lower():
            html = body.decode("utf-8", "replace")
    for url in icon_candidates(html, base)[:MAX_CANDIDATES]:
        if time.monotonic() > deadline:
            return None
        try:
            if _on_site(url, domain, base) and not robots.allowed(client, url):
                continue
            got = _download(client, url, MAX_BYTES, truncate=False)
        except Exception:
            continue
        if got:
            ext = validate(got[0], got[1])
            if ext:
                return ext, got[1]
    return None


# --- cache ---------------------------------------------------------------------------------------------

def _load_index(cache: Path) -> Dict[str, Dict[str, Any]]:
    try:
        data = json.loads((cache / INDEX).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _fresh(entry: Optional[Dict[str, Any]], domain: str, cache: Path, today: date) -> bool:
    if not entry or entry.get("dom") != domain:
        return False
    try:
        age = (today - date.fromisoformat(entry.get("date") or "")).days
    except ValueError:
        return False
    if not 0 <= age < (CACHE_DAYS if entry.get("file") else MISS_DAYS):
        return False
    if not entry.get("file") and entry.get("v") != FETCHER:
        return False
    return entry.get("file") is None or (cache / entry["file"]).is_file()


def _store(cache: Path, slug: str, result: Optional[Tuple[str, bytes]]) -> Optional[str]:
    for old in cache.glob(f"{slug}.*"):
        if old.name != INDEX:
            old.unlink(missing_ok=True)
    if not result:
        return None
    name = f"{slug}.{result[0]}"
    (cache / name).write_bytes(result[1])
    return name


MANUAL_TYPES = {"png": "image/png", "svg": "image/svg+xml", "jpg": "image/jpeg", "webp": "image/webp",
                "ico": "image/x-icon", "gif": "image/gif"}


def manual_logos(manual_dir: Optional[Path]) -> Dict[str, Tuple[str, bytes]]:
    """{slug: (ext, bytes)} for the valid files in manual_dir (see module doc); invalid ones are skipped."""
    found: Dict[str, Tuple[str, bytes]] = {}
    if not manual_dir or not manual_dir.is_dir():
        return found
    for f in sorted(manual_dir.iterdir()):
        slug, _, ext = f.name.rpartition(".")
        if not re.fullmatch(r"[a-z0-9-]+", slug) or ext.lower() not in MANUAL_TYPES:
            continue
        try:
            data = f.read_bytes()
        except OSError:
            continue
        kind = validate(MANUAL_TYPES[ext.lower()], data)
        if kind:
            found[slug] = (kind, data)
        else:
            print(f"logos: skipping {f}: not a valid image (or over {MAX_BYTES} bytes)")
    return found


def fetch_logos(companies: Sequence[Dict[str, Any]], cache_dir: str, out_dir: str, client: Any = None,
                today: Optional[date] = None, deadline_s: float = DEADLINE,
                manual_dir: Optional[str] = "registry/logos") -> Dict[str, str]:
    """Refresh stale cache entries, rebuild out_dir/logos/ and return {slug: "logos/<file>"}. Never raises."""
    try:
        return _fetch_logos(companies, Path(cache_dir), Path(out_dir), client, today, deadline_s,
                            manual_logos(Path(manual_dir)) if manual_dir else {})
    except Exception as e:  # a logo problem must never break the homepage data
        print(f"logos: {type(e).__name__}: {e}")
        return {}


def _fetch_logos(companies: Sequence[Dict[str, Any]], cache: Path, out: Path, client: Any,
                 today: Optional[date], deadline_s: float,
                 manual: Dict[str, Tuple[str, bytes]]) -> Dict[str, str]:
    from pipeline.discovery.sitescan import RobotsCache
    from pipeline.fetch import USER_AGENT

    today = today or datetime.now(timezone.utc).date()
    cache.mkdir(parents=True, exist_ok=True)
    index = _load_index(cache)
    todo = [c for c in companies if c.get("dom") and c["k"] not in manual and not _fresh(index.get(c["k"]), c["dom"], cache, today)]
    deadline = time.monotonic() + deadline_s
    lock = threading.Lock()
    own_client = client is None
    if own_client:
        client = LimitedClient(httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True),
                               HostLimiter(1.0))
    robots = RobotsCache()

    stopped = threading.Event()

    def work(c: Dict[str, Any]) -> None:
        if time.monotonic() > deadline or stopped.is_set():
            return
        try:
            result = fetch_icon(client, robots, c["dom"], deadline)
        except Exception:
            result = None
        if time.monotonic() > deadline and result is None:
            return  # cut short: try again next run rather than caching "none"
        with lock:
            if stopped.is_set():
                return
            index[c["k"]] = {"dom": c["dom"], "v": FETCHER, "date": today.isoformat(), "file": _store(cache, c["k"], result)}

    pool = ThreadPoolExecutor(max_workers=WORKERS)
    futures: List[Any] = []
    try:
        futures = [pool.submit(work, c) for c in todo]
        wait(futures, timeout=max(0.0, deadline_s))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        with lock:
            stopped.set()  # late workers store nothing from here on
            snapshot = dict(index)
        if own_client and not any(f.running() for f in futures):
            client.close()

    with lock:
        tmp = cache / (INDEX + ".tmp")
        tmp.write_text(json.dumps(snapshot, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, cache / INDEX)

    dest = out / "logos"
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    got: Dict[str, str] = {}
    for c in companies:
        if c["k"] in manual:
            ext, data = manual[c["k"]]
            (dest / f"{c['k']}.{ext}").write_bytes(data)
            got[c["k"]] = f"logos/{c['k']}.{ext}"
            continue
        entry = snapshot.get(c["k"])
        if c.get("dom") and _fresh(entry, c["dom"], cache, today) and entry.get("file"):
            shutil.copyfile(cache / entry["file"], dest / entry["file"])
            got[c["k"]] = f"logos/{entry['file']}"
    print(f"logos: {len(todo)} fetched this run, {len(got)} of {len(companies)} companies have a logo")
    return got
