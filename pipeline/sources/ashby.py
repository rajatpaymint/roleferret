from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import is_remote

ATS = "ashby"
API = "https://api.ashbyhq.com/posting-api/job-board/{token}"


def parse(data: dict, company: str) -> List[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("unexpected Ashby payload")
    out = []
    for j in data.get("jobs") or []:
        if j.get("isListed") is False:
            continue
        loc = j.get("location", "") or ""
        extra = []
        for s in j.get("secondaryLocations") or []:
            name = s.get("location") if isinstance(s, dict) else s
            if name:
                extra.append(str(name))
        if extra:
            loc = "; ".join([x for x in [loc] + extra if x])
        out.append(RawJob(
            company=company,
            title=(j.get("title") or "").strip(),
            location=loc,
            url=j.get("jobUrl", ""),
            source="ashby",
            description=j.get("descriptionPlain", "") or "",
            remote=bool(j.get("isRemote")) or is_remote(loc),
        ))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    r.raise_for_status()
    return parse(r.json(), company)
