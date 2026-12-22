"""Synthetic demo data loader for YasCareer. Zero real personal data."""

from __future__ import annotations

from pathlib import Path

from yascareer.adapters import NormalizedJob
from yascareer.db import db_session
from yascareer.repository import update_profile, upsert_jobs
from yascareer.worker import QueueWorker


def load_synthetic_demo(db_path: str | Path | None = None) -> dict[str, int]:
    """Populate SQLite with synthetic demo profile and jobs."""
    with db_session(db_path) as conn:
        update_profile(
            conn,
            {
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
            },
        )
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
        res = upsert_jobs(conn, 1, demo_jobs)
        worker = QueueWorker(conn)
        scored = worker._score_all_active()
        return {**res, "scored": scored}


if __name__ == "__main__":
    summary = load_synthetic_demo()
    print(f"Loaded synthetic demo: {summary}")
