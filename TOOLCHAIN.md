# Toolchain & Verification

- **Runtime:** Python 3.11+ (verified on Python 3.13.18 via `uv`)
- **Web & API:** FastAPI + Uvicorn (default bind `127.0.0.1:8780`)
- **Database:** SQLite 3 (`WAL` mode, foreign keys enabled, forward SQL migrations in `src/yascareer/migrations/`)
- **PDF Parsing:** `pypdf` (local-only, zero external calls)
- **HTTP Client:** `httpx` (polite rate limits + bounded retries for authorized public JSON APIs)
- **Lint & Tests:** `ruff` (`uv run ruff check src tests`) + `pytest` (`uv run pytest -q`)
- **CI:** `.github/workflows/ci.yml`
