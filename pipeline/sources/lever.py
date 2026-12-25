from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import is_remote

ATS = "lever"
API = "https://api.lever.co/v0/postings/{token}?mode=json"


def parse(data: list, company: str) -> List[RawJob]:
    if not isinstance(data, list):
        raise ValueError("unexpected Lever payload")
    out = []
    for j in data:
        loc = (j.get("categories") or {}).get("location", "") or ""
        out.append(RawJob(
            company=company,
            title=(j.get("text") or "").strip(),
            location=loc,
            url=j.get("hostedUrl", ""),
            source="lever",
            description=j.get("descriptionPlain", "") or "",
            remote=(j.get("workplaceType") == "remote") or is_remote(loc),
        ))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    r.raise_for_status()
    return parse(r.json(), company)
