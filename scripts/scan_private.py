#!/usr/bin/env python3
"""Block personal data and secrets from entering the repository.

Patterns come from two places:
  * `.private-denylist` (gitignored, local only): case-insensitive literals, one per line, '#' comments.
  * Built-in secret regexes, always applied (CI has no denylist file, so only these run there).

Usage:
  scan_private.py --staged   scan staged content (pre-commit hook)
  scan_private.py --all      scan every tracked file
Matched values are never printed, only the file, line and pattern number.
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
        out = _git("diff", "--cached", "--name-only", "--diff-filter=ACMR")
    else:
        out = _git("ls-files")
    return [f for f in out.decode().splitlines() if f and f not in SKIP]


def content(path: str, staged: bool) -> Optional[str]:
    try:
        data = _git("show", ":" + path) if staged else (ROOT / path).read_bytes()
    except (subprocess.CalledProcessError, OSError):
        return None
    if b"\0" in data[:8192]:
        return None  # binary
    return data.decode("utf-8", errors="replace")


def scan(staged: bool) -> int:
    pats = load_patterns()
    hits = 0
    for path in files(staged):
        text = content(path, staged)
        if text is None:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for i, (kind, rx) in enumerate(pats, 1):
                if rx.search(line):
                    print(f"{path}:{n}: matched pattern #{i} ({kind})")
                    hits += 1
        for i, (kind, rx) in enumerate(pats, 1):
            if kind == "denylist" and rx.search(path):
                print(f"{path}: file name matched pattern #{i} ({kind})")
                hits += 1
    if hits:
        print(f"scan_private: {hits} hit(s). Remove them before committing.", file=sys.stderr)
        return 1
    print(f"scan_private: clean ({'staged' if staged else 'all tracked'} files, "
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
