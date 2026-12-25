from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import is_remote

MAX_PAGES = 50
ATS = "smartrecruiters"
API = "https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100&offset={offset}"
JOB_URL = "https://jobs.smartrecruiters.com/{token}/{id}"


def parse(data: dict, company: str, token: str) -> List[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("unexpected SmartRecruiters payload")
    out = []
    for j in data.get("content") or []:
        if not isinstance(j, dict):
            continue
        loc_d = j.get("location") or {}
        full = ", ".join(p.strip() for p in (loc_d.get("fullLocation") or "").split(",") if p.strip())
        loc = full or ", ".join(p for p in (loc_d.get("city"), loc_d.get("country")) if p)
        out.append(RawJob(
            company=company or (j.get("company") or {}).get("name", ""),
            title=(j.get("name") or "").strip(),
            location=loc,
            url=JOB_URL.format(token=token, id=j.get("id", "")),
            source="smartrecruiters",
            description="",
            remote=bool(loc_d.get("remote")) or is_remote(loc),
        ))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    out: List[RawJob] = []
    offset = 0
    for _ in range(MAX_PAGES):
        r = client.get(API.format(token=token, offset=offset), timeout=20)
        if r.status_code == 404:
            raise ValueError("smartrecruiters: unknown company '%s'" % token)
        r.raise_for_status()
        data = r.json()
        page = parse(data, company, token)
        out.extend(page)
        total = data.get("totalFound") or 0
        offset += 100
        if not page or offset >= total:
            break
    return out
