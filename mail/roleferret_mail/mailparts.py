"""Shared helpers for alert-email parsers: decode MIME parts and collect link texts from HTML."""
from __future__ import annotations

import re
from dataclasses import dataclass
from email.message import Message
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote


@dataclass
class ParsedJob:
    """One job found in an alert email. `url` is the canonical posting URL."""
    company: str
    title: str
    location: str
    url: str
    remote: bool = False


def part_text(msg: Message, ctype: str) -> str:
    """The first non-attachment part of the given content type, decoded to str ('' if none)."""
    for part in msg.walk():
        if part.get_content_type() != ctype or part.get_content_disposition() == "attachment":
            continue
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        try:
            return payload.decode(part.get_content_charset() or "utf-8", "replace")
        except LookupError:
            return payload.decode("utf-8", "replace")
    return ""


def clean(text: str) -> str:
    """Collapse all whitespace (including non-breaking spaces) to single spaces."""
    return " ".join((text or "").split())


class _Anchors(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: List[Tuple[str, List[str]]] = []
        self.out: List[Tuple[str, List[str]]] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head"):
            self.skip += 1
        elif tag == "a":
            self.stack.append((dict(attrs).get("href") or "", []))

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head"):
            self.skip = max(0, self.skip - 1)
        elif tag == "a" and self.stack:
            self.out.append(self.stack.pop())

    def handle_data(self, data):
        text = clean(data)
        if text and self.stack and not self.skip:
            self.stack[-1][1].append(text)

    def close(self):
        super().close()
        while self.stack:
            self.out.append(self.stack.pop())


def anchors(html: str) -> List[Tuple[str, List[str]]]:
    """Every <a> in document order (by closing tag) as (href, [text chunks inside it])."""
    p = _Anchors()
    try:
        p.feed(html or "")
        p.close()
    except Exception:
        pass
    return p.out


def grouped(html: str, key_fn) -> "Dict[str, Tuple[str, List[str]]]":
    """Group anchors by key_fn(href) (None = ignore). Returns key -> (first href, unique chunks in order),
    preserving first-seen key order."""
    out: Dict[str, Tuple[str, List[str]]] = {}
    for href, chunks in anchors(html):
        key = key_fn(href)
        if not key:
            continue
        first, acc = out.setdefault(key, (href, []))
        for c in chunks:
            if c not in acc:
                acc.append(c)
    return out


_CL0 = re.compile(r"/CL0/(.+?)/\d+/[0-9a-f]{16}-", re.I)


def unwrap_redirect(href: str) -> str:
    """Unwrap an Amazon-SES style click-tracking link (…/CL0/<urlencoded target>/1/<id>/…) to its target."""
    m = _CL0.search(href or "")
    return unquote(m.group(1)) if m else (href or "")


_MODE = re.compile(r"\s*\((remote|on-site|onsite|hybrid)\)\s*$", re.I)


def split_mode(location: str) -> Tuple[str, Optional[str]]:
    """'Mumbai (Remote)' -> ('Mumbai', 'remote'); no suffix -> (location, None)."""
    m = _MODE.search(location or "")
    if not m:
        return (location or "").strip(), None
    return location[:m.start()].strip(), m.group(1).lower()
