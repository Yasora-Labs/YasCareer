<p align="center"><img src="assets/icon.svg" width="96" alt="YasCareer logo"></p>

# YasCareer

**Discover. Match. Apply.** A local-first job search workspace for people who want to keep their CV and applications on their own computer: it finds jobs from public feeds, scores each one with a visible breakdown, and tracks your applications. Runs on macOS, Linux and Windows with Python, and in the browser of an Android or Apple phone. Alpha.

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

- Profile from your CV: reads PDF or text on your computer into a profile you can edit. It does not add skills you did not write.
- Jobs from public feeds: Arbeitnow, Remotive and Greenhouse boards, with rate limits, retries, and removal of the same job found twice.
- A 0 to 100 match score with a score for each criterion (skills, role, work model, language, location, salary). You can change the weights. Missing data, such as an undisclosed salary, is not treated as a rejection.
- Applications: factual cover letter and CV drafts, Markdown export, stages, follow-up dates, interviews, and notes on replies and rejections.
- Nothing is sent for you. An application is only marked as sent after you type `CONFIRM SEND`.
- Backup and restore (JSON or SQLite), CSV and JSON export.
- Dark and light theme, left-to-right and right-to-left, installable as a web app (PWA).
- In-app update from GitHub Releases.
- Optional AI writing help for the CV and cover letter, off unless you turn it on: a local Ollama model (installable from Settings), or Claude Code, Codex, OpenCode or Antigravity if you already use one. The cloud tools receive your profile and the job text.

## Platform status

| Ready | In development | Open |
|---|---|---|
| macOS (release 0.1.0, run from the browser); macOS Apple silicon desktop app (built and smoke-tested locally); Linux amd64 `.deb` (installed and smoke-tested in Docker) | Windows desktop app (built in CI, installer not run on a clean PC); macOS Intel (built in CI, not run); Android app (emulator, connects to a YasCareer server, `mobile/`); iPhone app (simulator shows the connect screen only) | Store releases; running the backend on the phone |

## Install

YasCareer is a Python server with a browser interface; there are no native installers. Needs Python 3.11 or newer.

```bash
pip install yascareer-0.1.0-py3-none-any.whl     # from the release page; or: uv tool install ...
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

Your profile, CV text, jobs and applications stay in a SQLite file on your computer. The page is served on `127.0.0.1` only and the browser never talks to other sites. The program itself uses the network to fetch the public job feeds you enable and, when you ask, to check GitHub for updates. There is no telemetry. The database and backups are not encrypted: use disk encryption.

## Limits

One user on one computer; no sync between devices. Matching is rule-based, not a learned model, and has only been checked on small synthetic examples. Reminders are dates inside the app, not system notifications. Coverage depends on the three public feeds.

## Tools and technologies

- Python 3.11+, FastAPI and Uvicorn, SQLite (WAL, migrations in `src/yascareer/migrations/`), `pypdf`, `httpx`, Pydantic.
- Plain HTML, CSS and JavaScript front end with a service worker and web manifest (PWA); no front-end build step.
- Packaging with `uv` (wheel and sdist); tests with `pytest` (100 tests) and `ruff`; GitHub Actions.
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
