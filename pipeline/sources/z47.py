from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import is_remote

ATS = "z47"
API = "https://careers-api.z47.com/jobs.json"


def parse(data: dict) -> List[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("unexpected Z47 payload")
    out = []
    for j in data.get("jobs") or []:
        if not isinstance(j, dict):
            continue
        company = "Z47" if j.get("type") == "Z47" else (j.get("company") or "Z47")
        loc = j.get("location") or ""
        wp = j.get("workplace") or ""
        out.append(RawJob(company=company, title=(j.get("title") or "").strip(), location=loc,
                          url=j.get("url", ""), source="z47:Z47", remote=is_remote(loc, wp)))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    # token is ignored: one global feed (the firm's own roles plus portfolio roles).
    r = client.get(API, timeout=20)
    r.raise_for_status()
    return parse(r.json())
