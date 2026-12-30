"""Homepage data: data/home.json plus company logos under data/logos/ (fetched by pipeline.logos).

home.json (compact JSON, UTF-8):
  generated_at: ISO UTC seconds
  totals: {jobs, india, remote, vc_board, companies}  (india/remote by the record's g region code;
          companies = distinct company keys, registry_io.company_key)
  tabs:   [[id, label], ...]  "all" then role families (labels from shared/families.json)
  places: [[id, label], ...]  all, bengaluru, mumbai, delhi_ncr, pune, hyderabad, remote
  companies: up to TOP_N "famous" companies, best first:
          {n: display name, k: slug, dom: domain|null, logo: "logos/<k>.<ext>"|null,
           b: [backers, top tier first, max 3], roles, in, rm}
  jobs:   deduplicated slim records {i, t, c, l, r, u, d} (see pipeline.features)
  picks:  {"<tab>|<place>": [indexes into jobs]}  up to PICKS_PER_LIST, newest first
  counts: {"<tab>|<place>": number of all jobs (any company) in that tab and place}
  cats:   {<sector id>: n, ..., remote: n, consulting_advisory: n, vc: n}

A company is "famous" when it has at least one TOP_TIER backer and MIN_ROLES open roles today. Backers
come from registry/companies.csv sources (a VC board host, an isjb list, YC) and from live VC-board jobs.
Nothing is hand-picked.

CLI: python -m pipeline.home --in state/jobs.jsonl --out-dir data --logo-cache state/logos [--no-logos]
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlsplit

from pipeline import features, registry_io, relevance
from pipeline.publish import read_jsonl

TOP_TIER = (
    "Accel", "Sequoia", "Peak XV", "Lightspeed", "Y Combinator", "Kleiner Perkins", "General Catalyst",
    "Bessemer", "Insight Partners", "SoftBank Vision Fund", "CapitalG", "Blume Ventures",
    "Nexus Venture Partners", "Z47", "Elevation Capital", "Matrix Partners", "Tiger Global", "Together Fund",
    "3one4 Capital", "Chiratae", "Lightrock", "Norwest", "QED", "Battery Ventures", "B Capital", "Headline",
    "Techstars",
)
_TOP_RANK = {name: i for i, name in enumerate(TOP_TIER)}
ISJB_BACKERS = {"accel": "Accel", "peakxv": "Peak XV", "nexus": "Nexus Venture Partners",
                "gc": "General Catalyst", "bessemer": "Bessemer", "blume": "Blume Ventures"}
MIN_ROLES = 3
TOP_N = 60
MAX_BACKERS_SHOWN = 3
PICKS_PER_LIST = 8
PICKS_PER_COMPANY = 2
DESC_SCAN = 3000

TAB_IDS = ("all", "engineering", "data_ml", "product", "design", "marketing_growth", "sales_bd",
           "operations_strategy", "finance", "founders_office", "consulting_advisory")
PLACES = (("all", "All places"), ("bengaluru", "Bengaluru"), ("mumbai", "Mumbai"), ("delhi_ncr", "Delhi NCR"),
          ("pune", "Pune"), ("hyderabad", "Hyderabad"), ("remote", "Remote"))
CITY_ALIASES = {
    "bengaluru": ("bengaluru", "bangalore", "blr"),
    "mumbai": ("mumbai", "bombay", "navi mumbai", "thane"),
    "delhi_ncr": ("delhi", "new delhi", "ncr", "gurgaon", "gurugram", "noida", "faridabad", "ghaziabad"),
    "pune": ("pune",),
    "hyderabad": ("hyderabad", "secunderabad"),
}
REMOTE_WORDS = ("remote", "anywhere", "work from home", "wfh")
SLIM_KEYS = ("i", "t", "c", "l", "r", "u", "d")
# Board placeholders for an unnamed employer ("Z47 portfolio company", "Stealth Startup"): never "famous".
PLACEHOLDER_RE = re.compile(r"\b(?:portfolio compan(?:y|ies)|stealth|confidential)\b", re.I)


# --- backers and domains -------------------------------------------------------------------------------

def _host(url: str) -> str:
    u = url if "://" in url else "https://" + url
    return (urlsplit(u).hostname or "").lower()


def vc_host_names(vc_rows: Iterable[Dict[str, str]]) -> Dict[str, str]:
    """{board host: VC name} for vc_boards.csv rows whose url is a URL (careers_diff tokens are skipped)."""
    out: Dict[str, str] = {}
    for r in vc_rows:
        url = (r.get("url") or "").strip()
        if url.startswith(("http://", "https://")) and _host(url):
            out.setdefault(_host(url), (r.get("name") or "").strip())
    return out


def source_backer(source: str, hosts: Dict[str, str]) -> Optional[str]:
    """The VC behind one companies.csv source token, or None for sources that are not a backer signal."""
    s = source.strip()
    if not s:
        return None
    if s == "yc_algolia":
        return "Y Combinator"
    if s.startswith("github_isjb_"):
        tok = s[len("github_isjb_"):]
        return ISJB_BACKERS.get(tok) or (tok.replace("_", " ").title() if tok else None)
    if ":" in s:
        return hosts.get(_host(s.split(":", 1)[1])) or None
    return None


def backers_by_company(company_rows: Iterable[Dict[str, str]], vc_rows: Iterable[Dict[str, str]]
                       ) -> Dict[str, Set[str]]:
    """{company_key: {backer names}} from registry/companies.csv sources."""
    hosts = vc_host_names(vc_rows)
    out: Dict[str, Set[str]] = defaultdict(set)
    for r in company_rows:
        key = registry_io.company_key(r.get("name"))
        if not key:
            continue
        for src in (r.get("sources") or "").split(";"):
            b = source_backer(src, hosts)
            if b:
                out[key].add(b)
    return dict(out)


def domains_by_company(board_rows: Iterable[Dict[str, str]], company_rows: Iterable[Dict[str, str]]
                       ) -> Dict[str, str]:
    """{company_key: domain}: boards.csv first, then companies.csv."""
    out: Dict[str, str] = {}
    for rows, col in ((board_rows, "company"), (company_rows, "name")):
        for r in rows:
            key, dom = registry_io.company_key(r.get(col)), (r.get("domain") or "").strip().lower()
            if key and dom and key not in out:
                out[key] = dom
    return out


def live_backer(record: Dict[str, Any]) -> Optional[str]:
    """The VC whose board listed this job ("via Accel" or "Accel" -> "Accel")."""
    if record.get("s") != "v":
        return None
    v = re.sub(r"^via\s+", "", (record.get("v") or "").strip(), flags=re.I)
    return v or None


def sort_backers(backers: Iterable[str]) -> List[str]:
    """Top-tier backers first (in TOP_TIER order), then the rest alphabetically."""
    return sorted(set(backers), key=lambda b: (0, _TOP_RANK[b], "") if b in _TOP_RANK else (1, 0, b.lower()))


def score(top: int, other: int, roles: int) -> float:
    return 2 * min(top, 3) + 0.5 * other + min(math.log2(roles + 1), 5)


# --- families and places -------------------------------------------------------------------------------

def _term_re(term: str) -> "re.Pattern":
    return re.compile(r"(?<![a-z0-9])" + re.escape(term) + r"s?(?![a-z0-9])")


def make_classifier(families: Sequence[Dict[str, Any]]) -> Callable[[str], Optional[str]]:
    """classify(title) -> family id or None. Titles and terms are normalised like relevance.norm; a family
    matches when a title term occurs word-bounded (optional plural s) and no exclude term occurs. Several
    matches: the family with the longest matching term wins; ties go to family order."""
    compiled = []
    for fam in families:
        terms = [(len(n), _term_re(n)) for n in {relevance.norm(t) for t in fam.get("title_terms") or []} if n]
        excl = [_term_re(n) for n in {relevance.norm(t) for t in fam.get("exclude_terms") or []} if n]
        compiled.append((fam["id"], terms, excl))

    def classify(title: str) -> Optional[str]:
        t = relevance.norm(title)
        if not t:
            return None
        best: Optional[str] = None
        best_len = 0
        for fid, terms, excl in compiled:
            hit = max((n for n, rx in terms if rx.search(t)), default=0)
            if hit > best_len and not any(rx.search(t) for rx in excl):
                best, best_len = fid, hit
        return best

    return classify


def is_remote(record: Dict[str, Any]) -> bool:
    return record.get("r") == 1 or relevance.any_hit((record.get("l") or "").lower(), REMOTE_WORDS)


def place_ids(record: Dict[str, Any]) -> List[str]:
    """Every place the job belongs to, "all" included."""
    loc = (record.get("l") or "").lower()
    out = ["all"] + [pid for pid, aliases in CITY_ALIASES.items() if relevance.any_hit(loc, aliases)]
    if is_remote(record):
        out.append("remote")
    return out


# A remote role tied to one of these regions ("Remote - US") is not open to someone in India.
ABROAD_TERMS = ("us", "usa", "united states", "america", "americas", "north america", "europe", "eu", "emea", "uk",
                "united kingdom", "canada", "latam", "australia", "singapore", "germany", "dubai", "uae", "london",
                "japan", "france", "netherlands", "spain", "ireland", "brazil", "mexico", "philippines", "pst", "est", "cet")


def reach(record: Dict[str, Any]) -> int:
    """0 for a job in India or open remote, 1 for anything else; picks list reach-0 jobs first (the site
    is India-first), so "Remote - US" or a Tokyo role only fills a list when nothing closer is left."""
    loc = (record.get("l") or "").lower()
    if relevance.any_hit(loc, relevance.INDIA_TERMS):
        return 0
    return 0 if is_remote(record) and not relevance.any_hit(loc, ABROAD_TERMS) else 1


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-") or "company"


# --- build ---------------------------------------------------------------------------------------------

def _sector_text(job: Dict[str, Any]) -> str:
    desc = features.strip_html((job.get("description") or "")[:features.MAX_SCAN])[:DESC_SCAN]
    return ((job.get("title") or "") + " \n " + desc).lower()


def rank_companies(records: Sequence[Dict[str, Any]], registry_backers: Dict[str, Set[str]],
                   domains: Dict[str, str], top_n: int = TOP_N) -> Tuple[List[Dict[str, Any]], Dict[str, Set[str]]]:
    """(famous companies best first, {company_key: all backers} for every company with jobs today)."""
    names: Dict[str, Counter] = defaultdict(Counter)
    roles: Counter = Counter()
    india: Counter = Counter()
    remote: Counter = Counter()
    backers: Dict[str, Set[str]] = defaultdict(set)
    for r in records:
        key = registry_io.company_key(r["c"])
        if not key:
            continue
        names[key][r["c"]] += 1
        roles[key] += 1
        india[key] += r["g"] == "in"
        remote[key] += r["g"] == "rm"
        lb = live_backer(r)
        if lb:
            backers[key].add(lb)
    for key in roles:
        backers[key] |= registry_backers.get(key, set())

    scored = []
    for key, n in roles.items():
        top = sum(1 for b in backers[key] if b in _TOP_RANK)
        name = sorted(names[key].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        if top < 1 or n < MIN_ROLES or PLACEHOLDER_RE.search(name):
            continue
        scored.append((-score(top, len(backers[key]) - top, n), -n, name.lower(), key, name))
    scored.sort()

    out: List[Dict[str, Any]] = []
    slugs: Set[str] = set()
    for _, _, _, key, name in scored[:top_n]:
        k = base = slugify(name)
        i = 2
        while k in slugs:
            k, i = f"{base}-{i}", i + 1
        slugs.add(k)
        out.append({"n": name, "k": k, "dom": domains.get(key) or None, "logo": None,
                    "b": sort_backers(backers[key])[:MAX_BACKERS_SHOWN], "roles": roles[key],
                    "in": india[key], "rm": remote[key], "_key": key})
    return out, {k: v for k, v in backers.items() if v}


def pick(candidates: Sequence[int], records: Sequence[Dict[str, Any]], keys: Sequence[str],
         first_pool: Set[str], second_pool: Set[str], limit: int = PICKS_PER_LIST,
         per_company: int = PICKS_PER_COMPANY) -> List[int]:
    """Up to `limit` record indexes from `candidates` (already newest first): first from companies in
    first_pool, then filled from second_pool; at most `per_company` per company overall."""
    chosen: List[int] = []
    per: Counter = Counter()
    for pool in (first_pool, second_pool):
        for idx in candidates:
            if len(chosen) >= limit:
                return chosen
            key = keys[idx]
            if key in pool and idx not in chosen and per[key] < per_company:
                chosen.append(idx)
                per[key] += 1
    return chosen


def build_home(jobs: Iterable[Dict[str, Any]], families_data: Dict[str, Any],
               registry_backers: Dict[str, Set[str]], domains: Dict[str, str],
               vocab: Optional[Sequence[str]] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The home.json object (logos all null; see pipeline.logos). Pure: takes data, reads no files.
    `vocab` only feeds features.extract's term ids, which home.json does not ship, so it defaults to []."""
    vocab = list(vocab) if vocab is not None else []
    families = families_data.get("families") or []
    sectors: Dict[str, List[str]] = families_data.get("sectors") or {}
    labels = {f["id"]: f.get("label") or f["id"] for f in families}
    classify = make_classifier(families)

    records: List[Dict[str, Any]] = []
    fams: List[Optional[str]] = []
    cats: Counter = Counter()
    for job in jobs:
        rec = features.extract(job, vocab)
        records.append(rec)
        fam = classify(rec["t"])
        fams.append(fam)
        text = _sector_text(job)
        for sid, terms in sectors.items():
            if relevance.any_hit(text, terms):
                cats[sid] += 1
        cats["remote"] += is_remote(rec)
        cats["consulting_advisory"] += fam == "consulting_advisory"
        cats["vc"] += rec["s"] == "v"

    keys = [registry_io.company_key(r["c"]) for r in records]
    companies, all_backers = rank_companies(records, registry_backers, domains)
    top_keys = {c["_key"] for c in companies}
    backed_keys = set(all_backers)

    order = sorted(range(len(records)), key=lambda i: records[i]["d"], reverse=True)  # stable within a day
    places = [set(place_ids(r)) for r in records]
    reaches = [reach(r) for r in records]
    tabs = [t for t in TAB_IDS if t == "all" or t in labels]

    slim: List[Dict[str, Any]] = []
    slim_index: Dict[int, int] = {}
    picks: Dict[str, List[int]] = {}
    counts: Dict[str, int] = {}
    for tab in tabs:
        for pid, _ in PLACES:
            cand = [i for i in order if (tab == "all" or fams[i] == tab) and pid in places[i]]
            key = f"{tab}|{pid}"
            counts[key] = len(cand)
            idxs = []
            for i in pick(sorted(cand, key=lambda j: reaches[j]), records, keys, top_keys, backed_keys):
                if i not in slim_index:
                    slim_index[i] = len(slim)
                    slim.append({k: records[i][k] for k in SLIM_KEYS})
                idxs.append(slim_index[i])
            picks[key] = idxs

    cat_out = {sid: cats[sid] for sid in sectors}
    for extra in ("remote", "consulting_advisory", "vc"):
        cat_out[extra] = cats[extra]
    for c in companies:
        del c["_key"]
    return {
        "generated_at": (now or datetime.now(timezone.utc)).replace(microsecond=0).isoformat(),
        "totals": {"jobs": len(records), "india": sum(r["g"] == "in" for r in records),
                   "remote": sum(r["g"] == "rm" for r in records),
                   "vc_board": sum(r["s"] == "v" for r in records), "companies": len({k for k in keys if k})},
        "tabs": [[t, "All roles" if t == "all" else labels[t]] for t in tabs],
        "places": [list(p) for p in PLACES],
        "companies": companies,
        "jobs": slim,
        "picks": picks,
        "counts": counts,
        "cats": cat_out,
    }


# --- CLI -----------------------------------------------------------------------------------------------

def _dumps(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def write_home(home: Dict[str, Any], out_dir: str) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / "home.json.tmp"
    tmp.write_bytes(_dumps(home))
    os.replace(tmp, out / "home.json")
    return out / "home.json"


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.home", description=__doc__.splitlines()[0])
    ap.add_argument("--in", dest="inp", required=True, help="jobs JSONL from pipeline.fetch")
    ap.add_argument("--out-dir", default="data")
    ap.add_argument("--logo-cache", default="state/logos", help="logo cache directory (kept between runs)")
    ap.add_argument("--no-logos", action="store_true", help="skip logo fetching (no network)")
    args = ap.parse_args(argv)

    companies = registry_io.load_companies()
    home = build_home(read_jsonl(args.inp), relevance.load_families(),
                      backers_by_company(companies, registry_io.load_vc_boards()),
                      domains_by_company(registry_io.load_boards(), companies))
    if not args.no_logos:
        from pipeline import logos
        got = logos.fetch_logos(home["companies"], args.logo_cache, args.out_dir)
        for c in home["companies"]:
            c["logo"] = got.get(c["k"])
    path = write_home(home, args.out_dir)
    raw = path.read_bytes()
    with_logo = sum(1 for c in home["companies"] if c["logo"])
    print(f"home.json: {len(raw)} bytes raw, {len(gzip.compress(raw, 9))} gzipped; "
          f"{len(home['companies'])} companies ({with_logo} with logos), {len(home['jobs'])} jobs in picks")
    for c in home["companies"][:10]:
        print(f"  {c['n']}: {c['roles']} roles, backers {', '.join(c['b'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
