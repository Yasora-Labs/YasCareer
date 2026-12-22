"""End-to-end user journey over the HTTP API on a fresh DB (synthetic data only)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from yascareer.app import create_app

CV = "Alex Demo\nSkills: Python, FastAPI, SQLite, Docker\nLanguages: English, German"


def test_full_journey_and_restore(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "j.db")) as c:
        # first run: empty state
        assert c.get("/api/stats").json()["active_jobs"] == 0
        # profile: CV import then edit
        r = c.post("/api/profile/import-cv", data={"text": CV})
        assert r.status_code == 200, r.text
        prof = c.get("/api/profile").json()
        assert "python" in [s.lower() for s in prof["skills"]]
        assert "kubernetes" not in [s.lower() for s in prof["skills"]]
        assert c.put("/api/profile", json={"min_salary": 60000}).status_code == 200
        # jobs, search/filter, scoring explainability
        assert c.post("/api/demo/load").status_code == 200
        jobs = c.get("/api/jobs").json()
        jobs = jobs if isinstance(jobs, list) else jobs["jobs"]
        assert jobs
        remote = c.get("/api/jobs", params={"work_model": "onsite"}).json()
        remote = remote if isinstance(remote, list) else remote["jobs"]
        assert all(j["work_model"] == "onsite" for j in remote)
        jid = jobs[0]["id"]
        assert c.post(f"/api/jobs/{jid}/shortlist").status_code == 200
        # application pipeline, drafts, no send without confirmation
        app_id = c.post("/api/applications", json={"job_id": jid}).json()["id"]
        a = c.get(f"/api/applications/{app_id}").json()
        assert a["cv_draft"] and a["cover_letter_draft"]
        assert (
            c.post(
                f"/api/applications/{app_id}/submit", json={"confirmed_by_user": False}
            ).status_code
            == 403
        )
        # interview + rejection tracking
        iv = c.post(
            "/api/interviews",
            json={"application_id": app_id, "scheduled_for": "2027-01-10T10:00:00Z"},
        ).json()
        assert (
            c.patch(f"/api/interviews/{iv['id']}", json={"status": "completed"}).status_code == 200
        )
        c.post(
            "/api/emails/import",
            json={
                "application_id": app_id,
                "subject": "Update",
                "body": "We regret to inform you we decided not to proceed.",
            },
        )
        assert c.get(f"/api/applications/{app_id}").json()["stage"] == "rejected"
        # backup -> wipe-ish restore
        backup = c.get("/api/backup/json")
        assert backup.status_code == 200
        before = len(c.get("/api/applications").json())
    with TestClient(create_app(tmp_path / "fresh.db")) as c2:
        assert len(c2.get("/api/applications").json()) == 0
        res = c2.post("/api/restore/json", json=backup.json())
        assert res.status_code == 200, res.text
        assert len(c2.get("/api/applications").json()) == before
