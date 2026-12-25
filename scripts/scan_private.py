#!/usr/bin/env python3
"""Block personal data and secrets from entering the repository.

Patterns come from two places:
  * `.private-denylist` (gitignored, local only): case-insensitive literals, one per line, '#' comments.
  * Built-in secret regexes, always applied (CI has no denylist file, so only these run there).

Usage:
  scan_private.py --staged   scan staged content (pre-commit hook)
  scan_private.py --all      scan the committed (HEAD) content of every tracked file
Matched values are never printed, only the file, line and pattern number; a file whose name matches the
denylist is reported as "(file name withheld)".

Binary files fail the scan unless their extension is in BINARY_ALLOW (images and fonts); those are still
searched for the denylist literals as latin-1 bytes. UTF-16 text with a BOM is decoded as UTF-16.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
DENYLIST = ROOT / ".private-denylist"
SECRET_PATTERNS = [
    r"sk-ant-[A-Za-z0-9_-]{20,}",
    r"sk-[A-Za-z0-9]{32,}",
    r"gh[pousr]_[A-Za-z0-9]{30,}",
    r"AKIA[0-9A-Z]{16}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"xox[baprs]-[A-Za-z0-9-]{10,}",
    r"hooks\.slack\.com/services/",
]
SKIP = {"scripts/scan_private.py"}  # holds the regexes themselves
BINARY_ALLOW = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".woff", ".woff2", ".ttf", ".otf"}
WITHHELD = "(file name withheld)"


def load_patterns() -> List[Tuple[str, "re.Pattern"]]:
    pats = [("secret", re.compile(p)) for p in SECRET_PATTERNS]
    if DENYLIST.exists():
        for line in DENYLIST.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                pats.append(("denylist", re.compile(re.escape(line), re.IGNORECASE)))
    return pats


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout


def files(staged: bool) -> List[str]:
    if staged:
        out = _git("diff", "--cached", "--name-only", "--diff-filter=ACMRT")
    else:
        out = _git("ls-files")
    return [f for f in out.decode().splitlines() if f and f not in SKIP]


def raw_content(path: str, staged: bool) -> Optional[bytes]:
    """Staged: the index version. --all: the HEAD version (the index version for a file not yet in HEAD)."""
    refs = [":" + path] if staged else ["HEAD:" + path, ":" + path]
    for ref in refs:
        try:
            return _git("show", ref)
        except subprocess.CalledProcessError:
            continue
    return None


def decode(data: bytes) -> Optional[str]:
    """Text of a file, or None if it is binary. UTF-16 needs a BOM; UTF-8 (BOM optional) otherwise."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8-sig", errors="replace")


def scan(staged: bool) -> int:
    pats = load_patterns()
    hits = 0
    for path in files(staged):
        name_hits = [i for i, (kind, rx) in enumerate(pats, 1) if kind == "denylist" and rx.search(path)]
        shown = WITHHELD if name_hits else path
        for i in name_hits:
            print(f"{WITHHELD}: matched pattern #{i} (denylist)")
            hits += 1
        data = raw_content(path, staged)
        if data is None:
            continue  # gone, or not a blob (e.g. a submodule)
        text = decode(data)
        if text is None:
            if Path(path).suffix.lower() not in BINARY_ALLOW:
                print(f"{shown}: binary file not allowed (allowed: {' '.join(sorted(BINARY_ALLOW))})")
                hits += 1
                continue
            blob = data.decode("latin-1")
            for i, (kind, rx) in enumerate(pats, 1):
                if kind == "denylist" and rx.search(blob):
                    print(f"{shown}: binary content matched pattern #{i} ({kind})")
                    hits += 1
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for i, (kind, rx) in enumerate(pats, 1):
                if rx.search(line):
                    print(f"{shown}:{n}: matched pattern #{i} ({kind})")
                    hits += 1
    if hits:
        print(f"scan_private: {hits} hit(s). Remove them before committing.", file=sys.stderr)
        return 1
    print(f"scan_private: clean ({'staged' if staged else 'all tracked (HEAD)'} files, "
          f"{'with' if DENYLIST.exists() else 'without'} local denylist)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--staged", action="store_true")
    g.add_argument("--all", action="store_true")
    return scan(staged=ap.parse_args().staged)


if __name__ == "__main__":
    sys.exit(main())
