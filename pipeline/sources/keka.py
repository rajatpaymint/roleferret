from __future__ import annotations

import re
from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import html_to_text, is_remote

ATS = "keka"
BASE = "https://{sub}.keka.com"
API = BASE + "/careers/api/jobs/default/active"
EMBED = BASE + "/careers/api/embedjobs/default/active/{uuid}"
JOB_URL = BASE + "/careers/jobdetails/{id}"


def parse(data: list, company: str, sub: str) -> List[RawJob]:
    if not isinstance(data, list):
        raise ValueError("unexpected Keka payload")
    out = []
    for j in data:
        if not isinstance(j, dict):
            continue
        locs = []
        for l in j.get("jobLocations") or []:
            if not isinstance(l, dict):
                continue
            part = ", ".join(p for p in (l.get("city"), l.get("countryName")) if p)
            if part and part not in locs:
                locs.append(part)
        loc = "; ".join(locs)
        out.append(RawJob(
            company=company,
            title=html_to_text(j.get("title") or ""),
            location=loc,
            url=JOB_URL.format(sub=sub, id=j.get("id", "")),
            source="keka",
            description=html_to_text(j.get("description", "")),
            remote=is_remote(loc, j.get("title")),
        ))
    return out


def _check(r: httpx.Response, sub: str) -> None:
    if r.status_code in (301, 302, 303, 307, 308):
        raise ValueError("keka: no tenant '%s'" % sub)
    if r.status_code in (403, 500):
        raise ValueError("keka: careers portal disabled for '%s'" % sub)
    r.raise_for_status()


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(sub=token), timeout=20, follow_redirects=False)
    _check(r, token)
    try:
        data = r.json()
    except ValueError:
        data = None
    if isinstance(data, list):
        return parse(data, company, token)
    # fallback: embed widget uuid from the careers page
    page = client.get(BASE.format(sub=token) + "/careers/", timeout=20, follow_redirects=True)
    page.raise_for_status()
    m = re.search(r"/ats/documents/([0-9a-fA-F-]{36})/", page.text)
    if not m:
        raise ValueError("keka: no job list for '%s'" % token)
    r2 = client.get(EMBED.format(sub=token, uuid=m.group(1)), timeout=20)
    _check(r2, token)
    return parse(r2.json(), company, token)
