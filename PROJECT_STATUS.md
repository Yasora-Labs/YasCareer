# Project status
Date: 2026-12-22
Stage: MVP + Product Completion verified locally (M0–M5; private repo pending owner review).

Completed:
- **M0:** Upstream audit (`Gsync/jobsync`, `applypack/applypack`, `h4ckf0r0day/obscura`), `docs/ADR-001-foundation.md`, `pyproject.toml`, CI workflow, smoke test.
- **M1:** SQLite schema + migrations, factual CV parser, Arbeitnow/Remotive/Greenhouse authorized adapters, FastAPI app (`127.0.0.1:8780`), jasmine Glass UI.
- **M2:** Bounded async `QueueWorker` (pause/resume/cancel/crash recovery), deterministic explainable scoring, opt-in local Ollama adapter.
- **M3:** Application workspace, factual CV/cover letter drafts, Markdown export, interview schedule, manual email import, hard confirmation gate (`CONFIRM SEND`).
- **M4:** Comprehensive test suite, synthetic demo loader, `run.sh`, `TOOLCHAIN.md`, `docs/THREAT_MODEL.md`, `THIRD_PARTY_NOTICES.md`.
- **M5:** First-run onboarding, persistent SQLite settings, JSON/SQLite backup & restore, CSV/JSON exports, source validation/toggle, response/rejection & follow-up tracking, `docs/PLATFORM_STRATEGY.md`, and live Orca browser QA.
- **PWA & Readiness:** Installable `manifest.webmanifest`, `sw.js` service worker, 192×192 & 512×512 + SVG jasmine icons, CSP/security headers, `beforeinstallprompt` install button, `uv build` wheel/sdist artifacts (`SHA256SUMS.txt`), and live Orca browser PWA verification.

Portfolio: Mahdieh's MarketPulse AI and CareerPulse AI remain separate.
