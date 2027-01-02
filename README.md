# RoleFerret

[![CI](https://github.com/rajatpaymint/roleferret/actions/workflows/ci.yml/badge.svg)](https://github.com/rajatpaymint/roleferret/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Every startup job in India, plus global remote, ranked for you.**

RoleFerret is a free, open-source job finder. Every morning it reads about 2,100 public startup job boards
and publishes the jobs as a static website. You say what you want in a one-minute setup, and your browser
ranks the jobs for you. You don't need an account, nothing is tracked, and there is no server.

Site: `https://roleferret.com` (planned). A fork serves its own copy at `https://<user>.github.io/roleferret/`.

<p align="center">
  <img src="docs/screenshots/landing-dark.webp" alt="RoleFerret landing page" width="820">
</p>

| Setup wizard | Ranked inbox |
| --- | --- |
| ![Choosing roles in the setup wizard](docs/screenshots/wizard-dark.webp) | ![The ranked inbox](docs/screenshots/inbox-dark.webp) |
| **Shortlist** | **Settings: optional AI** |
| ![The shortlist](docs/screenshots/shortlist-light.webp) | ![The AI section in Settings](docs/screenshots/settings-ai-light.webp) |

<p align="center">
  <img src="docs/screenshots/phone-inbox-light.webp" alt="The inbox at phone width" width="300">
</p>

## Features

- **About 41,700 jobs a day** from company job boards and VC portfolio job boards. India roles and global-remote
  roles are published as two downloads of about 1.5 MB each (gzipped).
- **A five-step setup:** choose roles, seniority, location, sectors and anything you never want to see. A live
  count shows how many jobs match as you go.
- **A ranked inbox:** every job gets a 0 to 100 score with a one-line reason. Scoring runs in a Web Worker, so
  it takes milliseconds and never blocks the page. Filters cover location, role, region, source, minimum
  score and "new today".
- **Shortlist and Tracker:** star jobs, hide the rest, and follow each application from applied to offer.
- **Export and import:** move your settings, shortlist and tracker to another device as one file, or wipe
  everything in one click.
- **Light and dark themes**, and a layout that works on a phone.
- **Optional AI with your own key:** see [Optional AI](#optional-ai).
- **Optional email alerts:** bring in the jobs from your own LinkedIn, iimjobs and Wellfound alert emails with
  [RoleFerret Mail](#jobs-from-your-alert-emails-optional).

## How it works

```
  ~2,100 public job boards                     GitHub Actions, daily at 08:00 IST
  (company ATS + VC portfolios)
             |                                  pipeline.fetch    read each board, politely
             +--------------------------------> pipeline.publish  normalise, dedupe, tag, shard
                                                        |
                                                        v
                                       data/india.json  data/remote.json  manifest.json
                                                        |
                                                        v  GitHub Pages (static files)
  +-------------------------------- your browser ------------------------------------+
  |  setup wizard -> scoring (Web Worker) -> inbox -> shortlist -> tracker            |
  |  profile, shortlist and tracker are saved in local storage and IndexedDB          |
  |  optional AI: browser --> Anthropic or OpenAI, with your own key                  |
  +-----------------------------------------------------------------------------------+
```

- **Daily fetch and deploy** (`.github/workflows/daily.yml`): this workflow fetches every active board,
  publishes `data/*.json`, builds the site and deploys it to GitHub Pages.
  - If the fetch fails, or the job count drops below half of yesterday's, it keeps yesterday's data and opens
    an issue.
- **Weekly discovery and health check** (`.github/workflows/weekly-discovery.yml`): this workflow finds new
  boards for known companies, checks existing boards, and retires boards that have gone dead.
- **The shared registry** lives in [`registry/`](registry) as plain CSV files:
  - `boards.csv`: every board, its ATS and its status
  - `companies.csv`: known companies
  - `vc_boards.csv`: VC portfolio job boards
  - `skip_boards.csv`: boards that are deliberately excluded
- **Everything else runs in the browser.** The site is plain static files, so any static host can serve it.

## Data sources and attribution

RoleFerret only reads public job boards.

- **Company job boards (ATS):** Greenhouse, Lever, Ashby, Keka, Zoho Recruit, SmartRecruiters, Workable,
  Freshteam, Recruitee, Kula, Rippling, Breezy, BambooHR and Teamtailor.
- **VC portfolio job boards:** boards hosted on Consider, Getro and other platforms. Jobs from these boards are
  credited "via <fund> portfolio".

Every job links to its original posting, and you apply on the company's own page. RoleFerret respects
robots.txt, rate-limits itself per host and never works around bot protection. It doesn't read sites whose
terms forbid it, such as LinkedIn, Naukri or Wellfound. [RESPONSIBLE_USE.md](RESPONSIBLE_USE.md) has the full
policy.

**Is your board listed and you'd rather it wasn't?** Email hello@roleferret.com and we'll remove it.
**Want a company added?** Use the [Suggest a company](../../issues/new?template=suggest-company.yml) issue
form.

## Privacy

- **There are no accounts and no server.**
- Your interests, shortlist and tracker stay in your browser (local storage and IndexedDB). They leave it only
  when you export them yourself.
- **No cookies and no tracking pixels.** Fonts are self-hosted. The public site counts anonymous page visits
  with Cloudflare Web Analytics (cookieless; it never sees your preferences, searches or shortlist, and is
  skipped when your browser sends Do Not Track). It loads only when the build sets the `CF_BEACON_TOKEN` repo
  variable, so forks and local copies send nothing.
- *Reset everything* in Settings wipes all of it.

## Match from your resume

Upload a PDF or Word resume and RoleFerret suggests your roles, level, cities, sectors and skills, with the
words it matched, for you to check before anything is saved. It runs on keyword rules
(`shared/resume_lexicon.json`, about 9,000 titles, skills and phrases across 14 role families) entirely in
your browser: no AI key, and the file never leaves your device. Jobs whose descriptions mention your rarer
skills rank higher. Better keywords are very welcome as pull requests.

## Optional AI

AI is off until you add your own Anthropic or OpenAI API key in **Settings → AI**. With a key you can:

- **Set up from your resume:** RoleFerret reads a PDF or DOCX and fills in the setup wizard for you to review.
- **Draft a tailored resume and cover letter** for a shortlisted job. A truth check flags any claim that your
  resume doesn't support.
- **Run a smart check** of your top 50 inbox jobs. It adds a one-line fit note to each job and lowers the
  score of clear mismatches.

How your key is handled:

- By default your key is kept in `sessionStorage`, so it is forgotten when you close the tab. *Remember on this
  device* keeps it longer.
- Calls go straight from your browser to the provider; RoleFerret never sees your key.
- Settings shows an estimated cost and a running monthly tally, and lets you set a monthly cap. AI calls stop
  when the cap is reached.

## Jobs from your alert emails (optional)

[RoleFerret Mail](mail/README.md) is a small command-line helper you run on your own computer. It reads the
job-alert emails that **LinkedIn, iimjobs and Wellfound** send to your Gmail, strictly read-only over IMAP with
an app password kept in your system keychain, and writes `roleferret-email-jobs.json`. Import that file in
**Inbox → Import email jobs**: the jobs are ranked with the rest, marked **✉ Email alert**, and can be filtered
by source. Jobs already in the daily data show once; email jobs are kept for 30 days and can be removed in
Settings.

```sh
pipx install ./mail        # from a clone of this repository
roleferret-mail setup      # Gmail address + app password (needs 2-Step Verification and IMAP)
roleferret-mail fetch      # writes ~/Downloads/roleferret-email-jobs.json
roleferret-mail schedule --time 08:00   # optional daily run
```

Your mail never leaves your computer and email bodies are never saved. Only those three senders' alert emails
are parsed for now; parsers for other boards are welcome, with **synthetic** sample emails (never real ones).
See the [guide](mail/README.md).

## Self-hosting

1. Fork this repository.
2. In **Settings → Pages**, set **Source** to **GitHub Actions**.
3. Optional: in **Settings → Secrets and variables → Actions → Variables**, set:
   - `SITE_URL`: your site's address, for example `https://<user>.github.io/roleferret/`. The daily run uses it
     to find yesterday's data.
   - `PAGES_LIVE` to `true`, once the site has been deployed.
4. Open **Actions → Daily fetch and deploy → Run workflow** and run it once. After that it runs every day at
   08:00 IST (02:30 UTC).

To try a quick sample first, fill in the workflow's `limit` input (for example `50`).

## Development

You need Python 3.9 or later and Node 20 or later.

```sh
# Pipeline
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
python -m pipeline.fetch --limit 50 --out state/jobs.jsonl   # a sample of 50 boards
python -m pipeline.publish --in state/jobs.jsonl             # writes data/*.json

# Web app
cd web
npm ci
npm run data:dev     # copies ../data/*.json into web/public/data/
npm run dev
```

Run the tests:

```sh
pytest
cd web && npx vitest run
```

Install the pre-commit hook, which blocks secrets from being committed:

```sh
sh scripts/install_hooks.sh
```

The repository layout:

| Path | Contents |
| --- | --- |
| `pipeline/` | the fetcher, publisher, rate limiter and board discovery |
| `pipeline/sources/` | one reader per ATS or VC platform |
| `registry/` | the shared board and company registry (CSV) |
| `shared/` | role families and vocabulary, used by both the pipeline and the web app |
| `web/` | the Preact + Vite single-page app |
| `tests/` | the pipeline tests (the web tests sit next to the code, as `*.test.ts`) |

## Contributing

Contributions are welcome, especially new job-board readers and board suggestions.
[CONTRIBUTING.md](CONTRIBUTING.md) explains how to contribute.

## License

[MIT](LICENSE). Job postings belong to the companies that published them.
