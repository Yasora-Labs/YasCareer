<p align="center"><img src="assets/icon.svg" width="96" alt="YasCareer logo"></p>

# YasCareer

**Discover. Match. Apply.** A local-first job search workspace for people who want to keep their CV and applications on their own computer: it finds jobs from public feeds across Germany/DACH and international markets, screens and audits each role against your real CV, tailors grounded ATS-friendly CVs, and tracks your applications. Runs on macOS, Linux and Windows with Python, and in the browser of an Android or Apple phone. Alpha.

A Yasora Labs product. Independent and open source.

### [⬇ Download](https://github.com/Yasora-Labs/YasCareer/releases/latest) (Python package) · [⭐ Star this project](https://github.com/Yasora-Labs/YasCareer) · [Issues](https://github.com/Yasora-Labs/YasCareer/issues/new)

It is a small web app served only on your own machine (`127.0.0.1`), with a SQLite file as its storage. No account and no paid service is needed.

| Home | Job list | Score breakdown |
|---|---|---|
| <img src="docs/screenshots/phone-home.png" width="240" alt="Home with counters and job filters"> | <img src="docs/screenshots/phone-jobs.png" width="240" alt="Two jobs with a match percentage each"> | <img src="docs/screenshots/phone-score.png" width="240" alt="The score of one job split into skills, role, work model, language, location and salary"> |

<img src="docs/screenshots/desktop-discover.png" width="740" alt="Discover: counters, filters and two jobs with match scores">

<img src="docs/screenshots/desktop-applications.png" width="740" alt="Applications: a draft with its cover letter, stage and follow-up date">

*Made-up demo profile and jobs, loaded with `python -m yascareer.demo`; the pictures were taken in a browser at 1280 and 390 pixels wide.*

## Features

- **CV ingestion, canonical sections & stack auto-detection:** Reads PDF, DOCX, or plain-text CVs locally into editable canonical sections, detects your primary tech stacks (Java/JVM, Python, TypeScript, Cloud/DevOps, Data/ML, .NET, Go, Rust, Mobile) with synonym-aware skill matching, and never invents skills or experience.
- **Deterministic ATS audit & grounded CV tailoring:** Scores each job (0–100) with alias-aware keyword matching, must-have vs. nice-to-have gap detection, ATS layout/section hygiene checks, verbatim CV evidence, saved per-job CV revisions, and clean single-column ATS-friendly **DOCX** and **Markdown** export.
- **Germany/DACH & 12 international source packs:** Public feeds including Bundesagentur für Arbeit (Jobsuche), Arbeitnow, Remotive, We Work Remotely, RSS/Atom, and JobPosting JSON-LD, plus one-click country & auto-stack source setup.
- **Direct company ATS & optional API-key adapters:** Auto-detects and syncs Personio, Greenhouse, Lever, Ashby, SmartRecruiters, and Workable boards, plus optional Adzuna and Jooble API adapters, with per-domain rate limits, ETag/Last-Modified caching, and cross-source deduplication.
- **Job alert email/link import (no scraping):** Paste plain-text or HTML job alerts from LinkedIn, XING, StepStone, Indeed, Glassdoor, Welcome to the Jungle, Wellfound, or Monster to parse jobs (including salary hints) directly into your local deduplication and CV-screening pipeline.
- **Applications & confirmation gate:** Factual cover letter and CV drafts, Markdown export, stages, follow-up dates, interviews, and notes on replies and rejections. Nothing is sent for you—an application is only marked as sent after you type `CONFIRM SEND`.
- **Backup, restore & exports:** Full JSON (including CV revisions) and SQLite backups, CSV and JSON exports.
- **Installable PWA & desktop ready:** Dark and light themes, installable as a web app (PWA), in-app updates from GitHub Releases, and optional local/CLI AI writing help (off by default).

## Platform status

| Ready | In development | Open |
|---|---|---|
| macOS (release 0.1.0, run from the browser); macOS Apple silicon desktop app (built and smoke-tested locally); Linux amd64 `.deb` (installed and smoke-tested in Docker) | Windows desktop app (built in CI, installer not run on a clean PC); macOS Intel (built in CI, not run); Android app (emulator, connects to a YasCareer server, `mobile/`); iPhone app (simulator shows the connect screen only) | Store releases; running the backend on the phone |

## Install

YasCareer is a Python server with a browser interface; there are no native installers. Needs Python 3.11 or newer.

```bash
pip install yascareer-0.1.2-py3-none-any.whl     # from the release page; or: uv tool install ...
yascareer                                         # then open http://127.0.0.1:8780
```

From a checkout: `uv sync --dev && ./run.sh`. Try it with demo data first: `uv run python -m yascareer.demo`.

| Platform | How | Tested |
|---|---|---|
| macOS (Apple silicon) | commands above | Yes |
| Linux, Windows, macOS Intel | same commands | CI runs the tests; a manual build-matrix workflow exists; not run on these machines by hand |
| Android | Chrome: Install app | Emulator only, no physical phone |
| iPhone, iPad | Safari: Add to Home Screen | Emulated view only, no iOS device |

## Privacy

Your profile, CV text, tailored CV revisions, jobs and applications stay in a SQLite file on your computer. The page is served on `127.0.0.1` only and the browser never talks to other sites. The program itself uses the network to fetch the public job feeds you enable and, when you ask, to check GitHub for updates. There is no telemetry. The database and backups are not encrypted: use disk encryption.

## Tools and technologies

- Python 3.11+, FastAPI and Uvicorn, SQLite (WAL, migrations in `src/yascareer/migrations/`), `pypdf`, `httpx`, Pydantic, stdlib `zipfile`/`xml.etree.ElementTree` for DOCX intake & export.
- Plain HTML, CSS and JavaScript front end with a service worker and web manifest (PWA); no front-end build step.
- Packaging with `uv` (wheel and sdist); tests with `pytest` and `ruff`; GitHub Actions.
- Development: human-led, with AI-assisted engineering, automated and browser tests. See [TOOLCHAIN.md](TOOLCHAIN.md).

## Build and test

```bash
uv sync --dev
uv run ruff check src tests
uv run pytest -q
```

More: [architecture](docs/ARCHITECTURE.md), [platform strategy](docs/PLATFORM_STRATEGY.md), [threat model](docs/THREAT_MODEL.md), [security](SECURITY.md), [user guide](docs/USER_GUIDE.md), [third-party notices](THIRD_PARTY_NOTICES.md).

## License

[MIT](LICENSE).
