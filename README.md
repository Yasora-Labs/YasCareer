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
