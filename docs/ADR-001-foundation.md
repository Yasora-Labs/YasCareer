# ADR-001: YasCareer Foundation & Stack Selection

- **Date:** 2026-12-22
- **Status:** Accepted
- **Owner:** Yasora Labs

## Context

YasCareer requires a local-first, open-source job discovery, matching, and application-tracking assistant that:
- Binds to `127.0.0.1` by default with SQLite persistence and explicit migrations.
- Requires zero paid APIs or external database servers (no mandatory PostgreSQL or Docker).
- Supports one-command local launch, bounded background workers, deterministic explainable scoring, opt-in local Ollama integration, and a responsive jasmine Glass UI.
- Enforces strict truthfulness (no invented CV claims), rate-limited authorized sources only, no anti-bot/CAPTCHA evasion, and an explicit user confirmation gate before any external application submission.

## Upstream Audit (Pinned 2026-12-22)

1. **`Gsync/jobsync`**
   - **Revision:** `f51ca8ba2872782fe5618f74fb2bdc2c73674ace` (2026-12-21, v1.3.0)
   - **License:** MIT
   - **Stack:** Next.js, Prisma 7 (`@prisma/adapter-pg`), PostgreSQL, `@ai-sdk/{openai,google,deepseek,openai-compatible}`, Nivo, Radix UI.
   - **Assessment:** Feature-rich, but coupled to PostgreSQL and a heavy Next.js/cloud-AI stack. Adapting it to pure SQLite, zero-build local launch, and Yasora's jasmine Glass UI would require ripping out the persistence and UI layers.

2. **`applypack/applypack`**
   - **Revision:** `b6c6e7de0282bdd6801d2b624f3cb77e7efb825f` (2026-12-19, v2.76.3)
   - **License:** MIT
   - **Stack:** TypeScript, Prisma, PostgreSQL, Tailwind CSS, Docker/Wrangler.
   - **Assessment:** Strong domain concepts (verification, non-flattering resume scoring, source adapters), but also Postgres-bound and structured around its own server/worker split.

3. **`h4ckf0r0day/obscura`**
   - **Revision:** `0f9348591242e319a7c08f20ac58f96d58a403dc` (2026-12-21, v0.1.0; local binary probed at `v0.2.8`)
   - **License:** Apache-2.0
   - **Stack:** Rust workspace (`obscura-dom`, `obscura-cdp`, `obscura-js`, etc.).
   - **Assessment:** Standalone headless browser engine. Integrated via a swappable `BrowserAdapter` protocol in `src/yascareer/browser_adapter.py` (`ObscuraAdapter` + `HttpAdapter` fallback + optional `PlaywrightAdapter` hook), benchmarked in `docs/BROWSER_BENCHMARK.md` (`28.10 ms` median, `26.98 MB` peak RSS vs `197.72 ms` / `82.98 MB` Chromium headless shell). Obscura's `--stealth` mode remains disabled by policy, and JSON feeds continue using `HttpAdapter` (`1.03 ms` median).

## Decision

Build a **clean, independent, local-first implementation** in **Python 3 + FastAPI + SQLite + Uvicorn** (with `uv` for reproducible environment management and `pytest` + `ruff` for testing/linting), serving a zero-build, responsive **jasmine Glass UI** directly from the local service.

We retain `Gsync/jobsync`, `applypack/applypack`, and `h4ckf0r0day/obscura` as architectural references with proper attribution in `THIRD_PARTY_NOTICES.md`, without copying GPL/incompatible code or inheriting PostgreSQL/cloud-AI coupling.

## Consequences

- **Pros:**
  - Single-command local startup (`uv run yascareer` or `./run.sh`) with zero external DB or Node build chain required at runtime.
  - Native `sqlite3` with deterministic forward SQL migrations, WAL mode, and easy local backup/export.
  - Typed Pydantic schemas + FastAPI OpenAPI docs + fast `pytest` suite.
  - Clean separation for authorized ATS/feed adapters, bounded async background worker, and explicit confirmation gates.
- **Cons:**
  - We own the core schema, adapters, and UI components directly (mitigated by keeping modules small, well-tested, and free of bloat).
