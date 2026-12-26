"""Read-only Gmail access over IMAP.

Hard rules:
  * IMAP over SSL with a verifying context (ssl.create_default_context()).
  * The mailbox is always opened with select(readonly=True) (EXAMINE), so nothing can change.
  * Only BODY.PEEK fetches, so nothing is marked read. No STORE, COPY, MOVE or EXPUNGE is ever issued.
  * Only messages from allowlisted sender domains are downloaded: searched per domain, then the From
    header is peeked and re-checked before the body is fetched, and checked again on the full message.
  * Message bodies are never logged or saved; callers parse them in memory and drop them.
"""
from __future__ import annotations

import email
import imaplib
import re
import ssl
from datetime import date, datetime, timedelta
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any, Iterator, List, Optional, Sequence, Tuple

HOST = "imap.gmail.com"
MAILBOX = '"[Gmail]/All Mail"'
ALLOW: Tuple[str, ...] = ("linkedin.com", "iimjobs.com", "wellfound.com", "angel.co")
TIMEOUT = 60
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class MailError(Exception):
    pass


def connect(address: str, password: str, host: str = HOST) -> imaplib.IMAP4_SSL:
    """Log in over SSL with a certificate-verifying context."""
    # Explicit verifying context: on Python 3.9 imaplib's default context skips certificate checks.
    imap = imaplib.IMAP4_SSL(host, timeout=TIMEOUT, ssl_context=ssl.create_default_context())
    try:
        imap.login(address, password.replace(" ", ""))
    except BaseException as e:
        try:
            imap.logout()
        except Exception:
            pass
        if isinstance(e, imaplib.IMAP4.error):
            raise MailError(f"IMAP login failed: {e}") from None
        raise
    return imap


def sender_domain(from_header: Optional[str]) -> str:
    addr = parseaddr(str(from_header or ""))[1].strip().lower()
    return addr.rsplit("@", 1)[1].strip(">. ") if "@" in addr else ""


def allowed(domain: str, allow: Sequence[str] = ALLOW) -> Optional[str]:
    """The allowlist entry the domain belongs to (exact or subdomain), else None."""
    d = (domain or "").lower()
    for a in allow:
        if d == a or d.endswith("." + a):
            return a
    return None


def imap_date(d: date) -> str:
    return f"{d.day:02d}-{_MONTHS[d.month - 1]}-{d.year}"  # locale-independent DD-Mon-YYYY


def _payload(data: Any) -> bytes:
    """The literal bytes in an imaplib FETCH response ([(b'1 (UID … {n}', b'…'), b')'])."""
    for item in data or []:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
            return bytes(item[1])
    return b""


def email_date(headers: Message) -> Optional[datetime]:
    try:
        return parsedate_to_datetime(headers.get("Date"))
    except Exception:
        return None


_LIST_RE = re.compile(rb'^\((?P<flags>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<name>.+)$')


def all_mail_name(imap) -> Optional[str]:
    """The mailbox with the \\All special-use flag (All Mail under a localised name), quoted for SELECT."""
    typ, data = imap.list()
    if typ != "OK":
        return None
    for line in data or []:
        if not isinstance(line, (bytes, bytearray)):
            continue
        m = _LIST_RE.match(bytes(line).strip())
        if m and b"\\all" in m.group("flags").lower().split():
            name = m.group("name").strip().decode("utf-8", "replace")
            return name if name.startswith('"') else f'"{name}"'
    return None


def open_all_mail(imap) -> str:
    """Open All Mail read-only; falls back to the \\All mailbox for localised Gmail folder names."""
    try:
        typ, _ = imap.select(MAILBOX, readonly=True)
    except imaplib.IMAP4.error:
        typ = "NO"
    if typ == "OK":
        return MAILBOX
    name = all_mail_name(imap)
    if name:
        typ, _ = imap.select(name, readonly=True)
        if typ == "OK":
            return name
    raise MailError("could not open All Mail read-only (is IMAP enabled in Gmail settings?)")


def search_uids(imap, since: str, allow: Sequence[str]) -> List[bytes]:
    uids: List[bytes] = []
    for dom in allow:
        typ, data = imap.uid("SEARCH", None, "SINCE", since, "FROM", f'"{dom}"')
        if typ != "OK":
            raise MailError(f"IMAP search failed for {dom}")
        for u in (data[0] or b"").split() if data else []:
            if u not in uids:
                uids.append(u)
    return uids


def fetch_alerts(imap, days: int = 7, allow: Sequence[str] = ALLOW,
                 today: Optional[date] = None) -> Iterator[Tuple[str, Optional[datetime], bytes]]:
    """Yield (allowlist_domain, email_datetime, raw_bytes) for allowlisted messages from the last `days`
    days. Headers are peeked first, so a non-allowlisted message's body is never downloaded."""
    open_all_mail(imap)
    since = imap_date((today or date.today()) - timedelta(days=max(0, int(days))))
    for uid in search_uids(imap, since, allow):
        if not re.fullmatch(rb"\d+", uid):
            continue
        typ, data = imap.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (FROM DATE)])")
        raw_headers = _payload(data) if typ == "OK" else b""
        if not raw_headers:
            continue
        headers = email.message_from_bytes(raw_headers)
        dom = allowed(sender_domain(headers.get("From")), allow)
        if dom is None:
            continue  # the search matched the domain somewhere else in From; not an allowlisted sender
        typ, data = imap.uid("FETCH", uid, "(BODY.PEEK[])")
        raw = _payload(data) if typ == "OK" else b""
        if not raw:
            continue
        if allowed(sender_domain(email.message_from_bytes(raw).get("From")), allow) != dom:
            continue
        yield dom, email_date(headers), raw
