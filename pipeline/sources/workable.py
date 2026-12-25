from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import html_to_text, is_remote

ATS = "workable"
API = "https://apply.workable.com/api/v1/widget/accounts/{token}"


def parse(data: dict, company: str, token: str) -> List[RawJob]:
    if not isinstance(data, dict) or "jobs" not in data:
        raise ValueError("unexpected Workable payload")
    out = []
    for j in data.get("jobs") or []:
        if not isinstance(j, dict):
            continue
        loc = ", ".join(p for p in (j.get("city"), j.get("state"), j.get("country")) if p)
        url = j.get("url") or ("https://apply.workable.com/%s/j/%s/" % (token, j.get("shortcode", "")))
        out.append(RawJob(
            company=company or data.get("name", ""),
            title=(j.get("title") or "").strip(),
            location=loc,
            url=url,
            source="workable",
            description=html_to_text(j.get("description", "")),
            remote=bool(j.get("telecommuting")) or is_remote(loc),
        ))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    if r.status_code == 404:
        raise ValueError("workable: unknown account '%s'" % token)
    r.raise_for_status()
    return parse(r.json(), company, token)
