from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import html_to_text, is_remote

ATS = "freshteam"
API = "https://{token}.freshteam.com/hire/widgets/jobs.json"


def parse(data: dict, company: str) -> List[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("unexpected Freshteam payload")
    branches = {b.get("id"): b for b in data.get("branches") or [] if isinstance(b, dict)}
    out = []
    for j in data.get("jobs") or []:
        if not isinstance(j, dict) or j.get("deleted"):
            continue
        b = branches.get(j.get("branch_id")) or {}
        loc = b.get("location") or ", ".join(
            p for p in (b.get("city"), b.get("state"), b.get("country_code")) if p)
        remote = bool(j.get("remote"))
        if remote and "remote" not in loc.lower():
            loc = (loc + " (Remote)").strip()
        out.append(RawJob(
            company=company,
            title=(j.get("title") or "").strip(),
            location=loc,
            url=j.get("url", ""),
            source="freshteam",
            description=html_to_text(j.get("description", "")),
            remote=remote or is_remote(loc),
        ))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    if r.status_code == 404:
        raise ValueError("freshteam: unknown slug '%s'" % token)
    r.raise_for_status()
    if not r.text.lstrip().startswith("{"):
        raise ValueError("freshteam: HTML response, no such board '%s'" % token)
    return parse(r.json(), company)
