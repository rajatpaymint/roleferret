from __future__ import annotations

import html
import json
import re
from typing import List, Optional

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import html_to_text, is_remote

ATS = "zoho"
HOSTS = ["{slug}.zohorecruit.in", "{slug}.zohorecruit.com"]
_INPUT = re.compile(r"<input\b[^>]*>", re.I | re.S)
_VALUE = re.compile(r'\bvalue="([^"]*)"')


def _extract(page: str) -> Optional[list]:
    for tag in _INPUT.findall(page):
        if re.search(r'\bid="jobs"', tag):
            m = _VALUE.search(tag)
            if m:
                data = json.loads(html.unescape(m.group(1)))
                return data if isinstance(data, list) else None
    return None


def parse(data: list, company: str, host: str) -> List[RawJob]:
    if not isinstance(data, list):
        raise ValueError("unexpected Zoho payload")
    out = []
    for j in data:
        if not isinstance(j, dict):
            continue
        if j.get("Publish") is False and not j.get("Keep_on_Career_Site"):
            continue
        loc = ", ".join(p for p in (j.get("City"), j.get("Country")) if p)
        url = j.get("Job_URL") or j.get("Url") or j.get("url") or "https://%s/jobs/Careers/%s" % (host, j.get("id", ""))
        out.append(RawJob(
            company=company,
            title=(j.get("Posting_Title") or j.get("Job_Opening_Name") or "").strip(),
            location=loc,
            url=url,
            source="zoho",
            description=html_to_text(j.get("Job_Description", "")),
            remote=bool(j.get("Remote_Job")) or is_remote(loc),
        ))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    for tpl in HOSTS:
        host = tpl.format(slug=token)
        try:
            r = client.get("https://%s/jobs/Careers" % host, timeout=20)
        except httpx.HTTPError:
            continue
        if r.status_code != 200:
            continue
        data = _extract(r.text)
        if data is not None:
            return parse(data, company, host)
    raise ValueError("zoho: no careers page for '%s'" % token)
