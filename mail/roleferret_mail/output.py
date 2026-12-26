"""Turn parsed alert emails into RoleFerret's compact job records and write the import file.

File: {"app": "roleferret-mail", "format": 1, "generated_at", "vocab_hash", "jobs": [record, ...]}. Each
record uses the site's compact keys (pipeline/features.py) with s = "e" (email) and v = the sender
("linkedin", "iimjobs" or "wellfound"). Only the title, company, location, link and email date are kept;
nothing else from an email is written.
"""
from __future__ import annotations

import email
import json
import os
import tempfile
from datetime import datetime, timezone
from email.message import Message
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from roleferret_mail import iimjobs, linkedin, wellfound
from roleferret_mail.features import job_id, load_vocab, region, term_ids, vocab_hash
from roleferret_mail.mailparts import ParsedJob

APP = "roleferret-mail"
FORMAT = 1
FILE_NAME = "roleferret-email-jobs.json"

# allowlist domain -> (sender name, parser)
PARSERS: Dict[str, Tuple[str, Callable[[Message], List[ParsedJob]]]] = {
    "linkedin.com": ("linkedin", linkedin.parse),
    "iimjobs.com": ("iimjobs", iimjobs.parse),
    "wellfound.com": ("wellfound", wellfound.parse),
    "angel.co": ("wellfound", wellfound.parse),
}


def record(job: ParsedJob, sender: str, day: str, vocab: Sequence[str],
           all_locations: bool = False) -> Optional[Dict[str, Any]]:
    """The compact record for one parsed job, or None when it is outside India and not remote (unless
    all_locations, which keeps it as "rm": the site has two regions and ranks by the location text)."""
    if not (job.title and job.company and job.url.startswith(("https://", "http://"))):
        return None
    g = region(job.location, job.remote)
    if g is None:
        if not all_locations:
            return None
        g = "rm"
    return {
        "i": job_id(job.url),
        "t": job.title,
        "c": job.company,
        "l": job.location,
        "r": 1 if job.remote else 0,
        "u": job.url,
        "s": "e",
        "v": sender,
        "g": g,
        "f": term_ids(job.title, vocab),
        "x": "",
        "d": day,
    }


class Collector:
    """Parses raw alert emails one by one (keeping only the records) and counts per sender."""

    def __init__(self, vocab: Optional[Sequence[str]] = None, all_locations: bool = False) -> None:
        self.vocab = list(vocab) if vocab is not None else load_vocab()
        self.all_locations = all_locations
        self.records: Dict[str, Dict[str, Any]] = {}
        self.emails = 0
        self.parse_errors = 0
        self.by_sender: Dict[str, Dict[str, int]] = {}

    def add(self, domain: str, when: Optional[datetime], raw: bytes) -> int:
        """Parse one email; returns how many jobs were kept from it. The raw bytes are not stored."""
        name, parse = PARSERS.get(domain, (domain, lambda m: []))
        self.emails += 1
        stats = self.by_sender.setdefault(name, {"emails": 0, "jobs": 0, "skipped": 0})
        stats["emails"] += 1
        try:
            jobs = parse(email.message_from_bytes(raw))
        except Exception:
            jobs = []
            self.parse_errors += 1
        day = (when.astimezone() if when and when.tzinfo else (when or datetime.now())).date().isoformat()
        kept = 0
        for job in jobs:
            rec = record(job, name, day, self.vocab, self.all_locations)
            if rec is None:
                stats["skipped"] += 1
                continue
            old = self.records.get(rec["i"])
            if old is None or rec["d"] > old["d"]:
                if old is None:
                    kept += 1
                self.records[rec["i"]] = rec
        stats["jobs"] += kept
        return kept

    def document(self, now: Optional[datetime] = None) -> Dict[str, Any]:
        jobs = sorted(self.records.values(), key=lambda r: (r["d"], r["i"]), reverse=True)
        return build_document(jobs, self.vocab, now)


def build_document(jobs: Iterable[Dict[str, Any]], vocab: Sequence[str],
                   now: Optional[datetime] = None) -> Dict[str, Any]:
    return {
        "app": APP,
        "format": FORMAT,
        "generated_at": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds"),
        "vocab_hash": vocab_hash(vocab),
        "jobs": list(jobs),
    }


def default_out_dir() -> Path:
    downloads = Path.home() / "Downloads"
    return downloads if downloads.is_dir() else Path.cwd()


def resolve_out(out: Optional[str]) -> Path:
    """--out may be a file or a folder; default is ~/Downloads (or the current folder)."""
    if not out:
        return default_out_dir() / FILE_NAME
    p = Path(out).expanduser()
    return p / FILE_NAME if p.is_dir() else p


def write_document(doc: Dict[str, Any], path: Path) -> Path:
    """Write atomically (temp file + rename) so the site never reads a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".roleferret-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path
