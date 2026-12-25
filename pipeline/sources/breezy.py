from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import is_remote

ATS = "breezy"
API = "https://{token}.breezy.hr/json"


def _loc(j: dict) -> str:
    loc = j.get("location") or {}
    if isinstance(loc, str):
        return loc
    name = loc.get("name")
    if name:
        return name
    country = loc.get("country")
    country = country.get("name", "") if isinstance(country, dict) else (country or "")
    return ", ".join(p for p in (loc.get("city"), country) if p)


def parse(data: list, company: str) -> List[RawJob]:
    if not isinstance(data, list):
        raise ValueError("unexpected Breezy payload")
    out = []
    for j in data:
        if not isinstance(j, dict):
            continue
        loc = _loc(j)
        remote = bool((j.get("location") or {}).get("is_remote")) if isinstance(j.get("location"), dict) else False
        out.append(RawJob(company=company, title=(j.get("name") or "").strip(), location=loc,
                          url=j.get("url", ""), source="breezy",
                          remote=remote or is_remote(loc)))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    r.raise_for_status()
    return parse(r.json(), company)
