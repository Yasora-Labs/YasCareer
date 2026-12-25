"""M4 comprehensive tests: security redaction, expiry, weights, migration idempotency, demo."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from yascareer.adapters import BlockedSourceError, canonicalize_url
from yascareer.app import create_app
from yascareer.db import connect, redact_sensitive, run_migrations
from yascareer.demo import load_synthetic_demo
from yascareer.demo import main as demo_main
from yascareer.scoring import score_job


def test_secret_and_pii_redaction() -> None:
    raw = "Failed auth for user@example.com with Bearer abc.def.ghi and api_key=sk-123456"
    redacted = redact_sensitive(raw)
    assert "user@example.com" not in redacted
    assert "abc.def.ghi" not in redacted
    assert "sk-123456" not in redacted
    assert "[REDACTED_EMAIL]" in redacted
    assert "[REDACTED]" in redacted


def test_all_blocked_domains_rejected() -> None:
    for url in (
        "https://www.linkedin.com/jobs/view/1",
        "https://de.indeed.com/viewjob?jk=abc",
        "https://www.glassdoor.com/job-listing/123",
    ):
        try:
            canonicalize_url(url)
            assert False, f"Expected BlockedSourceError for {url}"
        except BlockedSourceError:
            pass


def test_db_migration_idempotency(tmp_path: Path) -> None:
    db_file = tmp_path / "idem.db"
    conn = connect(db_file)
    try:
        first = run_migrations(conn)
        second = run_migrations(conn)
        assert len(first) >= 1
        assert second == []
    finally:
        conn.close()


def test_adjustable_weights_scoring() -> None:
    profile = {
        "skills": ["python"],
        "target_roles": ["backend engineer"],
        "remote_rule": "remote_only",
        "max_travel_percent": 0,
        "languages": ["en"],
        "country": "DE",
        "salary_min": None,
    }
    job = {
        "title": "Frontend Developer",
        "description": "TypeScript and React role. Remote.",
        "requirements": ["typescript"],
        "work_model": "remote",
        "travel_required": 0,
        "languages": ["en"],
        "country": "DE",
        "salary_min": None,
        "salary_max": None,
    }
    skill_heavy = score_job(job, profile, weights={"skills": 0.9, "work_model": 0.1})
    work_heavy = score_job(job, profile, weights={"skills": 0.05, "work_model": 0.95})
    assert work_heavy["score"] > skill_heavy["score"]


def test_demo_cli_help_does_not_touch_db(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom() -> dict[str, int]:
        raise AssertionError("load_synthetic_demo should not run for --help")

    monkeypatch.setattr("yascareer.demo.load_synthetic_demo", _boom)
    with pytest.raises(SystemExit) as exc:
        demo_main(["--help"])
    assert exc.value.code == 0


def test_synthetic_demo_filtering_and_expiry(tmp_path: Path) -> None:
    db_file = tmp_path / "demo.db"
    res = load_synthetic_demo(db_file)
    assert res["inserted"] == 2
    assert res["scored"] == 2

    app = create_app(db_file)
    with TestClient(app) as client:
        # Filter by country DE
        de_jobs = client.get("/api/jobs?country=DE").json()
        assert len(de_jobs) == 1
        # Mark that job expired and verify active search excludes it
        first_id = de_jobs[0]["id"]
        with app.state.db:
            app.state.db.execute(
                "UPDATE jobs SET posting_status = 'expired' WHERE id = ?", (first_id,)
            )
        active_after = client.get("/api/jobs").json()
        assert len(active_after) == 1
        assert all(j["id"] != first_id for j in active_after)
