from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import html_to_text, is_remote

ATS = "recruitee"
API = "https://{token}.recruitee.com/api/offers/"


def parse(data: dict, company: str) -> List[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("unexpected Recruitee payload")
    out = []
    for j in data.get("offers") or []:
        if not isinstance(j, dict):
            continue
        loc = j.get("location") or ", ".join(p for p in (j.get("city"), j.get("country")) if p)
        desc = " ".join(x for x in (html_to_text(j.get("description", "")), html_to_text(j.get("requirements", ""))) if x)
        out.append(RawJob(
            company=company,
            title=(j.get("title") or "").strip(),
            location=loc,
            url=j.get("careers_url", ""),
            source="recruitee",
            description=desc,
            remote=bool(j.get("remote")) or is_remote(loc),
        ))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    if r.status_code == 404:
        raise ValueError("recruitee: unknown slug '%s'" % token)
    r.raise_for_status()
    return parse(r.json(), company)
