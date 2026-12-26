"""Load and save the shared board registry (registry/*.csv, spec §4.1).

CSV files are UTF-8 with "\n" line endings and a fixed column order, sorted for stable diffs.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

REGISTRY = Path(__file__).resolve().parent.parent / "registry"

BOARD_COLUMNS = ("ats", "token", "company", "domain", "sector", "region", "method", "status", "last_checked")
VC_BOARD_COLUMNS = ("name", "url", "platform", "region", "cap")
COMPANY_COLUMNS = ("name", "domain", "sector", "sources", "priority")
SKIP_BOARD_COLUMNS = ("ats", "token", "reason")


def _path(name: str, registry_dir: Optional[Path]) -> Path:
    return Path(registry_dir or REGISTRY) / name


def _read(path: Path, columns: Sequence[str]) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [{c: (row.get(c) or "") for c in columns} for row in csv.DictReader(f)]


def _write(path: Path, columns: Sequence[str], rows: Iterable[Dict], key) -> int:
    out = sorted(({c: ("" if r.get(c) is None else str(r.get(c))) for c in columns} for r in rows), key=key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(columns), lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    return len(out)


def _board_key(r: Dict[str, str]) -> Tuple[str, str]:
    return (r["ats"].lower(), r["token"].lower())


def load_boards(registry_dir: Optional[Path] = None) -> List[Dict[str, str]]:
    return _read(_path("boards.csv", registry_dir), BOARD_COLUMNS)


def save_boards(rows: Iterable[Dict], registry_dir: Optional[Path] = None) -> int:
    """Write boards.csv, keeping only the first row of each (ats, token.lower()) board."""
    seen = set()
    unique = []
    for r in rows:
        k = ((r.get("ats") or "").strip(), (r.get("token") or "").strip().lower())
        if k in seen:
            continue
        seen.add(k)
        unique.append(r)
    return _write(_path("boards.csv", registry_dir), BOARD_COLUMNS, unique, _board_key)


def load_skip_boards(registry_dir: Optional[Path] = None) -> Dict[Tuple[str, str], str]:
    """registry/skip_boards.csv as {(ats, token.lower()): reason}: boards that fetch skips, discovery never
    adds and suggest refuses (e.g. a board of store/restaurant roles)."""
    return {(r["ats"].strip(), r["token"].strip().lower()): r["reason"].strip()
            for r in _read(_path("skip_boards.csv", registry_dir), SKIP_BOARD_COLUMNS)
            if r["ats"].strip() and r["token"].strip()}


def load_vc_boards(registry_dir: Optional[Path] = None) -> List[Dict[str, str]]:
    return _read(_path("vc_boards.csv", registry_dir), VC_BOARD_COLUMNS)


def save_vc_boards(rows: Iterable[Dict], registry_dir: Optional[Path] = None) -> int:
    return _write(_path("vc_boards.csv", registry_dir), VC_BOARD_COLUMNS, rows,
                  lambda r: (r["name"].lower(), r["url"].lower()))


def load_companies(registry_dir: Optional[Path] = None) -> List[Dict[str, str]]:
    return _read(_path("companies.csv", registry_dir), COMPANY_COLUMNS)


def save_companies(rows: Iterable[Dict], registry_dir: Optional[Path] = None) -> int:
    return _write(_path("companies.csv", registry_dir), COMPANY_COLUMNS, rows,
                  lambda r: (r["domain"].lower(), r["name"].lower()))


COMPANY_NOISE = frozenset(
    "pvt private ltd limited inc incorporated corp corporation llp llc gmbh plc co company technologies "
    "technology labs solutions software india the".split())


def company_key(name: Optional[str]) -> str:
    """Canonical company key for exclusion and de-duplication: lowercase, & -> and, no punctuation, noise
    words (Pvt, Ltd, Technologies, ...) dropped, no spaces. Falls back to the plain compacted name when
    only noise words remain."""
    words = re.sub(r"[^a-z0-9]+", " ", (name or "").lower().replace("&", " and ")).split()
    return "".join(w for w in words if w not in COMPANY_NOISE) or "".join(words)


def load_version(registry_dir: Optional[Path] = None) -> str:
    p = _path("VERSION", registry_dir)
    return p.read_text(encoding="utf-8").strip() if p.exists() else "0"
