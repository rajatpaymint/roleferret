"""Wellfound (formerly AngelList Talent) job digests. UNVERIFIED: this follows the publicly
known digest shape; corrections from real digests (shared as synthetic samples) are welcome.

Assumed shape: job links to wellfound.com/jobs/<id>-<slug> or wellfound.com/company/<co>/jobs/<id>-<slug>
(possibly behind a click-tracking redirect), with the title, the company and a "Location · Salary"-style
line as text near the link. Returns [] when nothing matches, never raises on odd input.
"""
from __future__ import annotations

import re
from email.message import Message
from typing import List, Optional
from urllib.parse import parse_qs, unquote, urlsplit

from roleferret_mail.mailparts import ParsedJob, clean, grouped, part_text, unwrap_redirect

SOURCE = "wellfound"
VERIFIED = False
_JOB = re.compile(r"^(?:/company/([a-z0-9-]+))?/jobs/(\d+)(?:-([a-z0-9-]+))?/?$", re.I)
_HOSTS = ("wellfound.com", "angel.co")
_MONEY = re.compile(r"[$₹€£]|\d+k\b|equity|lpa", re.I)


def _target(href: str) -> str:
    href = unwrap_redirect(href)
    try:
        u = urlsplit(href)
    except ValueError:
        return ""
    for k in ("url", "u", "redirect", "target"):  # generic ?url=<target> redirects
        v = parse_qs(u.query).get(k)
        if v and any(h in v[0] for h in _HOSTS):
            return unquote(v[0])
    return href


def _match(href: str):
    try:
        u = urlsplit(_target(href))
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in _HOSTS):
        return None
    return _JOB.match(u.path or "")


def _key(href: str) -> Optional[str]:
    m = _match(href)
    return m.group(2) if m else None


def parse(msg: Message) -> List[ParsedJob]:
    try:
        return _parse(msg)
    except Exception:
        return []


def _parse(msg: Message) -> List[ParsedJob]:
    jobs: List[ParsedJob] = []
    for job_id, (href, chunks) in grouped(part_text(msg, "text/html"), _key).items():
        m = _match(href)
        co_slug, slug = (m.group(1) or ""), (m.group(3) or "")
        chunks = [c for c in chunks if c.lower() not in ("apply", "view job", "view", "learn more", "save")]
        if not chunks:
            continue
        title = clean(chunks[0])
        company, location = "", ""
        for c in chunks[1:]:
            if "·" in c or "•" in c:
                if not location:
                    first = re.split(r"[·•]", c)[0].strip()
                    location = "" if _MONEY.search(first) else first
            elif not company and not _MONEY.search(c):
                company = clean(re.sub(r"^at\s+", "", c, flags=re.I))
        if not company and co_slug:
            company = co_slug.replace("-", " ").title()
        if not (title and company):
            continue
        text = " ".join(chunks).lower()
        remote = "remote" in text
        url = f"https://wellfound.com/jobs/{job_id}" + (f"-{slug}" if slug else "")
        jobs.append(ParsedJob(company=company, title=title, location=location or ("Remote" if remote else ""),
                           url=url, remote=remote))
    return jobs
