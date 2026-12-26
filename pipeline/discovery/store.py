"""Discovery progress in state/pipeline.db: one discovery_state row per company domain, plus a run log.

The company list is registry/companies.csv; a company with no discovery_state row is 'pending'.
Statuses: pending | found | none | error | skipped. Found boards are appended to registry/boards.csv by
the caller (pipeline.discovery.run); this table only remembers what was tried and when.
"""
from __future__ import annotations

import sqlite3
from typing import Dict, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS discovery_state (
    domain TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    checked_at TEXT,
    error TEXT,
    ats TEXT,
    slug TEXT,
    method TEXT,
    careers_url TEXT,
    jobs_seen INTEGER,
    board_name TEXT
);
CREATE INDEX IF NOT EXISTS discovery_state_status ON discovery_state(status);
CREATE TABLE IF NOT EXISTS discovery_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mode TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    summary TEXT
);
"""

FIELDS = ("status", "attempts", "checked_at", "error", "ats", "slug", "method", "careers_url", "jobs_seen",
          "board_name")


def init(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def load(conn: sqlite3.Connection) -> Dict[str, Dict]:
    """domain -> state row (dict)."""
    cur = conn.execute("SELECT domain, %s FROM discovery_state" % ", ".join(FIELDS))
    return {r[0]: dict(zip(FIELDS, r[1:])) for r in cur.fetchall()}


def save(conn: sqlite3.Connection, domain: str, row: Dict, commit: bool = True) -> None:
    vals = [row.get(f) for f in FIELDS]
    vals[0] = vals[0] or "pending"
    vals[1] = int(vals[1] or 0)
    conn.execute(
        "INSERT INTO discovery_state (domain, %s) VALUES (?, %s) ON CONFLICT(domain) DO UPDATE SET %s" % (
            ", ".join(FIELDS), ", ".join("?" * len(FIELDS)), ", ".join("%s = excluded.%s" % (f, f) for f in FIELDS)),
        [domain] + vals)
    if commit:
        conn.commit()


def get(conn: sqlite3.Connection, domain: str) -> Optional[Dict]:
    r = conn.execute("SELECT %s FROM discovery_state WHERE domain = ?" % ", ".join(FIELDS), (domain,)).fetchone()
    return dict(zip(FIELDS, r)) if r else None
