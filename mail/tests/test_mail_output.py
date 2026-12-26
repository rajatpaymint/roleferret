"""Output format, region rules and the read-only IMAP flow (mocked: no network, no keychain)."""
import json
from datetime import date, datetime, timezone
from pathlib import Path

from roleferret_mail import imap, output
from roleferret_mail.features import job_id, vocab_hash

FIX = Path(__file__).parent / "fixtures"
VOCAB = ["growth", "payments", "product manager", "strategy"]


class FakeImap:
    """Serves the fixture emails; records every command so the test can check nothing writes."""

    def __init__(self, files, all_mail_ok=True):
        self.msgs = {str(n + 1).encode(): (FIX / f).read_bytes() for n, f in enumerate(files)}
        self.calls = []
        self.all_mail_ok = all_mail_ok

    def select(self, name, readonly=False):
        self.calls.append(("select", name, readonly))
        ok = self.all_mail_ok if name == imap.MAILBOX else name == '"[Gmail]/Alle Nachrichten"'
        return ("OK" if ok else "NO"), [b""]

    def list(self):
        self.calls.append(("list",))
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\All \\HasNoChildren) "/" "[Gmail]/Alle Nachrichten"']

    def uid(self, cmd, *args):
        self.calls.append(("uid", cmd) + args)
        if cmd == "SEARCH":
            dom = args[-1].strip('"')
            hits = [u for u, raw in self.msgs.items() if imap.sender_domain(_from(raw)).endswith(dom)]
            return "OK", [b" ".join(hits)]
        if cmd == "FETCH":
            raw = self.msgs[args[0]]
            if "HEADER.FIELDS" in args[1]:
                raw = raw.split(b"\n\n", 1)[0] + b"\n\n"
            return "OK", [(args[0] + b" (UID {n}", raw), b")"]
        raise AssertionError(f"unexpected command {cmd}")


def _from(raw):
    import email
    return email.message_from_bytes(raw).get("From")


FILES = ["linkedin_alert.eml", "linkedin_text.eml", "iimjobs_recommended.eml", "wellfound_digest.eml"]


def collect(all_locations=False, fake=None):
    fake = fake or FakeImap(FILES)
    col = output.Collector(vocab=VOCAB, all_locations=all_locations)
    for dom, when, raw in imap.fetch_alerts(fake, days=7, today=date(2026, 12, 26)):
        col.add(dom, when, raw)
    return col, fake


def test_fetch_is_read_only_and_writes_the_documented_format(tmp_path):
    col, fake = collect()
    assert ("select", imap.MAILBOX, True) in fake.calls
    assert all(c[1] in ("SEARCH", "FETCH") for c in fake.calls if c[0] == "uid")
    assert all("PEEK" in c[3] for c in fake.calls if c[:2] == ("uid", "FETCH"))
    assert ("uid", "SEARCH", None, "SINCE", "19-Dec-2026", "FROM", '"linkedin.com"') in fake.calls

    doc = col.document(now=datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc))
    path = output.write_document(doc, tmp_path / output.FILE_NAME)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert {k: data[k] for k in ("app", "format", "generated_at", "vocab_hash")} == {
        "app": "roleferret-mail", "format": 1, "generated_at": "2026-12-26T03:00:00+00:00", "vocab_hash": vocab_hash(VOCAB)}
    by_title = {j["t"]: j for j in data["jobs"]}
    # London, Dubai: onsite outside India, dropped by default
    assert sorted(by_title) == ["Chief of Staff", "Founding Product Designer", "Growth Marketing Manager", "Head of Growth",
                                "Product Manager, Payments", "Senior Backend Engineer", "Senior Product Manager"]
    pm = by_title["Product Manager, Payments"]
    assert pm == {"i": job_id("https://www.linkedin.com/jobs/view/1000000002/"), "t": "Product Manager, Payments",
                  "c": "Globex Fintech", "l": "India", "r": 1, "u": "https://www.linkedin.com/jobs/view/1000000002/",
                  "s": "e", "v": "linkedin", "g": "in", "f": [1, 2], "x": "", "d": "2026-12-21"}
    assert len(pm["i"]) == 12
    assert by_title["Senior Backend Engineer"]["g"] == "rm" and by_title["Senior Backend Engineer"]["v"] == "wellfound"
    assert by_title["Chief of Staff"]["v"] == "iimjobs" and by_title["Chief of Staff"]["g"] == "in"
    assert col.by_sender["linkedin"] == {"emails": 2, "jobs": 4, "skipped": 1}
    assert not list(tmp_path.glob(".roleferret-*"))  # no temp file left behind


def test_all_locations_keeps_onsite_jobs_abroad():
    col, _ = collect(all_locations=True)
    titles = {r["t"]: r for r in col.records.values()}
    assert titles["Product Lead"]["g"] == "rm" and titles["VP Strategy"]["g"] == "rm"


def test_localised_all_mail_found_by_special_use_flag():
    _, fake = collect(fake=FakeImap(FILES, all_mail_ok=False))
    assert ("select", '"[Gmail]/Alle Nachrichten"', True) in fake.calls


def test_from_domain_recheck_skips_lookalike_senders():
    assert imap.allowed(imap.sender_domain('"LinkedIn" <alerts@linkedin.com.example.com>')) is None
    assert imap.allowed(imap.sender_domain("Jobs <jobs-noreply@e.linkedin.com>")) == "linkedin.com"
