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
- **PWA & Readiness:** Installable `manifest.webmanifest`, `sw.js` service worker, 192×192 & 512×512 + SVG 5-petal jasmine icons (`#F5F2EB` / `#C89B3C` on `#181B21`), CSP/security headers, `beforeinstallprompt` install button, `uv build` wheel/sdist artifacts (`SHA256SUMS.txt`), and live Orca browser PWA verification.
- **Browser Engine Adapter & Benchmark:** Added swappable `src/yascareer/browser_adapter.py` (`ObscuraAdapter`, `HttpAdapter`, optional `PlaywrightAdapter` hook), `GET /api/browser-engine` + `browser_engine` setting (`auto`/`http`/`obscura`), `docs/BROWSER_BENCHMARK.md` (`obscura 0.2.8` at `28.10 ms` median / `26.98 MB` peak RSS), and `tests/test_browser_adapter.py`.

Portfolio: Mahdieh's MarketPulse AI and CareerPulse AI remain separate.
