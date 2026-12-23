<p align="center"><img src="assets/icon.svg" width="96" alt="YasCareer logo"></p>

# YasCareer

Discover. Match. Apply.

An independent, open-source, local-first job discovery, explainable matching, and application workspace from Yasora Labs.

**Status:** MVP + PWA support implemented (M0–M5 + PWA). Localhost-only (`127.0.0.1:8780`), SQLite-backed, zero paid APIs required.

## Quick Start

```bash
# 1. Install dependencies
uv sync --dev

# 2. (Optional) Load synthetic demo data (zero real personal data)
uv run python -m yascareer.demo

# 3. Launch local server on http://127.0.0.1:8780
./run.sh
# or: uv run yascareer
```

## Key Capabilities
- **Local-first persistence:** SQLite (`WAL` mode) with forward SQL migrations in `src/yascareer/migrations/`.
- **Factual CV import:** Local PDF/text extraction (`pypdf`) into a user-editable profile. Never invents skills or claims.
- **Authorized job feeds:** Public JSON adapters for Arbeitnow, Remotive, and Greenhouse boards with rate limits, retries, canonical URL normalization, and cross-source deduplication.
- **Bounded background worker:** Pause, resume, cancel, retry backoff, and crash recovery.
- **Explainable scoring:** Deterministic 0–100 score with per-criterion breakdown, user-adjustable weights, and clear separation between missing data (e.g., undisclosed salary) and explicit rejection.
- **Application workspace & confirmation gate:** Factual CV/cover letter drafts, Markdown export, stage/follow-up/rejection tracking, interview schedule, manual email classification, and a server-enforced confirmation gate (`CONFIRM SEND`) before marking any application as sent.
- **Settings, backup & exports:** Persistent dark/light theme and RTL/LTR direction in SQLite, JSON and SQLite binary backups, JSON restore, and CSV/JSON exports for jobs and applications.
- **Opt-in local AI:** Ollama adapter (`YASCAREER_OLLAMA_ENABLED=1`) disabled by default.
- **Jasmine Glass UI & Installable PWA:** Responsive dark/light theme, RTL/LTR toggle, first-run onboarding, accessible dialogs (`Esc` to close), `manifest.webmanifest`, `sw.js` offline shell precache (never caching `/api/*` errors), geometric jasmine SVG/PNG icons, and strict CSP headers.

## Verification

```bash
uv run ruff check src tests
uv run pytest -q
```

See [ADR-001](docs/ADR-001-foundation.md), [architecture](docs/ARCHITECTURE.md), [platform strategy](docs/PLATFORM_STRATEGY.md), [threat model](docs/THREAT_MODEL.md), [security](SECURITY.md), [toolchain](TOOLCHAIN.md), and [third-party notices](THIRD_PARTY_NOTICES.md).

## Install per platform
YasCareer is a local Python server (FastAPI + SQLite) with an installable PWA front end. One codebase serves every platform through the browser; there are no native installers.

| Platform | How | Verified |
|---|---|---|
| macOS (Apple Silicon) | `uv sync && ./run.sh`, open http://127.0.0.1:8780 | yes |
| Linux / Windows / macOS Intel | same commands (needs Python 3.12+ and uv) | not verified on these hosts; manual CI workflow `build-matrix.yml` prepared |
| Android | Chrome on the emulator loaded the app via `adb reverse` and offered "Install and create shortcut" | emulator only, no physical device |
| iPhone / iPad | Safari "Add to Home Screen" when served over HTTPS or localhost | emulated UA/viewport only; no iOS device |

## Screenshots
`docs/evidence/` holds desktop 1280x800 (dark, light + RTL), phone 390x844 and Android emulator captures, all with synthetic data.

## Limitations (honest list)
- Single user, localhost only; no accounts or sync between devices.
- Database and backups are unencrypted (rely on disk encryption).
- Feeds: Arbeitnow, Remotive, Greenhouse public APIs only; coverage depends on them.
- Matching is rule-based and explainable, not a learned model; accuracy tested on small labelled synthetic fixtures only.
- Applications are never sent by the app; it only tracks them after your explicit confirmation.
- Reminders are in-app follow-up dates; no OS push notifications.
- Local AI (Ollama) is optional and off by default.
- MIT licence; the owner confirms it before publication.
