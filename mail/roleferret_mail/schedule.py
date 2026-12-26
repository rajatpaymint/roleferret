"""Install or remove a daily `roleferret-mail fetch` run: a LaunchAgent on macOS, a Task Scheduler task on
Windows, a user crontab line on Linux. Each function returns a description of exactly what it did."""
from __future__ import annotations

import plistlib
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

LABEL = "com.roleferret.mail"
TASK_NAME = "RoleFerretMail"
CRON_MARK = "# roleferret-mail"


def parse_time(value: str) -> Tuple[int, int]:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value or "")
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError("time must be HH:MM in 24-hour form, e.g. 08:00")
    return int(m.group(1)), int(m.group(2))


def fetch_command(out_dir: Path, days: int) -> List[str]:
    """The command a scheduled run executes: this Python, this package, an explicit output folder."""
    return [sys.executable, "-m", "roleferret_mail", "fetch", "--days", str(days), "--out", str(out_dir)]


def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _run(cmd: List[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


# ---- macOS ----

def mac_install(hour: int, minute: int, cmd: List[str], log_dir: Path) -> str:
    path = plist_path()
    log_dir.mkdir(parents=True, exist_ok=True)
    plist = {
        "Label": LABEL,
        "ProgramArguments": cmd,
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        "StandardOutPath": str(log_dir / "fetch.log"),
        "StandardErrorPath": str(log_dir / "fetch.log"),
        "RunAtLoad": False,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        _run(["launchctl", "unload", str(path)])
    with open(path, "wb") as f:
        plistlib.dump(plist, f)
    res = _run(["launchctl", "load", str(path)])
    loaded = "loaded" if res.returncode == 0 else f"written (launchctl load failed: {res.stderr.strip()})"
    return (f"LaunchAgent {loaded}: {path}\n"
            f"  runs daily at {hour:02d}:{minute:02d}: {shlex.join(cmd)}\n"
            f"  output log: {log_dir / 'fetch.log'}")


def mac_remove() -> str:
    path = plist_path()
    if not path.exists():
        return f"No LaunchAgent at {path}."
    _run(["launchctl", "unload", str(path)])
    path.unlink()
    return f"Removed LaunchAgent {path}."


# ---- Windows ----

def win_install(hour: int, minute: int, cmd: List[str]) -> str:
    tr = subprocess.list2cmdline(cmd)
    args = ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", tr, "/SC", "DAILY", "/ST", f"{hour:02d}:{minute:02d}", "/F"]
    res = _run(args)
    if res.returncode != 0:
        raise RuntimeError(f"schtasks failed: {(res.stderr or res.stdout).strip()}")
    return f"Task Scheduler task {TASK_NAME!r} created: daily at {hour:02d}:{minute:02d}: {tr}"


def win_remove() -> str:
    res = _run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])
    if res.returncode != 0:
        return f"No task {TASK_NAME!r} removed: {(res.stderr or res.stdout).strip()}"
    return f"Removed Task Scheduler task {TASK_NAME!r}."


# ---- Linux / other Unix ----

def cron_line(hour: int, minute: int, cmd: List[str]) -> str:
    return f"{minute} {hour} * * * {shlex.join(cmd)} >/dev/null 2>&1 {CRON_MARK}"


def _crontab() -> Optional[List[str]]:
    """Current crontab lines, [] when empty, None when crontab is unavailable."""
    if not shutil.which("crontab"):
        return None
    res = _run(["crontab", "-l"])
    if res.returncode != 0:
        return []  # "no crontab for user"
    return res.stdout.splitlines()


def cron_install(hour: int, minute: int, cmd: List[str]) -> str:
    line = cron_line(hour, minute, cmd)
    lines = _crontab()
    if lines is None:
        return f"crontab is not available. Add this line to your scheduler yourself:\n  {line}"
    keep = [x for x in lines if CRON_MARK not in x]
    res = _run(["crontab", "-"], input="\n".join(keep + [line]) + "\n")
    if res.returncode != 0:
        return f"crontab update failed ({res.stderr.strip()}). Add this line yourself:\n  {line}"
    return f"Added to your crontab:\n  {line}"


def cron_remove() -> str:
    lines = _crontab()
    if lines is None:
        return "crontab is not available; nothing removed."
    keep = [x for x in lines if CRON_MARK not in x]
    if len(keep) == len(lines):
        return "No roleferret-mail line in your crontab."
    _run(["crontab", "-"], input="\n".join(keep) + ("\n" if keep else ""))
    return "Removed the roleferret-mail line from your crontab."


def install(time: str, out_dir: Path, days: int, log_dir: Path) -> str:
    hour, minute = parse_time(time)
    cmd = fetch_command(out_dir, days)
    if sys.platform == "darwin":
        return mac_install(hour, minute, cmd, log_dir)
    if sys.platform == "win32":
        return win_install(hour, minute, cmd)
    return cron_install(hour, minute, cmd)


def remove() -> str:
    if sys.platform == "darwin":
        return mac_remove()
    if sys.platform == "win32":
        return win_remove()
    return cron_remove()
