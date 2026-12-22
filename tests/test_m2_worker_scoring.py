"""M2 tests: queue worker pause/resume/cancel/crash-recovery, explainable scoring, Ollama opt-in."""

from __future__ import annotations

from pathlib import Path

import pytest

from yascareer.db import db_session, utc_now
from yascareer.ollama_adapter import generate_factual_draft_with_ollama, is_ollama_enabled
from yascareer.scoring import score_job
from yascareer.worker import QueueWorker


def test_scoring_distinguishes_missing_salary_from_rejection() -> None:
    profile = {
        "skills": ["python", "fastapi", "sqlite"],
        "target_roles": ["backend engineer"],
        "remote_rule": "remote_only",
        "max_travel_percent": 0,
        "languages": ["en", "de"],
        "country": "DE",
        "salary_min": 80000,
        "exclusions": ["crypto"],
    }
    job_missing_salary = {
        "title": "Senior Backend Engineer",
        "description": "Python, FastAPI, SQLite. 100% remote in Germany. No travel.",
        "requirements": ["python", "fastapi"],
        "work_model": "remote",
        "travel_required": 0,
        "languages": ["en"],
        "country": "DE",
        "salary_min": None,
        "salary_max": None,
    }
    res_missing = score_job(job_missing_salary, profile)
    assert res_missing["salary_status"] == "unknown"
    assert "job_salary" in res_missing["missing_data"]
    assert res_missing["verdict"] == "strong_match"
    assert res_missing["score"] >= 85.0

    job_low_salary = {**job_missing_salary, "salary_min": 50000, "salary_max": 55000}
    res_low = score_job(job_low_salary, profile)
    assert res_low["salary_status"] == "below_minimum"
    assert res_low["score"] < res_missing["score"]

    job_hybrid = {**job_missing_salary, "work_model": "hybrid"}
    res_hybrid = score_job(job_hybrid, profile)
    assert res_hybrid["work_status"] == "rejected"
    assert res_hybrid["verdict"] == "mismatch"


@pytest.mark.asyncio
async def test_queue_pause_resume_cancel_and_crash_recovery(tmp_path: Path) -> None:
    with db_session(tmp_path / "queue.db") as conn:
        worker = QueueWorker(conn)
        qid = worker.enqueue("score_jobs")
        assert worker.pause(qid) is True
        row = conn.execute("SELECT status FROM queue_jobs WHERE id = ?", (qid,)).fetchone()
        assert row["status"] == "paused"

        assert worker.resume(qid) is True
        row = conn.execute("SELECT status FROM queue_jobs WHERE id = ?", (qid,)).fetchone()
        assert row["status"] == "pending"

        assert worker.cancel(qid) is True
        row = conn.execute("SELECT status FROM queue_jobs WHERE id = ?", (qid,)).fetchone()
        assert row["status"] == "cancelled"

        # Simulate crashed job stuck in 'running'
        now = utc_now()
        conn.execute(
            """
            INSERT INTO queue_jobs (
                job_type, status, attempts, max_attempts, scheduled_at, created_at, updated_at
            ) VALUES ('score_jobs', 'running', 1, 3, ?, ?, ?)
            """,
            (now, now, now),
        )
        conn.commit()
        recovered = worker.recover_crashed_jobs()
        assert recovered == 1

        processed = await worker.run_pending_once()
        assert processed == 1


@pytest.mark.asyncio
async def test_ollama_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("YASCAREER_OLLAMA_ENABLED", raising=False)
    assert is_ollama_enabled() is False
    out = await generate_factual_draft_with_ollama(
        profile={"display_name": "Test", "skills": ["python"]},
        job={"title": "Backend Engineer", "company": "Acme"},
    )
    assert out is None
