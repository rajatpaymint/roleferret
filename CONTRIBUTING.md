# Contributing to RoleFerret

Thanks for helping. This guide covers the common contributions: suggesting boards, adding a job-board reader,
and changing the web app. Please read [RESPONSIBLE_USE.md](RESPONSIBLE_USE.md) first. Every contribution must
follow it.

## Setup

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
sh scripts/install_hooks.sh        # pre-commit scan, see below
cd web && npm ci
```

## Suggesting a company or board

- **The easiest way:** open a [Suggest a company](../../issues/new?template=suggest-company.yml) issue.
  - A bot looks for a job board on the company's public website that RoleFerret can read, checks that the
    board belongs to the company, and comments with what it found.
  - A maintainer reviews the result. When they add the `approved-suggestion` label, the check runs again,
    and a pull request adds the board to the registry if it validates.
- **By pull request:** add a row to [`registry/boards.csv`](registry/boards.csv).
  - Columns: `ats,token,company,domain,sector,region,method,status,last_checked`.
  - `ats` must match a reader's `ATS` name, for example `greenhouse`.
  - `token` is the board's slug on that ATS, for example `acme` for `boards.greenhouse.io/acme`.
  - Set `region` to `india` or `global`, `method` to `research` (added by hand) and `status` to `active`.
  - VC portfolio boards go in `registry/vc_boards.csv`.
- **Boards to leave out** go in `registry/skip_boards.csv`, with a reason. Use it for boards that list store
  or warehouse roles, for example.

Only suggest boards that are public and whose terms allow reading them. The weekly health check retires boards
that stop working, so you don't need to remove dead ones by hand.

## Adding a job-board reader

Each ATS or VC platform has one module in [`pipeline/sources/`](pipeline/sources). The registry discovers
modules automatically: any module that defines `ATS` and `fetch` is picked up.

```python
from __future__ import annotations

from typing import List

import httpx

from pipeline.models import RawJob
from pipeline.sources.util import html_to_text, is_remote

ATS = "acmehr"                                   # the value used in registry/boards.csv
API = "https://api.acmehr.example/{token}/jobs"  # a public, documented endpoint


def parse(data: dict, company: str) -> List[RawJob]:
    """Pure function: payload in, jobs out. Raise ValueError on an unexpected shape."""
    if not isinstance(data, dict) or "jobs" not in data:
        raise ValueError("unexpected AcmeHR payload")
    return [
        RawJob(
            company=company,
            title=(j.get("title") or "").strip(),
            location=j.get("location") or "",
            url=j.get("url") or "",              # the original posting: always required
            source=ATS,
            description=html_to_text(j.get("description")),
            remote=is_remote(j.get("location")),
        )
        for j in data["jobs"]
    ]


def fetch(token: str, company: str, client: httpx.Client) -> List[RawJob]:
    r = client.get(API.format(token=token), timeout=20)
    r.raise_for_status()
    return parse(r.json(), company)
```

Guidelines:

- **Prefer the platform's public JSON API or feed** over scraping HTML. Check robots.txt and the platform's
  terms before you write a reader. If either forbids it, don't write one.
- **Use the `client` you are given.** It applies the per-host rate limit and the RoleFerret User-Agent. Don't
  create your own client, and don't add retries that hammer a host.
- **Keep `parse` separate from network code**, so it can be tested with a saved fixture.
- **`url` must point to the original posting.** For aggregator pages, put the company's own ATS link in
  `apply_url` if you have it.
- **Never work around bot protection** (CAPTCHAs, challenge pages, logins). If you hit one, treat the board as
  unreadable.
- **Add tests:**
  - Save a small, trimmed sample response under `tests/fixtures/<ats>/`.
  - Test `parse` on that fixture, and test `fetch` with `httpx.MockTransport`. The existing
    `tests/test_sources_*.py` files show the pattern.
  - Tests must not touch the network.
- If the ATS can be recognised from a careers-page link, add it to `pipeline/atsdetect.py`, so that discovery
  can find boards for it.

You can try a reader against the registry with:

```sh
python -m pipeline.fetch --ats acmehr --limit 5 --out state/jobs.jsonl
```

## Web app

The site is a Preact + Vite app in [`web/`](web).

```sh
cd web
npm run data:dev   # copy ../data/*.json (from pipeline.publish) into public/data/
npm run dev
```

- Keep it static. Don't add a server, analytics, or requests to third-party hosts. Bundle fonts and other
  assets.
- Scoring must stay in the Web Worker. The visitor's data must stay in the browser.
- Put tests next to the code, as `src/**/*.test.ts`.

## Running tests

```sh
pytest                        # pipeline
cd web && npx vitest run      # web
cd web && npm run build       # type-check and build, as CI does
```

CI runs all of these, plus the secret scan, on every push and pull request.

## The pre-commit scan

`sh scripts/install_hooks.sh` installs a pre-commit hook that runs `scripts/scan_private.py --staged`.

- **The scan blocks commits that contain secrets:** API keys, tokens and private keys.
- **Binary files are rejected,** except images and fonts. Those are still scanned as bytes.
- **The scanner never prints a matched value,** only the file, the line and the pattern number.
- **Maintainers can add extra local patterns** in a `.private-denylist` file at the repository root: one
  case-insensitive literal per line, with `#` for comments. The file is gitignored and never committed, so
  only the built-in secret patterns run in CI.

If the scan blocks your commit, remove the value; don't bypass the hook. If a real secret was committed, rotate
it, because removing it from history isn't enough.

## Code style

- **Python:**
  - Target Python 3.9. Start modules with `from __future__ import annotations`, and use `typing` (`List`,
    `Optional`, ...) in annotations.
  - Use only the standard library plus `httpx` and `pyyaml`. Discuss any new dependency in an issue first.
  - Keep functions small and side-effect-free where you can, and pass the HTTP client in rather than creating
    one.
- **TypeScript:**
  - The code must pass strict `tsc` (`npm run typecheck`).
  - Use plain CSS, with no UI framework.
- **Comments and docs:** short and plain. Explain why, not what.
- **Commits:** small and focused, with a conventional prefix (`feat(web): ...`, `fix(pipeline): ...`,
  `docs: ...`).
