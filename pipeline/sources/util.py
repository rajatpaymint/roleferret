from __future__ import annotations

import html
import re
from typing import Optional


def html_to_text(s: Optional[str]) -> str:
    # Greenhouse content is HTML-escaped HTML, so unescape before stripping tags and again after.
    text = html.unescape(s or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def is_remote(*parts: Optional[str]) -> bool:
    return any("remote" in (p or "").lower() for p in parts)
