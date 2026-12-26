"""LinkedIn job emails: saved-search job alerts, "Jobs that match your profile" and "Top job picks" digests.

Each job card links to linkedin.com/comm/jobs/view/<id>; the HTML card holds the title and "Company · Location (Remote|On-site|Hybrid)". The plain-text part
(title / company / location lines before "View job: <url>") is the fallback when there is no usable HTML.
Non-job emails (invitations, "your job has been closed") yield [] because their cards lack a company line.
"""
from __future__ import annotations

import re
from email.message import Message
from typing import List, Optional

from roleferret_mail.mailparts import ParsedJob, clean, grouped, part_text, split_mode

SOURCE = "linkedin"
_JOB_ID = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(\d+)", re.I)
_SEP = " · "


def canonical(job_id: str) -> str:
    return f"https://www.linkedin.com/jobs/view/{job_id}/"


def _job_id(href: str) -> Optional[str]:
    m = _JOB_ID.search(href or "")
    return m.group(1) if m else None


def _make(job_id: str, title: str, company: str, location: str) -> Optional[ParsedJob]:
    title, company = clean(title), clean(company)
    loc, mode = split_mode(clean(location))
    if not (title and company):
        return None
    remote = mode == "remote" or loc.lower() == "remote"
    return ParsedJob(company=company, title=title, location=loc, url=canonical(job_id), remote=remote)


def _from_html(html: str) -> List[ParsedJob]:
    jobs: List[ParsedJob] = []
    for job_id, (_, chunks) in grouped(html, _job_id).items():
        sub_i = next((i for i, c in enumerate(chunks) if _SEP in c), None)
        if sub_i is None or sub_i == 0:
            continue  # no "Company · Location" line: not a job card (e.g. a closed-posting notice)
        company, _, location = chunks[sub_i].partition(_SEP)
        job = _make(job_id, chunks[sub_i - 1], company, location)
        if job:
            jobs.append(job)
    return jobs


def _from_text(text: str) -> List[ParsedJob]:
    jobs: List[ParsedJob] = []
    seen = set()
    chunk: List[str] = []
    for line in (text or "").splitlines():
        m = re.match(r"\s*View job:\s*(\S+)", line)
        if m:
            job_id = _job_id(m.group(1))
            if job_id and job_id not in seen:
                # groups of consecutive non-blank lines; the job is the first group of >= 3 lines with no URL
                groups: List[List[str]] = [[]]
                for c in chunk:
                    if c.strip():
                        groups[-1].append(c.strip())
                    elif groups[-1]:
                        groups.append([])
                for g in groups:
                    if len(g) >= 3 and not any("http" in x for x in g[:3]):
                        job = _make(job_id, g[0], g[1], g[2])
                        if job:
                            jobs.append(job)
                            seen.add(job_id)
                        break
            chunk = []
        elif re.match(r"\s*-{10,}\s*$", line):
            chunk = []
        else:
            chunk.append(line)
    return jobs


def parse(msg: Message) -> List[ParsedJob]:
    jobs = _from_html(part_text(msg, "text/html"))
    return jobs or _from_text(part_text(msg, "text/plain"))
