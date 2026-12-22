"""SQLite connection, deterministic migrations, and redaction helpers."""

from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
DEFAULT_DB_PATH = Path("data") / "yascareer.db"

_SECRET_PATTERNS = [
    (
        re.compile(r"(?i)(api[_-]?key|token|secret|password|authorization)\s*[:=]\s*\S+"),
        r"\1=[REDACTED]",
    ),
    (re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    (re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"), "[REDACTED_EMAIL]"),
]


def utc_now() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def redact_sensitive(text: str) -> str:
    """Redact emails, tokens, and secrets from logs or diagnostics."""
    result = text
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def get_db_path(explicit_path: str | Path | None = None) -> Path:
    """Resolve database path from explicit arg, env var, or local default."""
    if explicit_path is not None:
        return Path(explicit_path)
    env_path = os.environ.get("YASCAREER_DB_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection configured for local-first concurrency."""
    resolved = get_db_path(db_path)
    if not resolved.parent.exists():
        resolved.parent.mkdir(parents=True, mode=0o700)  # only dirs we create are restricted
    conn = sqlite3.connect(str(resolved), check_same_thread=False)
    if os.name == "posix" and resolved.exists():
        resolved.chmod(0o600)  # CV text and drafts are private; WAL sidecars inherit this mode
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def run_migrations(conn: sqlite3.Connection) -> list[str]:
    """Apply pending SQL migrations in filename order. Returns applied versions."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL);"
    )
    applied = {
        row["version"]
        for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    newly_applied: list[str] = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        version = path.name
        if version in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        with conn:
            conn.executescript(sql)
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (version, utc_now()),
            )
        newly_applied.append(version)
    return newly_applied


def seed_defaults(conn: sqlite3.Connection) -> None:
    """Ensure baseline profile, Germany remote preset, and default public source exist."""
    now = utc_now()
    profile_count = conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
    if profile_count == 0:
        conn.execute(
            """
            INSERT INTO profiles (
                display_name, headline, summary, skills_json, languages_json,
                target_roles_json, seniority, remote_rule, max_travel_percent,
                country, salary_min, salary_currency, exclusions_json, raw_cv_text,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Candidate",
                "",
                "",
                "[]",
                '["en"]',
                "[]",
                "mid",
                "remote_only",
                0,
                "DE",
                None,
                "EUR",
                "[]",
                "",
                now,
                now,
            ),
        )

    sp_count = conn.execute("SELECT COUNT(*) FROM search_profiles").fetchone()[0]
    if sp_count == 0:
        conn.execute(
            """
            INSERT INTO search_profiles (
                name, preset_key, query, country, remote_only, no_travel,
                languages_json, min_salary, active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Germany 100% Remote (No Travel)",
                "germany_remote_no_travel",
                "",
                "DE",
                1,
                1,
                '["en", "de"]',
                None,
                1,
                now,
                now,
            ),
        )

    src_count = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
    if src_count == 0:
        conn.execute(
            """
            INSERT INTO sources (
                name, adapter_type, config_json, rate_limit_seconds, enabled, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Arbeitnow Public Job Board",
                "arbeitnow",
                '{"url": "https://www.arbeitnow.com/api/job-board-api"}',
                2.0,
                1,
                now,
                now,
            ),
        )
    conn.commit()


@contextmanager
def db_session(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a migrated SQLite connection."""
    conn = connect(db_path)
    try:
        run_migrations(conn)
        seed_defaults(conn)
        yield conn
    finally:
        conn.close()
