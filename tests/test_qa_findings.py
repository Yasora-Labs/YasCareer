"""Regression tests for independent QA findings D1-D12 and previously untested flows."""

from __future__ import annotations

import io
import os
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from yascareer.adapters import (
    NormalizedJob,
    compute_dedupe_key,
    fetch_source_jobs,
    parse_greenhouse_payload,
    parse_remotive_payload,
)
from yascareer.app import create_app
from yascareer.cv_parser import parse_cv_text
from yascareer.repository import upsert_jobs


@pytest.fixture
def client(tmp_path: Path):
    with TestClient(create_app(tmp_path / "q.db")) as c:
        yield c


def _app_with_job(c: TestClient) -> int:
    c.post("/api/demo/load")
    jid = c.get("/api/jobs").json()[0]["id"]
    return c.post("/api/applications", json={"job_id": jid}).json()["id"]


def test_d1_date_validation(client: TestClient) -> None:
    app_id = _app_with_job(client)
    bad = client.post("/api/interviews", json={"application_id": app_id, "scheduled_for": "nope"})
    assert bad.status_code == 422
    ok = client.post(
        "/api/interviews", json={"application_id": app_id, "scheduled_for": "2027-02-01T09:30"}
    )
    assert ok.status_code == 200
    assert (
        client.put(f"/api/applications/{app_id}", json={"follow_up_date": "garbage"}).status_code
        == 422
    )
    assert (
        client.put(f"/api/applications/{app_id}", json={"follow_up_date": "2027-02-03"}).status_code
        == 200
    )
    assert (
        client.patch(f"/api/interviews/{ok.json()['id']}", json={"scheduled_for": "x"}).status_code
        == 422
    )


def test_history_and_reminders(client: TestClient) -> None:
    app_id = _app_with_job(client)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    soon = (date.today() + timedelta(days=3)).isoformat() + "T10:00:00"
    client.put(
        f"/api/applications/{app_id}",
        json={"follow_up_date": yesterday, "stage": "ready_for_review"},
    )
    client.post("/api/interviews", json={"application_id": app_id, "scheduled_for": soon})
    history = client.get("/api/history", params={"application_id": app_id}).json()
    kinds = {e["event_type"] for e in history}
    assert "interview_scheduled" in kinds and len(history) >= 2
    rem = client.get("/api/reminders").json()
    by_kind = {r["kind"]: r for r in rem}
    assert by_kind["follow_up"]["status"] == "overdue"
    assert by_kind["interview"]["status"] == "upcoming"
    assert rem[0]["status"] == "overdue"  # overdue sorts first


def test_d7_restore_preview_and_safety_copy(client: TestClient, tmp_path: Path) -> None:
    client.post("/api/demo/load")
    backup = client.get("/api/backup/json").json()
    prev = client.post("/api/restore/json", params={"dry_run": "true"}, json=backup).json()
    assert prev["dry_run"] and prev["backup"]["jobs"] == prev["current"]["jobs"] == 2
    res = client.post("/api/restore/json", json=backup).json()
    safety = Path(res["pre_restore_backup"])
    assert safety.exists()
    if os.name == "posix":
        assert (safety.stat().st_mode & 0o777) == 0o600


def test_d11_demo_does_not_overwrite_profile(client: TestClient) -> None:
    fresh = client.post("/api/demo/load").json()
    assert fresh["profile_kept"] == 0  # fresh install: demo profile is loaded
    client.put("/api/profile", json={"display_name": "Real Name", "skills": ["rust"]})
    out = client.post("/api/demo/load").json()
    assert out["profile_kept"] == 1
    assert client.get("/api/profile").json()["display_name"] == "Real Name"
    client.post("/api/demo/load", params={"overwrite_profile": "true"})
    assert client.get("/api/profile").json()["display_name"] == "Alex Demo"
    sources = {j["source_name"] for j in client.get("/api/jobs").json()}
    assert sources == {"Synthetic demo"}


def test_d8_cv_headline_and_language_codes() -> None:
    parsed = parse_cv_text("Jane Synthetic\nBackend Engineer\nLanguages: en, de\nSkills: Python")
    assert parsed.headline == "Backend Engineer"
    assert parsed.headline != "Jane Synthetic"
    assert set(parsed.languages) >= {"en", "de"}
    assert parse_cv_text("Jane Synthetic\nSkills: Python").headline == ""


def test_pdf_cv_import(client: TestClient) -> None:
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(200, 200)
    buf = io.BytesIO()
    w.write(buf)
    r = client.post("/api/profile/import-cv", files={"file": ("cv.pdf", buf.getvalue())})
    # A blank synthetic PDF has no text: must be refused, not fabricated.
    assert r.status_code == 400


def _job(url: str, company: str = "Acme", title: str = "Backend Engineer") -> NormalizedJob:
    return NormalizedJob(
        external_id=url,
        canonical_url=url,
        dedupe_key=compute_dedupe_key(company, title, "Berlin"),
        title=title,
        company=company,
        location="Berlin",
        country="DE",
        work_model="remote",
        travel_required=0,
        languages=["en"],
        seniority="mid",
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        description="python",
        requirements=["python"],
        posted_at=None,
    )


def test_real_duplicates_and_show_duplicates_filter(client: TestClient) -> None:
    conn = client.app.state.db
    client.post("/api/demo/load")
    res = upsert_jobs(conn, 1, [_job("https://a.example.com/1")])
    res2 = upsert_jobs(conn, 1, [_job("https://b.example.org/other")])
    assert res["inserted"] == 1 and res2["duplicates"] == 1
    visible = client.get("/api/jobs").json()
    with_dups = client.get("/api/jobs", params={"include_duplicates": "true"}).json()
    assert len(with_dups) == len(visible) + 1
    assert client.get("/api/stats").json()["duplicate_jobs"] == 1


def test_application_markdown_export_and_queue_controls(client: TestClient) -> None:
    app_id = _app_with_job(client)
    md = client.get(f"/api/applications/{app_id}/export")
    assert md.status_code == 200 and md.text.lstrip().startswith("#")
    qid = client.post("/api/queue/enqueue", params={"job_type": "score_jobs"}).json()["queue_id"]
    assert client.post(f"/api/queue/{qid}/pause").status_code == 200
    assert client.post(f"/api/queue/{qid}/resume").status_code == 200
    assert client.post(f"/api/queue/{qid}/cancel").status_code == 200
    status = {q["id"]: q["status"] for q in client.get("/api/queue").json()}[qid]
    assert status == "cancelled"


@pytest.mark.asyncio
async def test_remotive_and_greenhouse_via_guarded_client() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "remotive.com":
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "url": "https://remotive.com/j/1",
                            "title": "Dev",
                            "company_name": "R",
                            "candidate_required_location": "Worldwide",
                            "description": "<p>python</p>",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                        "title": "Eng",
                        "location": {"name": "Berlin"},
                        "content": "go",
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        rem = await fetch_source_jobs("remotive", {}, client=c)
        gh = await fetch_source_jobs("greenhouse", {"board_token": "acme"}, client=c)
    assert rem[0].company == "R" and gh[0].title == "Eng"
    assert (
        parse_remotive_payload({"jobs": []}) == []
        and parse_greenhouse_payload({"jobs": []}, board_token="x") == []
    )
