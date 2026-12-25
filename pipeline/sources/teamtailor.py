from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import html_to_text, is_remote

ATS = "teamtailor"
API = "https://{token}.teamtailor.com/jobs.rss"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _locations(item: ET.Element) -> str:
    names = []
    for el in item.iter():
        if _local(el.tag) == "location":
            parts = {_local(c.tag): (c.text or "").strip() for c in el}
            if parts:
                names.append(parts.get("name") or ", ".join(p for p in (parts.get("city"), parts.get("country")) if p))
            elif (el.text or "").strip():
                names.append(el.text.strip())
    return "; ".join(n for n in names if n)


def parse(xml_text, company: str) -> List[RawJob]:
    raw = xml_text if isinstance(xml_text, (bytes, bytearray)) else str(xml_text).encode("utf-8", "replace")
    head = raw.upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise ValueError("unexpected Teamtailor payload: DOCTYPE/ENTITY not allowed")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise ValueError("unexpected Teamtailor payload: %s" % e)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        loc = _locations(item)
        remote = (item.findtext("{*}remoteStatus") or "").strip().lower() in ("fully", "hybrid", "remote")
        out.append(RawJob(company=company, title=title, location=loc,
                          url=(item.findtext("link") or "").strip(), source="teamtailor",
                          description=html_to_text(item.findtext("description")),
                          remote=remote or is_remote(loc)))
    return out


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    r.raise_for_status()
    return parse(r.content, company)
