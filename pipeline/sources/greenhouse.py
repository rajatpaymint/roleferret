from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import html_to_text, is_remote

ATS = "greenhouse"
API = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"


def parse(data: dict, company: str) -> List[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("unexpected Greenhouse payload")
    out = []
    for j in data.get("jobs") or []:
        loc = (j.get("location") or {}).get("name", "") or ""
        out.append(RawJob(
            company=company,
            title=(j.get("title") or "").strip(),
            location=loc,
            url=j.get("absolute_url", ""),
            source="greenhouse",
            description=html_to_text(j.get("content", "")),
            remote=is_remote(loc),
        ))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    r.raise_for_status()
    return parse(r.json(), company)
