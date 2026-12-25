"""M1 tests: migrations, CV parsing, authorized adapters, deduplication, and FastAPI routes."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from yascareer.adapters import (
    BlockedSourceError,
    canonicalize_url,
    parse_arbeitnow_payload,
    parse_greenhouse_payload,
)
from yascareer.app import create_app
from yascareer.cv_parser import parse_cv_text
from yascareer.db import db_session
from yascareer.repository import search_jobs, upsert_jobs


def test_migrations_and_defaults(tmp_path: Path) -> None:
    db_file = tmp_path / "test.db"
    with db_session(db_file) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for expected in (
            "profiles",
            "search_profiles",
            "jobs",
            "sources",
            "queue_jobs",
            "applications",
            "interviews",
            "events",
        ):
            assert expected in tables

        preset = conn.execute(
            "SELECT preset_key, remote_only, no_travel, country FROM search_profiles LIMIT 1"
        ).fetchone()
        assert preset["preset_key"] == "germany_remote_no_travel"
        assert preset["remote_only"] == 1
        assert preset["no_travel"] == 1
        assert preset["country"] == "DE"


def test_cv_parser_truthfulness() -> None:
    cv = (
        "Senior Backend Engineer\n"
        "candidate@example.com | +49 170 0000000\n"
        "Skills: Python, FastAPI, SQLite, Docker, pytest.\n"
        "Languages: English, German.\n"
    )
    parsed = parse_cv_text(cv)
    assert "python" in parsed.skills
    assert "fastapi" in parsed.skills
    assert "sqlite" in parsed.skills
    # Must NOT invent skills not in CV
    assert "rust" not in parsed.skills
    assert "kubernetes" not in parsed.skills
    assert parsed.languages == ["en", "de"]
    assert parsed.seniority == "senior"
    assert "Backend Engineer" in parsed.target_roles


def test_blocked_domain_and_canonical_url() -> None:
    clean = canonicalize_url("https://boards.greenhouse.io/acme/jobs/123/?utm_source=x&ref=y")
    assert clean == "https://boards.greenhouse.io/acme/jobs/123"

    try:
        canonicalize_url("https://www.linkedin.com/jobs/view/12345")
        assert False, "Expected BlockedSourceError"
    except BlockedSourceError:
        pass


def test_adapter_normalization_and_dedupe(tmp_path: Path) -> None:
    arbeitnow_sample = {
        "data": [
            {
                "slug": "acme-python-1",
                "company_name": "Acme GmbH",
                "title": "Python Backend Engineer",
                "description": "<p>100% remote in Germany. No travel. English required.</p>",
                "remote": True,
                "url": "https://www.arbeitnow.com/jobs/acme-python-1?utm_medium=feed",
                "tags": ["python", "fastapi"],
                "location": "Berlin, Germany",
                "created_at": 1734800000,
            }
        ]
    }
    greenhouse_sample = {
        "jobs": [
            {
                "id": 999,
                "title": "Python Backend Engineer",
                "absolute_url": "https://boards.greenhouse.io/acmegmbh/jobs/999",
                "location": {"name": "Berlin, Germany"},
                "content": "<p>Remote role in Berlin.</p>",
                "updated_at": "2026-12-20T10:00:00Z",
            }
        ]
    }
    jobs_a = parse_arbeitnow_payload(arbeitnow_sample)
    jobs_b = parse_greenhouse_payload(greenhouse_sample, board_token="Acme GmbH")
    assert len(jobs_a) == 1
    assert jobs_a[0].work_model == "remote"
    assert jobs_a[0].travel_required == 0

    with db_session(tmp_path / "dedupe.db") as conn:
        res1 = upsert_jobs(conn, 1, jobs_a)
        res2 = upsert_jobs(conn, 1, jobs_b)
        assert res1 == {"inserted": 1, "updated": 0, "duplicates": 0}
        assert res2 == {"inserted": 1, "updated": 0, "duplicates": 1}

        visible = search_jobs(conn)
        all_rows = search_jobs(conn, include_duplicates=True)
        assert len(visible) == 1
        assert len(all_rows) == 2


def test_search_jobs_matches_requirements_json_skill(tmp_path: Path) -> None:
    from yascareer.adapters import NormalizedJob

    with db_session(tmp_path / "req_search.db") as conn:
        upsert_jobs(
            conn,
            1,
            [
                NormalizedJob(
                    external_id="req-1",
                    canonical_url="https://example.invalid/jobs/req-1",
                    dedupe_key="example|req-1|remote",
                    title="Backend Engineer",
                    company="Example GmbH",
                    location="Berlin, Germany",
                    country="DE",
                    work_model="remote",
                    travel_required=0,
                    languages=["en"],
                    seniority="senior",
                    salary_min=None,
                    salary_max=None,
                    salary_currency=None,
                    description="General backend services role.",
                    requirements=["terraform", "python"],
                    posted_at="2026-12-21",
                )
            ],
        )
        assert len(search_jobs(conn, query="terraform")) == 1
        assert search_jobs(conn, query="kubernetes") == []


def test_api_routes_and_cv_import(tmp_path: Path) -> None:
    app = create_app(tmp_path / "api.db")
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        r_stats = client.get("/api/stats")
        assert r_stats.status_code == 200
        assert r_stats.json()["active_jobs"] == 0

        r_cv = client.post(
            "/api/profile/import-cv",
            data={"text": "Platform Engineer with Python, Linux, and Docker. German and English."},
        )
        assert r_cv.status_code == 200
        prof = r_cv.json()["profile"]
        assert "python" in prof["skills"]
        assert "docker" in prof["skills"]
        assert "de" in prof["languages"]
