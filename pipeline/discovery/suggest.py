"""Suggest-a-company: check one company from a GitHub issue form and, if its board validates, add it.

python -m pipeline.discovery.suggest --body-file issue.md --out result.json --comment comment.md

The issue body comes from .github/ISSUE_TEMPLATE/suggest-company.yml (sections "### Company name",
"### Website", "### Careers page URL (optional)"). The same rules as weekly discovery apply: a site scan of
the company's own website (robots.txt on every hop, no challenge bypass), then the slug guesser on the safe
ATS list (never workable, teamtailor or smartrecruiters), and a board found any other way is accepted only
when its jobs pass guess.validate. A careers URL from the form is never crawled: when it points at an ATS
board, that board is validated the same way. A found board is appended to registry/boards.csv; the
workflow opens a pull request with it. The comment file explains what was tried.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

from pipeline import atsdetect, registry_io
from pipeline.discovery import guess as guess_mod
from pipeline.discovery import run as drun
from pipeline.discovery import sitescan
from pipeline.discovery.companies import clean_name, fallback_name, normalise_domain
from pipeline.ratelimit import HostLimiter, LimitedClient
from pipeline.relevance import INDIA_TERMS

FIELDS = {"company name": "name", "website": "website", "careers page url": "careers_url"}
NO_RESPONSE = {"", "_no response_", "none", "n/a", "-"}
MAX_FIELD = 300


def parse_issue(body: str) -> Dict[str, str]:
    """{name, website, careers_url} from an issue-form body ("### Heading" then the answer)."""
    out = {"name": "", "website": "", "careers_url": ""}
    current: Optional[str] = None
    buf: List[str] = []

    def flush() -> None:
        if current:
            val = " ".join(x.strip() for x in buf if x.strip()).strip()
            out[current] = "" if val.lower() in NO_RESPONSE else val[:MAX_FIELD]

    for line in (body or "").replace("\r\n", "\n").split("\n"):
        m = re.match(r"^#{2,4}\s+(.*?)\s*$", line)
        if m:
            flush()
            head = re.sub(r"\(.*?\)", "", m.group(1)).strip().lower()
            current = FIELDS.get(head)
            buf = []
        elif current:
            buf.append(line)
    flush()
    return out


def branch_slug(domain: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", domain.lower()).strip("-")[:60] or "company"


def suggest(fields: Dict[str, str], client: Any, boards: List[Dict], today: str,
            scan_fn: Optional[Callable] = None, guess_fn: Optional[Callable] = None,
            jobs_fn: Optional[Callable] = None, india_terms: Optional[List[str]] = None) -> Dict[str, Any]:
    """Result dict: status (found | exists | none | skipped | error | invalid), tried (list of lines), and for
    found: board (the boards.csv row, already appended to `boards`)."""
    tried: List[str] = []
    domain = normalise_domain(fields.get("website") or "")
    if not domain:
        return {"status": "invalid", "tried": ["The website %r is not a company website we can check."
                                               % (fields.get("website") or "")]}
    name, st = clean_name(fields.get("name") or "")
    if st in ("junk", "nav"):
        name = fallback_name(domain)
    res: Dict[str, Any] = {"domain": domain, "name": name, "tried": tried}
    known = drun.known_boards(boards)
    if domain in known["domains"]:
        res["status"] = "exists"
        tried.append("A board for %s is already in the registry." % domain)
        return res

    india_terms = list(india_terms) if india_terms is not None else list(INDIA_TERMS)
    scan_fn = scan_fn or sitescan.scan
    jobs_fn = jobs_fn or drun.default_jobs
    if guess_fn is None:
        def guess_fn(n, d, http, terms, robots=None):
            return guess_mod.guess(n, d, http, terms, robots=robots)

    def scan_logged(d, http, robots, name=""):
        r = scan_fn(d, http, robots, name=name)
        line = "Site scan of %s: %s" % (d, r.note or "none")
        if r.ats and r.slug:
            line += " (%s/%s)" % (r.ats, r.slug)
        elif r.candidates:
            line += " (candidates: %s)" % ", ".join("%s/%s" % c for c in r.candidates[:3])
        tried.append(line)
        return r

    def guess_logged(n, d, http, terms, robots=None):
        g = guess_fn(n, d, http, terms, robots=robots)
        tried.append("Slug guess on %s: %s" % (", ".join(guess_mod.SAFE_ORDER),
                                               "%s/%s" % (g.ats, g.slug) if g else "no validated board"))
        return g

    robots = sitescan.RobotsCache()
    row = {"domain": domain, "name": name, "sector": "", "sources": [],
           "india_rank": drun.india_rank(domain, [], [], drun.IndiaRules(drun.DISCOVERY_CFG))}
    o = drun.process_company(row, client, robots, india_terms, scan_logged, guess_logged, jobs_fn)

    careers = (fields.get("careers_url") or "").strip()
    if o.status != "found" and careers:
        det = sitescan._usable(atsdetect.detect(careers))
        if det is None:
            tried.append("Careers URL %s: not a job board we can read." % careers)
        else:
            def careers_scan(d, http, rb, name=""):
                return sitescan.ScanResult(det[0], det[1], careers, note="found", needs_validation=True)

            o2 = drun.process_company(row, client, robots, india_terms, careers_scan,
                                      lambda *a, **k: None, jobs_fn)
            tried.append("Careers URL board %s/%s: %s" % (
                det[0], det[1], "validated" if o2.status == "found" else "did not validate"))
            if o2.status == "found":
                o = o2
    res["status"] = o.status
    if o.error:
        res["error"] = o.error
    if o.status != "found":
        return res
    key = (o.ats, (o.slug or "").lower())
    if key in known["keys"]:
        res["status"] = "exists"
        tried.append("The board %s/%s is already in the registry." % (o.ats, o.slug))
        return res
    board = drun.board_row(row, o, today)
    boards.append(board)
    res.update({"board": board, "jobs_seen": o.jobs_seen, "method": o.method})
    return res


def comment(res: Dict[str, Any]) -> str:
    st = res.get("status")
    lines: List[str] = []
    if st == "found":
        b = res["board"]
        lines.append("Found a board that validates: **%s/%s** (%s, %s jobs right now, region %s). "
                     "A pull request adds it to the registry for the maintainer to review."
                     % (b["ats"], b["token"], res.get("method"), res.get("jobs_seen", "?"), b["region"]))
    elif st == "exists":
        lines.append("This company is already covered by the registry. Thanks!")
    elif st == "invalid":
        lines.append("We couldn't check this suggestion.")
    elif st == "skipped":
        lines.append("The company's website asks crawlers to stay away (robots.txt or a bot challenge), so we "
                     "did not look further. We never work around that.")
    elif st == "error":
        lines.append("The check hit a temporary error; the maintainer can re-run it later.")
    else:
        lines.append("We couldn't find a public job board for this company that we can read and confirm "
                     "belongs to it, so nothing was added.")
    if res.get("tried"):
        lines += ["", "What was tried:"] + ["- %s" % t for t in res["tried"]]
    lines += ["", "_Supported job boards: %s, plus SmartRecruiters, Workable and Teamtailor when the company's "
              "own site links to them._" % ", ".join(guess_mod.SAFE_ORDER)]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    from datetime import date
    from pipeline.fetch import USER_AGENT
    ap = argparse.ArgumentParser(prog="python -m pipeline.discovery.suggest")
    ap.add_argument("--body-file", required=True)
    ap.add_argument("--out", required=True, help="result JSON")
    ap.add_argument("--comment", required=True, help="issue comment (Markdown)")
    ap.add_argument("--registry", default=None)
    args = ap.parse_args(argv)
    reg = Path(args.registry) if args.registry else None
    fields = parse_issue(Path(args.body_file).read_text(encoding="utf-8"))
    boards = registry_io.load_boards(reg)
    with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        res = suggest(fields, LimitedClient(client, HostLimiter(default_interval=1.0)), boards,
                      date.today().isoformat())
    if res.get("status") == "found":
        registry_io.save_boards(boards, reg)
        res["branch"] = "suggest/" + branch_slug(res["domain"])
    Path(args.out).write_text(json.dumps(res, indent=2), encoding="utf-8")
    Path(args.comment).write_text(comment(res), encoding="utf-8")
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
