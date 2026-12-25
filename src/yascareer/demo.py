"""Synthetic demo data loader for YasCareer. Zero real personal data."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from yascareer.adapters import NormalizedJob
from yascareer.db import db_session, utc_now
from yascareer.repository import get_profile, update_profile, upsert_jobs
from yascareer.worker import QueueWorker


def _profile_is_empty(conn: sqlite3.Connection) -> bool:
    prof = get_profile(conn)
    default_name = prof["display_name"] in ("", "Candidate")
    return default_name and not (prof["skills"] or prof["headline"] or prof["has_cv_text"])


def _demo_source_id(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM sources WHERE name = 'Synthetic demo'").fetchone()
    if row:
        return int(row["id"])
    now = utc_now()
    with conn:
        cur = conn.execute(
            "INSERT INTO sources (name, adapter_type, config_json, enabled, last_status, "
            "created_at, updated_at) VALUES ('Synthetic demo', 'manual', '{}', 0, 'idle', ?, ?)",
            (now, now),
        )
    return int(cur.lastrowid)


def load_synthetic_demo_into_conn(
    conn: sqlite3.Connection, *, overwrite_profile: bool = False
) -> dict[str, int]:
    """Load synthetic demo jobs; replace the profile only if empty or explicitly confirmed."""
    keep_profile = not overwrite_profile and not _profile_is_empty(conn)
    demo_profile = {
        "display_name": "Alex Demo",
        "headline": "Backend & Platform Engineer (Synthetic Demo)",
        "skills": ["python", "fastapi", "sqlite", "docker", "linux", "pytest"],
        "languages": ["en", "de"],
        "target_roles": ["Backend Engineer", "Platform Engineer"],
        "seniority": "senior",
        "remote_rule": "remote_only",
        "max_travel_percent": 0,
        "country": "DE",
        "salary_min": 75000,
        "salary_currency": "EUR",
        "exclusions": ["crypto"],
    }
    if not keep_profile:
        update_profile(conn, demo_profile)
    demo_jobs = [
        NormalizedJob(
            external_id="demo-1",
            canonical_url="https://example.invalid/jobs/demo-backend-de",
            dedupe_key="example|backend-de|remote",
            title="Senior Backend Engineer (Python / FastAPI)",
            company="Nordlicht Systems GmbH (Demo)",
            location="Berlin, Germany (100% Remote)",
            country="DE",
            work_model="remote",
            travel_required=0,
            languages=["en", "de"],
            seniority="senior",
            salary_min=80000,
            salary_max=95000,
            salary_currency="EUR",
            description=(
                "Build local-first Python, FastAPI, SQLite, and Docker services. No travel."
            ),
            requirements=["python", "fastapi", "sqlite", "docker"],
            posted_at="2026-12-21",
        ),
        NormalizedJob(
            external_id="demo-2",
            canonical_url="https://example.invalid/jobs/demo-platform-eu",
            dedupe_key="example|platform-eu|remote",
            title="Platform Engineer (Linux / Pytest)",
            company="AlpenCloud AG (Demo)",
            location="Remote, EU",
            country="EU",
            work_model="remote",
            travel_required=0,
            languages=["en"],
            seniority="mid",
            salary_min=None,
            salary_max=None,
            salary_currency=None,
            description="Maintain Linux and Python automation with pytest. Salary undisclosed.",
            requirements=["python", "linux", "pytest"],
            posted_at="2026-12-20",
        ),
    ]
    res = upsert_jobs(conn, _demo_source_id(conn), demo_jobs)
    worker = QueueWorker(conn)
    scored = worker._score_all_active()
    return {**res, "scored": scored, "profile_kept": int(keep_profile)}


def load_synthetic_demo(db_path: str | Path | None = None) -> dict[str, int]:
    """Populate SQLite with synthetic demo profile and jobs."""
    with db_session(db_path) as conn:
        return load_synthetic_demo_into_conn(conn)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m yascareer.demo",
        description="Populate the YasCareer SQLite database with synthetic demo profile and jobs.",
    )
    parser.parse_args(argv)
    summary = load_synthetic_demo()
    print(f"Loaded synthetic demo: {summary}")


if __name__ == "__main__":
    main()
