# Responsible use

RoleFerret indexes public job postings so that people can find work. It reads only public job boards, and it
reads them politely. This page sets out the rules that the pipeline follows, and that every contribution and
every fork is expected to follow.

## What RoleFerret reads

- **Public company job boards** hosted on applicant-tracking systems (Greenhouse, Lever, Ashby, Keka, Zoho
  Recruit, SmartRecruiters, Workable, Freshteam, Recruitee, Kula, Rippling, Breezy, BambooHR and Teamtailor).
  Wherever a platform offers a public JSON API or feed for its boards, RoleFerret uses it.
- **Public VC portfolio job boards** hosted on Consider, Getro and similar platforms.
- **Company websites:** only to find a company's job board during discovery or a suggest-a-company check.

RoleFerret never logs in, and never reads anything behind an account, a paywall or an application form.

## How it reads

- **robots.txt is respected,** including `Disallow` rules and `Crawl-delay`, wherever RoleFerret crawls pages:
  - on company websites during discovery, checked on every redirect hop
  - on VC portfolio boards that are read through their sitemaps

  A host whose `Crawl-delay` is very long isn't crawled at all.
- **ATS boards are read through the platforms' public job-board APIs, feeds and board pages,** which exist
  so that candidates can find their customers' jobs.
- **Each host is rate-limited.** Requests to one host are spaced out, and a host's `Crawl-delay` is used when
  it is longer than the default interval. Each board is fetched at most once a day.
- **Bot protection is never bypassed.** If a site serves a CAPTCHA, a challenge page or a login wall, RoleFerret
  treats the board as unreadable and moves on. It doesn't use headless browsers, rotating proxies or a disguised
  User-Agent to get around one.
- **Requests identify themselves.** Every request sends the User-Agent
  `RoleFerret/0.1 (open-source startup job index; +https://roleferret.com)`.
- **Endpoints that robots.txt disallows are not used.** For example, Getro's API is disallowed, so RoleFerret
  reads Getro boards through their public sitemap and job pages instead.

## What RoleFerret doesn't read

RoleFerret excludes sites whose terms of service forbid automated collection, even when their pages are
public. The current list:

- LinkedIn
- Naukri
- Wellfound (formerly AngelList Talent)
- Indeed
- Glassdoor
- YC Work at a Startup
- iimjobs
- hirist
- Instahyre
- Cutshort
- Foundit

Pull requests that add readers for these sites, or for any site whose terms forbid scraping, will be declined.

## Attribution

- **Every job links to its original posting.** Candidates apply on the company's own page, never through
  RoleFerret.
- **Jobs found on a VC portfolio board are credited** "via <fund> portfolio".
- **Only a short snippet of each description is published** (at most 160 characters), to help with ranking. The full posting stays on
  the company's site.

## Removing a board

If you run a job board or a company careers page and don't want it in RoleFerret, email
**hello@roleferret.com** with the board's URL. We'll add it to `registry/skip_boards.csv`, and it will drop off
the site after the next daily run. You don't have to give a reason.

## Visitors' data

- **The site has no accounts, no server and no telemetry,** and it makes no third-party requests.
- **A visitor's profile, shortlist and tracker stay in their browser.**
- **The optional AI features use the visitor's own API key.** The browser sends requests straight to the
  provider the visitor chose.

## For forks and self-hosters

The MIT license lets you run your own copy. If you do:

- keep these rules
- change the User-Agent and the contact address to your own
- honour removal requests that are sent to you

You are responsible for what your own deployment fetches.
