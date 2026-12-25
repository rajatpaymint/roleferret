from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import is_remote

ATS = "rippling"
API = "https://api.rippling.com/platform/api/ats/v1/board/{token}/jobs"


def parse(data: list, company: str) -> List[RawJob]:
    if not isinstance(data, list):
        raise ValueError("unexpected Rippling payload")
    out = []
    for j in data:
        if not isinstance(j, dict):
            continue
        wl = j.get("workLocation") or {}
        loc = (wl.get("label") if isinstance(wl, dict) else str(wl)) or ""
        out.append(RawJob(company=company, title=(j.get("name") or "").strip(), location=loc,
                          url=j.get("url", ""), source="rippling", description="",
                          remote=is_remote(loc)))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    r.raise_for_status()
    return parse(r.json(), company)
