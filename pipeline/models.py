from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RawJob:
    company: str
    title: str
    location: str
    url: str
    source: str
    description: str = ""
    remote: bool = False
    # Where the company takes applications (its ATS), when the source page is an aggregator
    # (Getro/Consider). `url` stays the user-facing page; this is only mined for boards.
    apply_url: str = ""


@dataclass
class Score:
    track: str
    score: int
    reason: str
