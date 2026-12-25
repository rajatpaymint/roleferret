"""Region filter for published jobs (spec §4.3): "india", "remote" or None (not published)."""
from __future__ import annotations

import re
from typing import Optional

from pipeline.models import RawJob
from pipeline.relevance import INDIA_TERMS, is_india

INDIA = "india"
REMOTE = "remote"
REMOTE_RE = re.compile(r"\b(?:remote|anywhere|worldwide|global|distributed)\b", re.I)


def classify(job: RawJob, board_region: str) -> Optional[str]:
    """India if the location names India or an Indian city/state; else remote if the job is flagged remote
    or its location says remote/anywhere/worldwide/global/distributed; else India when the board is an
    India board and the location is empty; else None (an onsite role outside India)."""
    loc = (job.location or "").strip()
    if loc and is_india(loc, INDIA_TERMS):
        return INDIA
    if job.remote or REMOTE_RE.search(loc):
        return REMOTE
    if not loc and (board_region or "").strip().lower() == INDIA:
        return INDIA
    return None
