<p align="center"><img src="assets/icon.svg" width="96" alt="YasCareer logo"></p>

# YasCareer

**Discover. Match. Apply.** A local-first job search workspace for people who want to keep their CV and applications on their own computer: it finds jobs from public feeds across Germany, Switzerland, Austria (DACH) and international markets, screens and audits each role against your real CV, builds both ATS-safe and Visual A4 CVs & Cover Letters, prepares role-specific interview briefs, and tracks your conversion funnel. Runs on macOS, Linux and Windows with Python, and in the browser of an Android or Apple phone.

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
- **Visual CV Studio & Matching Visual A4 Cover Letters:** Design your CV with a local photo (upload or browser webcam capture), 1-column or 2-column layout, 5 accent themes, typography (`sans`, `serif`, `humanist`) and density (`comfortable`, `compact`, `spacious`) presets, section reordering, Main/Sidebar placement, curated SVG icons, live A4 preview, and dual export (**Visual A4 HTML/Print PDF** for both CV and Cover Letter alongside clean single-column **ATS PDF**, **DOCX**, and **Markdown**).
- **Precision matching & deterministic ATS audit:** Scores each job (0–100) with exact skill-match percentages, CEFR language level parsing (A1–C2), years-of-experience parsing, FX-normalized salary comparison (EUR/CHF/USD/GBP), must-have vs. nice-to-have gap detection, verbatim CV evidence, and Dismiss / Block-company feedback controls.
- **Germany (DE), Switzerland (CH), Austria (AT) & international sources:** Dedicated public packs including Bundesagentur für Arbeit, Arbeitnow, Remotive, Jobicy, Himalayas, RemoteOK, The Muse, SwissDevJobs/GermanTechJobs RSS, and JobPosting JSON-LD, plus exact job `opened_at` timestamps and newest-first sorting.
- **Direct company ATS & job-alert import:** Auto-detects and syncs Personio, Greenhouse, Lever, Ashby, SmartRecruiters, and Workable boards (plus optional Adzuna/Jooble API adapters), and parses plain-text/HTML/`.eml` job alerts from LinkedIn, XING, StepStone, Indeed, Glassdoor, Welcome to the Jungle, Wellfound, and Monster without scraping restricted sites.
- **Scheduled Autopilot, Auto-Apply Mode & Notification Center:** Runs scheduled sync + local `.eml` folder watching + scoring + assisted batch tailoring of bilingual (EN/DE) CVs & cover letters, surfaces a Daily Digest and local Notification Center, and enforces an explicit `CONFIRM SEND` gate before any application is marked sent.
- **Interview Prep & AI grounding check:** Generates role- and company-specific **Prepare for interview** briefs (verified strengths, core gaps, likely technical/behavioral questions, company checklist) and runs a grounding diff check on optional AI-assisted drafts to flag any unverified skills.
- **Local Analytics & Conversion Funnel:** Tracks Discovered → Shortlisted → Applied → Confirmed Sent → Interviewing → Offer conversion rates, per-source and per-country response rates, and top missing skills across active roles—100% locally.
- **Backup, restore, exports & installable PWA:** Full JSON (including CV revisions and Visual CV Studio design/photo) and SQLite backups, CSV/JSON exports, dark/light themes, installable PWA, and SHA256-verified in-app updates from GitHub Releases.

## Platform status

| Ready | In development | Open |
|---|---|---|
| macOS (run from the browser); macOS Apple silicon desktop app (built and smoke-tested locally); Linux amd64 `.deb` (installed and smoke-tested in Docker) | Windows desktop app (built in CI, installer not run on a clean PC); macOS Intel (built in CI, not run); Android app (emulator, connects to a YasCareer server, `mobile/`); iPhone app (simulator shows the connect screen only) | Store releases; running the backend on the phone |

## Install

YasCareer is a Python server with a browser interface; desktop builds are also packaged via CI. Needs Python 3.11 or newer.

```bash
pip install yascareer-0.2.0-py3-none-any.whl     # from the release page; or: uv tool install ...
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

Your profile, CV text, photo, Visual CV design, tailored CV revisions, jobs and applications stay in a SQLite file on your computer. The page is served on `127.0.0.1` only and the browser never talks to other sites. The program itself uses the network to fetch the public job feeds you enable and, when you ask, to check GitHub for updates. There is no telemetry. The database and backups are not encrypted: use disk encryption.

## Tools and technologies

- Python 3.11+, FastAPI and Uvicorn, SQLite (WAL, migrations in `src/yascareer/migrations/`), `pypdf`, `httpx`, Pydantic, pure-Python PDF/DOCX exporters (`zipfile`/`xml.etree.ElementTree`).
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
