"""M3 tests: application drafts, factual truthfulness, export, interviews, and confirmation gate."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from yascareer.adapters import NormalizedJob
from yascareer.app import create_app
from yascareer.repository import upsert_jobs


def test_no_submit_without_explicit_confirmation(tmp_path: Path) -> None:
    app = create_app(tmp_path / "m3.db")
    with TestClient(app) as client:
        # Import factual CV
        client.post(
            "/api/profile/import-cv",
            data={"text": "Backend Engineer with Python, SQLite, FastAPI. English."},
        )
        # Seed a job directly
        upsert_jobs(
            app.state.db,
            1,
            [
                NormalizedJob(
                    external_id="j1",
                    canonical_url="https://boards.greenhouse.io/demo/jobs/1",
                    dedupe_key="demo|backend|remote",
                    title="Backend Engineer",
                    company="Demo GmbH",
                    location="Remote, Germany",
                    country="DE",
                    work_model="remote",
                    travel_required=0,
                    languages=["en"],
                    seniority="mid",
                    salary_min=None,
                    salary_max=None,
                    salary_currency=None,
                    description="Python and FastAPI role.",
                    requirements=["python", "fastapi"],
                    posted_at="2026-12-20",
                )
            ],
        )
        jobs = client.get("/api/jobs").json()
        job_id = jobs[0]["id"]

        # Create draft application
        app_resp = client.post("/api/applications", json={"job_id": job_id, "notes": "Check fit"})
        assert app_resp.status_code == 200
        app_data = app_resp.json()
        app_id = app_data["id"]
        assert app_data["stage"] == "draft"
        assert "python" in app_data["cv_draft"].lower()
        assert "kubernetes" not in app_data["cv_draft"].lower()

        # Attempt to bypass confirmation via PUT stage='confirmed_sent' -> 403
        bypass = client.put(f"/api/applications/{app_id}", json={"stage": "confirmed_sent"})
        assert bypass.status_code == 403

        # Attempt submit without confirmation -> 403
        no_confirm = client.post(
            f"/api/applications/{app_id}/submit",
            json={"confirmed_by_user": False, "confirmation_phrase": ""},
        )
        assert no_confirm.status_code == 403

        # Attempt submit with wrong phrase -> 403
        bad_phrase = client.post(
            f"/api/applications/{app_id}/submit",
            json={"confirmed_by_user": True, "confirmation_phrase": "yes"},
        )
        assert bad_phrase.status_code == 403

        # Valid explicit confirmation -> 200 with receipt
        ok_submit = client.post(
            f"/api/applications/{app_id}/submit",
            json={"confirmed_by_user": True, "confirmation_phrase": "CONFIRM SEND"},
        )
        assert ok_submit.status_code == 200
        submitted = ok_submit.json()
        assert submitted["stage"] == "confirmed_sent"
        assert submitted["confirmed_by_user"] is True
        assert submitted["confirmation_receipt"].startswith("rcpt_")

        # Export markdown
        exp = client.get(f"/api/applications/{app_id}/export")
        assert exp.status_code == 200
        assert "Demo GmbH" in exp.text
        assert submitted["confirmation_receipt"] in exp.text

        # Manual email import + interview schedule
        email_resp = client.post(
            "/api/emails/import",
            json={
                "application_id": app_id,
                "subject": "Invitation to technical interview",
                "sender": "recruiter@demo.example",
                "body": "Let us schedule a call next week.",
            },
        )
        assert email_resp.status_code == 200
        assert email_resp.json()["classification"] == "interview_invite"

        iv = client.post(
            "/api/interviews",
            json={
                "application_id": app_id,
                "scheduled_for": "2026-12-28T10:00:00Z",
                "interview_type": "technical",
                "location_or_link": "https://meet.example/room",
            },
        )
        assert iv.status_code == 200
        assert len(client.get("/api/interviews").json()) == 1
