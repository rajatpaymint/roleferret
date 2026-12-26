"""iimjobs emails: job alerts and application confirmations with "Recommended jobs for you".

Links go through Amazon SES click tracking (postoffice.iimjobs.com/CL0/<urlencoded target>/…); targets are iimjobs.com/j/<slug>-<id>.
A card holds the title and "Company · 15 - 25 Yrs · Location". The applied position itself has no job
link and is not returned.
"""
from __future__ import annotations

import re
from email.message import Message
from typing import List, Optional
from urllib.parse import urlsplit

from roleferret_mail.mailparts import ParsedJob, clean, grouped, part_text, unwrap_redirect

SOURCE = "iimjobs"
_JOB_PATH = re.compile(r"^/j/([a-z0-9][a-z0-9-]*-\d+)/?$", re.I)
_EXP = re.compile(r"^\d+\s*-\s*\d+\s*yrs?$|^\d+\+?\s*yrs?$", re.I)


def _slug(href: str) -> Optional[str]:
    target = unwrap_redirect(href)
    try:
        u = urlsplit(target)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host != "iimjobs.com" and not host.endswith(".iimjobs.com"):
        return None
    m = _JOB_PATH.match(u.path or "")
    return m.group(1).lower() if m else None


def canonical(slug: str) -> str:
    return f"https://www.iimjobs.com/j/{slug}"


def parse(msg: Message) -> List[ParsedJob]:
    jobs: List[ParsedJob] = []
    for slug, (_, chunks) in grouped(part_text(msg, "text/html"), _slug).items():
        sub_i = next((i for i, c in enumerate(chunks) if "·" in c), None)
        if sub_i is None or sub_i == 0:
            continue
        parts = [clean(p) for p in chunks[sub_i].split("·")]
        parts = [p for p in parts if p]
        company = parts[0] if parts else ""
        rest = [p for p in parts[1:] if not _EXP.match(p)]
        location = rest[-1] if rest else ""
        title = clean(chunks[sub_i - 1])
        if not (title and company):
            continue
        remote = "remote" in location.lower() or "remote" in title.lower()
        jobs.append(ParsedJob(company=company, title=title, location=location, url=canonical(slug), remote=remote))
    return jobs
