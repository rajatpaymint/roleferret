from __future__ import annotations

import html as _html
import re
from html.parser import HTMLParser
from typing import Callable, Dict, List, Optional

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import is_remote

ATS = "careers_diff"

BLUME_URL = "https://blume.vc/work-with-us"
ANTLER_URL = "https://antler.applytojob.com/apply"
TOGETHER_URL = "https://www.together.fund/careers"


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")).strip()


def parse_blume(page: str, company: str = "Blume Ventures") -> List[RawJob]:
    start = page.find('id="current-openings"')
    if start < 0:
        return []
    end = page.find("If you do not see a role", start)
    block = page[start:end if end > 0 else len(page)]
    # Sections start at a richtext div; the title is its first <strong>; the apply link follows it.
    out: List[RawJob] = []
    pos = 0
    for m in re.finditer(r"<p>\s*<strong>(.*?)</strong>\s*</p>", block, re.S):
        if m.start() < pos:
            continue
        title = _clean(m.group(1))
        nxt = re.search(r"<p>\s*<strong>", block[m.end():])
        scope = block[m.end(): m.end() + nxt.start()] if nxt else block[m.end():]
        a = re.search(r'<a\b[^>]*?href="([^"]+)"[^>]*aria-label="Apply here!', scope) or \
            re.search(r'<a\b[^>]*aria-label="Apply here![^>]*?href="([^"]+)"', scope)
        if not title:
            continue
        url = _html.unescape(a.group(1)) if a else BLUME_URL
        out.append(RawJob(company=company, title=title, location="", url=url, source="careers_diff:%s" % company))
        pos = m.end() + (a.end() if a else 0)
    return out


class _Jazz(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.jobs: List[dict] = []
        self._in_h3 = False
        self._a: Optional[dict] = None
        self._li_marker = False
        self._loc: Optional[List[str]] = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "h3" and "list-group-item-heading" in cls:
            self._in_h3 = True
        elif tag == "a" and self._in_h3:
            self._a = {"url": a.get("href", ""), "title": []}
            self.jobs.append(self._a)
        elif tag == "i" and "fa-map-marker" in cls and self.jobs:
            self._loc = []

    def handle_endtag(self, tag):
        if tag == "h3":
            self._in_h3 = False
            self._a = None
        elif tag == "li" and self._loc is not None:
            if self.jobs and "loc" not in self.jobs[-1]:
                self.jobs[-1]["loc"] = " ".join("".join(self._loc).split())
            self._loc = None

    def handle_data(self, data):
        if self._in_h3 and self._a is not None:
            self._a["title"].append(data)
        elif self._loc is not None:
            self._loc.append(data)


def parse_antler(page: str, company: str = "Antler") -> List[RawJob]:
    p = _Jazz()
    p.feed(page)
    out = []
    for j in p.jobs:
        title = " ".join("".join(j["title"]).split())
        if not title:
            continue
        loc = j.get("loc", "")
        out.append(RawJob(company=company, title=title, location=loc, url=j["url"],
                          source="careers_diff:%s" % company, remote=is_remote(loc)))
    return out


def parse_together(page: str, company: str = "Together Fund") -> List[RawJob]:
    """The page embeds a placeholder iframe (sample.clas.ufl.edu). Emit nothing until it changes."""
    srcs = re.findall(r'<iframe[^>]*\bsrc="([^"]*)"', page)
    if not srcs or any("sample.clas.ufl.edu" in s for s in srcs):
        return []
    return [RawJob(company=company, title="Careers page updated — check manually", location="",
                   url=TOGETHER_URL, source="careers_diff:%s" % company)]


SITES: Dict[str, tuple] = {
    "blume": (BLUME_URL, parse_blume, "Blume Ventures"),
    "antler_jazzhr": (ANTLER_URL, parse_antler, "Antler"),
    "together": (TOGETHER_URL, parse_together, "Together Fund"),
}


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    if token not in SITES:
        raise ValueError("unknown careers_diff site key: %s" % token)
    url, parser, firm = SITES[token]
    r = client.get(url, timeout=20)
    r.raise_for_status()
    return parser(r.text, firm)
