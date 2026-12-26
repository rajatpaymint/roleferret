"""roleferret-mail: setup | fetch | schedule | unschedule | forget"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path
from typing import List, Optional

from roleferret_mail import config, imap, output, schedule

SETUP_HELP = """\
RoleFerret Mail reads job-alert emails from LinkedIn, iimjobs and Wellfound in your Gmail, read-only,
on this computer. It needs two things from Google first:

  1. An app password. App passwords need 2-Step Verification on your Google account.
       Turn on 2-Step Verification:  https://myaccount.google.com/signinoptions/twosv
       Create an app password:       https://myaccount.google.com/apppasswords
     Name it "RoleFerret Mail" and copy the 16-character password Google shows you.

  2. IMAP access in Gmail: Gmail > Settings (gear) > See all settings > Forwarding and POP/IMAP >
     IMAP access: Enable IMAP > Save changes.   https://mail.google.com/mail/u/0/#settings/fwdandpop

The app password is stored only in your system keychain, never in a file. Your Google account
password is never asked for. Remove everything later with: roleferret-mail forget
"""


def _credentials() -> tuple:
    address = (config.load_config().get("address") or "").strip()
    if not address:
        raise SystemExit("Not set up yet. Run: roleferret-mail setup")
    password = config.get_password(address)
    if not password:
        raise SystemExit(f"No app password in the keychain for {address}. Run: roleferret-mail setup")
    return address, password


def cmd_setup(args: argparse.Namespace) -> int:
    print(SETUP_HELP)
    current = (config.load_config().get("address") or "").strip()
    prompt = f"Gmail address [{current}]: " if current else "Gmail address: "
    address = (input(prompt).strip() or current).lower()
    if "@" not in address:
        print("That doesn't look like an email address.", file=sys.stderr)
        return 2
    password = getpass.getpass("App password (input hidden): ").replace(" ", "").strip()
    if not password:
        print("No password entered.", file=sys.stderr)
        return 2
    print("Testing the login (read-only)...")
    try:
        conn = imap.connect(address, password)
        try:
            imap.open_all_mail(conn)
        finally:
            try:
                conn.logout()
            except Exception:
                pass
    except imap.MailError as e:
        print(f"{e}\nCheck the app password and that IMAP is enabled, then run setup again.", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Couldn't reach Gmail: {e}", file=sys.stderr)
        return 1
    if current and current != address:
        config.delete_password(current)
    config.set_password(address, password)
    path = config.save_config({"address": address})
    print(f"Login works. Address saved in {path}; the app password is in your keychain "
          f"(service {config.SERVICE!r}).\nNext: roleferret-mail fetch")
    return 0


def cmd_fetch(args: argparse.Namespace) -> int:
    address, password = _credentials()
    out_path = output.resolve_out(args.out)
    collector = output.Collector(all_locations=args.all_locations)
    conn = None
    try:
        conn = imap.connect(address, password)
        for domain, when, raw in imap.fetch_alerts(conn, days=args.days):
            collector.add(domain, when, raw)
            del raw  # bodies are parsed in memory only, never kept
    except (imap.MailError, OSError) as e:
        print(f"fetch failed: {e}", file=sys.stderr)
        return 1
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass
    doc = collector.document()
    output.write_document(doc, out_path)
    print(f"Read {collector.emails} alert email(s) from the last {args.days} day(s).")
    for name, s in sorted(collector.by_sender.items()):
        extra = f", {s['skipped']} outside India/remote skipped" if s["skipped"] else ""
        print(f"  {name}: {s['emails']} email(s), {s['jobs']} job(s){extra}")
    if collector.parse_errors:
        print(f"  {collector.parse_errors} email(s) could not be parsed")
    print(f"Wrote {len(doc['jobs'])} job(s) to {out_path}")
    print("Import it on RoleFerret: Inbox > Import email jobs.")
    return 0


def cmd_schedule(args: argparse.Namespace) -> int:
    _credentials()  # fail early if not set up
    out_dir = Path(args.out).expanduser() if args.out else output.default_out_dir()
    try:
        print(schedule.install(args.time, out_dir.resolve(), args.days, config.config_dir() / "logs"))
    except (ValueError, RuntimeError, OSError) as e:
        print(f"schedule failed: {e}", file=sys.stderr)
        return 1
    return 0


def cmd_unschedule(args: argparse.Namespace) -> int:
    print(schedule.remove())
    return 0


def cmd_forget(args: argparse.Namespace) -> int:
    address = (config.load_config().get("address") or "").strip()
    if address:
        print(("Deleted" if config.delete_password(address) else "No") + f" keychain entry for {address}.")
    if config.delete_config():
        print(f"Deleted {config.config_path()}.")
    if not address:
        print("Nothing was set up.")
    print("A daily run, if you scheduled one, is still installed; remove it with: roleferret-mail unschedule")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="roleferret-mail",
                                 description="Read job-alert emails from your Gmail (read-only) into a RoleFerret import file.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup", help="save your Gmail address and app password, then test the login").set_defaults(fn=cmd_setup)
    p = sub.add_parser("fetch", help=f"read recent alert emails and write {output.FILE_NAME}")
    p.add_argument("--days", type=int, default=7, help="how many days back to read (default 7)")
    p.add_argument("--out", help="output file or folder (default ~/Downloads, else the current folder)")
    p.add_argument("--all-locations", action="store_true", help="keep jobs outside India that aren't remote")
    p.set_defaults(fn=cmd_fetch)
    p = sub.add_parser("schedule", help="run fetch every day")
    p.add_argument("--time", default="08:00", help="HH:MM, 24-hour (default 08:00)")
    p.add_argument("--days", type=int, default=3, help="days back per run (default 3)")
    p.add_argument("--out", help="output folder (default ~/Downloads, else the current folder)")
    p.set_defaults(fn=cmd_schedule)
    sub.add_parser("unschedule", help="remove the daily run").set_defaults(fn=cmd_unschedule)
    sub.add_parser("forget", help="delete the keychain entry and the config file").set_defaults(fn=cmd_forget)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if getattr(args, "days", 1) is not None and getattr(args, "days", 1) < 0:
        print("--days must be 0 or more", file=sys.stderr)
        return 2
    try:
        return args.fn(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
