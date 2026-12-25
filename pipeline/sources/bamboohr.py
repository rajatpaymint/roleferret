from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import is_remote

ATS = "bamboohr"
API = "https://{token}.bamboohr.com/careers/list"
JOB_URL = "https://{token}.bamboohr.com/careers/{id}"


def parse(data: dict, token: str, company: str) -> List[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("unexpected BambooHR payload")
    out = []
    for j in data.get("result") or []:
        if not isinstance(j, dict) or not j.get("id"):
            continue
        loc = j.get("location") or {}
        parts = [loc.get("city"), loc.get("state")] if isinstance(loc, dict) else [str(loc)]
        ats = j.get("atsLocation")
        if isinstance(ats, dict) and ats.get("country"):
            parts.append(ats["country"])
        elif isinstance(loc, dict) and loc.get("country"):
            parts.append(loc["country"])
        loc_s = ", ".join(p for p in parts if p)
        out.append(RawJob(company=company, title=(j.get("jobOpeningName") or "").strip(), location=loc_s,
                          url=JOB_URL.format(token=token, id=j.get("id")), source="bamboohr",
                          remote=bool(j.get("isRemote")) or is_remote(loc_s)))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    r.raise_for_status()
    return parse(r.json(), token, company)
