# YasCareer v0.1.0 (draft, not published)

First public release of YasCareer: a local-first job discovery, explainable matching and application
workspace from Yasora Labs. It runs on your own machine at `http://127.0.0.1:8780`, stores data in a local
SQLite file and needs no paid API.

## What it does
- Imports your CV (PDF or text) into a profile you edit; it never invents skills.
- Fetches jobs from public feeds (Arbeitnow, Remotive, Greenhouse boards), de-duplicates them and scores each
  one 0-100 with a visible per-criterion breakdown and adjustable weights.
- Tracks applications, follow-up reminders and interviews. Nothing is ever sent for you; marking an
  application as sent needs an explicit `CONFIRM SEND`.
- Backup and restore (JSON and SQLite), CSV/JSON export, dark/light theme, RTL/LTR, installable PWA.

## How to run
Requires Python 3.12+.

```bash
pip install yascareer-0.1.0-py3-none-any.whl   # or: uv tool install yascareer-0.1.0-py3-none-any.whl
yascareer                                       # then open http://127.0.0.1:8780
```

From source: `uv sync --dev && ./run.sh`. Verify a download with `shasum -a 256 -c SHA256SUMS`.

## In-app updates
Settings > Updates checks this repository's latest GitHub release (at most once per 24 hours; it can be turned
off). If a newer release exists you see its notes and can install it, skip it or ignore it. An update downloads the
`.whl` and `SHA256SUMS` from this repository only, refuses to install on any checksum mismatch, copies your
database to `update-backup/`, runs `pip install --upgrade` in the app's own Python environment and asks for a
restart. Your data is never replaced; the backup is removed after the new version starts, otherwise Settings offers
"Restore data backup". Beta releases only appear if you enable "Include beta releases".

## Known limits
Single user, localhost only, unencrypted database (use disk encryption), rule-based matching, no OS push
notifications, only macOS (Apple Silicon) verified; Linux/Windows/mobile not verified on real hosts.
See README for the full list. Licence: MIT (owner confirms before publication).

## Assets
`yascareer-0.1.0-py3-none-any.whl`, `yascareer-0.1.0.tar.gz`, `SHA256SUMS`.
