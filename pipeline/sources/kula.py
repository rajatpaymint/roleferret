from __future__ import annotations

import html as _html
import re
from typing import List
from urllib.parse import urljoin

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import is_remote

ATS = "kula"
BASE = "https://careers.kula.ai/"

_CARD = re.compile(r'<div class="chakra-card')
_HREF = re.compile(r'href="(/([\w.-]+)/(\d+)-([^"?#]*))"')
_P = re.compile(r"<p[^>]*>(.*?)</p>", re.S)


def _txt(s: str) -> str:
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S)
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _parse_accordion(page: str, token: str, company: str) -> List[RawJob]:
    """Accordion layout: <p>title</p><p>Dept • Location • Type • Mode</p><a href=...> (grouped by department)."""
    page = re.sub(r"<button.*?</button>|<style.*?</style>|<svg.*?</svg>", " ", page, flags=re.S)
    out: List[RawJob] = []
    seen = set()
    prev = 0
    for m in _HREF.finditer(page):
        seg, prev = page[prev:m.start()], m.end()
        if m.group(2).lower() != token.lower() or m.group(3) in seen:
            continue
        seen.add(m.group(3))
        ps = [p for p in (_txt(x) for x in _P.findall(seg)) if p]
        title = ps[-2] if len(ps) >= 2 else m.group(4).replace("-", " ").title()
        parts = [x.strip() for x in ps[-1].split("\u2022")] if len(ps) >= 2 else []
        loc = parts[1] if len(parts) >= 2 else ""
        out.append(RawJob(company=company, title=title, location=loc,
                          url=urljoin(BASE, m.group(1)), source="kula", remote=is_remote(loc)))
    return out


def parse(page: str, token: str, company: str) -> List[RawJob]:
    """Job cards: <p> title, <p> location, <a href="/<slug>/<id>-<title-slug>">. Anchor text is just 'Apply Now'.

    Some tenants use an accordion layout instead; that is the fallback."""
    out: List[RawJob] = []
    seen = set()
    for chunk in _CARD.split(page)[1:]:
        m = _HREF.search(chunk)
        if not m or m.group(2).lower() != token.lower() or m.group(3) in seen:
            continue
        seen.add(m.group(3))
        ps = [_txt(p) for p in _P.findall(chunk)]
        ps = [p for p in ps if p]
        title = ps[0] if ps else m.group(4).replace("-", " ").title()
        loc = ps[1] if len(ps) > 1 else ""
        out.append(RawJob(company=company, title=title, location=loc,
                          url=urljoin(BASE, m.group(1)), source="kula",
                          remote=is_remote(loc)))
    return out or _parse_accordion(page, token, company)


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(BASE + token, timeout=20)
    r.raise_for_status()
    return parse(r.text, token, company)
