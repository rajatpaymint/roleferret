# RoleFerret Mail

An optional helper that runs on your own computer. It reads the job-alert emails that LinkedIn, iimjobs
and Wellfound send to your Gmail, **read-only**, and writes one small file, `roleferret-email-jobs.json`.
You then import that file into RoleFerret (Inbox → **Import email jobs**), and those jobs are ranked with
the rest of your inbox.

Nothing goes to a RoleFerret server; there isn't one. The helper talks only to Gmail, and the site reads
the file only in your browser.

## Install

You need Python 3.9 or newer and a clone of the repository.

```sh
git clone https://github.com/rajatpaymint/roleferret.git
cd roleferret
pipx install ./mail          # recommended: its own isolated environment
# or
pip install -e mail          # into the current environment, tracking the clone
```

This installs the `roleferret-mail` command. Its only dependency is
[`keyring`](https://pypi.org/project/keyring/), which stores the app password in your system keychain
(macOS Keychain, Windows Credential Manager, or Secret Service / KWallet on Linux).

## Set up Gmail

Gmail only lets apps like this one in with an **app password**, and app passwords need
**2-Step Verification**. Your normal Google password is never used.

1. Turn on 2-Step Verification: <https://myaccount.google.com/signinoptions/twosv>
2. Create an app password: <https://myaccount.google.com/apppasswords>. Name it "RoleFerret Mail" and
   copy the 16-character password.
3. Enable IMAP in Gmail: **Settings** (gear) → **See all settings** → **Forwarding and POP/IMAP** →
   **IMAP access: Enable IMAP** → **Save changes**.
4. Run:

   ```sh
   roleferret-mail setup
   ```

   It asks for your Gmail address and the app password (typed input is hidden), tests a read-only login,
   then saves the address in a small config file and the password in your keychain (service
   `roleferret-mail`). The config file lives at `~/.config/roleferret-mail/config.json` on Linux,
   `~/Library/Application Support/roleferret-mail/config.json` on macOS and
   `%APPDATA%\roleferret-mail\config.json` on Windows. The password is never written to a file.

You can revoke the app password at any time on the same Google page; the helper then simply stops working.

## Fetch

```sh
roleferret-mail fetch                 # the last 7 days, into ~/Downloads (or the current folder)
roleferret-mail fetch --days 14 --out ~/Desktop
roleferret-mail fetch --all-locations # also keep onsite jobs outside India
```

It prints how many alert emails it read and how many jobs it found per sender, and writes
`roleferret-email-jobs.json`. By default it keeps jobs in India and remote jobs, the same regions the site
covers; `--all-locations` keeps the rest too.

Then open RoleFerret, go to **Inbox → Import email jobs** and pick the file. Importing again later merges
new jobs in; email jobs older than 30 days are dropped. A job that is also in the site's daily data shows
once, as the site's copy. Settings → **Email jobs** shows how many you have and removes them all.

## Schedule a daily run

```sh
roleferret-mail schedule --time 08:00   # every day at 8:00 (reads the last 3 days)
roleferret-mail unschedule
```

* **macOS:** a LaunchAgent at `~/Library/LaunchAgents/com.roleferret.mail.plist`. Its output goes to
  `~/Library/Application Support/roleferret-mail/logs/fetch.log` (counts only, never email content).
  The first run may ask for permission to use the keychain or the Downloads folder; allow it, or pass
  `--out` with another folder.
* **Windows:** a Task Scheduler task named `RoleFerretMail`.
* **Linux:** a line in your user crontab, marked `# roleferret-mail`. If `crontab` isn't available, the
  line is printed for you to add to your own scheduler.

The command prints exactly what it installed. The computer has to be on and logged in at that time.

## Forget

```sh
roleferret-mail unschedule   # if you scheduled it
roleferret-mail forget       # deletes the keychain entry and the config file
```

Then revoke the app password at <https://myaccount.google.com/apppasswords>.

## What it reads, and what it doesn't

* It connects to `imap.gmail.com` over TLS with certificate checks.
* It opens **All Mail read-only** (IMAP `EXAMINE`), so it cannot change, move, label, delete or mark
  anything as read. It never issues STORE, COPY, MOVE or EXPUNGE, and fetches only with `BODY.PEEK`.
* It searches only for mail **from** `linkedin.com`, `iimjobs.com`, `wellfound.com` and `angel.co` in the
  chosen number of days. For each match it first reads just the From and Date headers and re-checks the
  sender's domain; only then does it download that one email.
* Each email is parsed in memory and dropped. Email bodies are never logged or saved.
* The output file holds, per job: title, company, location, a remote flag, the posting link, the sender
  (linkedin / iimjobs / wellfound), the email's date, the region and the ids of skill words found in the
  title. Nothing else from your mail.

## Which emails are understood

Only **LinkedIn job alerts and "jobs for you" digests**, **iimjobs alerts and recommendations**, and
**Wellfound digests** are parsed. Other mail from those senders (invitations, messages, newsletters) yields
no jobs. The Wellfound parser follows the publicly known digest layout and hasn't been checked against
many real digests yet.

Want another job board's alerts, or a fix for a layout change? Contributions are welcome: add a parser
next to the others in `roleferret_mail/`, register it in `output.py`, and add a **synthetic** sample email
to `tests/fixtures/` with a test. Please never commit a real email: rebuild its structure with fictional
companies (Acme Robotics, Globex Fintech…) and `example.com` addresses, since real alerts reveal what you
have been searching for.

## Privacy

RoleFerret Mail runs entirely on your computer. The app password stays in your system keychain, your
address in a local config file, and the jobs in a file you choose to import. Nothing is sent anywhere
except the read-only IMAP connection to Gmail. There is no telemetry.

## Development

```sh
pip install -e "mail[dev]"
python -m pytest -q mail/tests      # no network or keychain needed; IMAP is mocked
```

`roleferret_mail/features.py` is a small copy of the pipeline's feature, id and region logic, and
`roleferret_mail/vocab.json` a copy of `shared/vocab.json`, so the helper installs on its own.
`tests/test_sync.py` fails when they drift; when `shared/vocab.json` changes, copy it over.
