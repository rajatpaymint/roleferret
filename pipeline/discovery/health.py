"""Board health check (weekly): retire boards that keep failing, bring back dead boards that work again.

Inputs are registry/boards.csv rows and the daily fetch's board_health table (state/pipeline.db), where
fail_count counts consecutive failed daily fetches and resets on success.
  - an active board with fail_count >= DEAD_AFTER (5 weeks of daily failures) is marked dead;
  - a dead board whose last fetch succeeded (fail_count 0 with a last_ok date; the daily fetch retries each
    dead board once a month) is marked active again.
Boards without a health row (never fetched, or the state cache was lost) are left alone.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

DEAD_AFTER = 35


def check(boards: List[Dict], health: Dict[Tuple[str, str], Dict], today: str,
          threshold: int = DEAD_AFTER) -> Dict[str, List[str]]:
    """Update boards in place; returns {"dead": [...], "reactivated": [...]} as "ats/token" strings."""
    out: Dict[str, List[str]] = {"dead": [], "reactivated": []}
    for b in boards:
        h: Optional[Dict] = health.get(((b.get("ats") or "").strip(), (b.get("token") or "").strip()))
        if not h:
            continue
        status = (b.get("status") or "active").strip() or "active"
        fails = int(h.get("fail_count") or 0)
        name = "%s/%s" % (b.get("ats"), b.get("token"))
        if status != "dead" and fails >= threshold:
            b["status"], b["last_checked"] = "dead", today
            out["dead"].append(name)
        elif status == "dead" and fails == 0 and h.get("last_ok"):
            b["status"], b["last_checked"] = "active", today
            out["reactivated"].append(name)
    return out
