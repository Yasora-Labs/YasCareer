"""Offline tests for local Analytics & Conversion Funnel dashboard."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from yascareer.adapters import NormalizedJob
from yascareer.app import create_app
from yascareer.repository import upsert_jobs


def test_analytics_empty_and_populated_funnel(tmp_path: Path) -> None:
    app = create_app(tmp_path / "analytics.db")
    with TestClient(app) as client:
        # Empty DB returns zeroed funnel without division errors
        empty = client.get("/api/analytics")
        assert empty.status_code == 200
        edata = empty.json()
        assert edata["funnel"]["discovered"] == 0
        assert edata["funnel"]["interview_rate"] == 0.0
        assert edata["by_source"] == []
        assert edata["top_missing_skills"] == []

        # UI hook present
        idx = client.get("/")
        assert idx.status_code == 200
        assert 'id="analyticsPanel"' in idx.text
        assert 'id="analyticsFunnel"' in idx.text

        # Import CV & seed jobs across DE and CH
        client.post(
            "/api/profile/import-cv",
            data={
                "text": (
                    "Alex Example\nSenior Python Engineer\n"
                    "Skills: Python, FastAPI, PostgreSQL\n"
                    "Experience\n- Built Python FastAPI services.\n"
                    "Languages: en, de\n"
                )
            },
        )
        upsert_jobs(
            client.app.state.db,
            1,
            [
                NormalizedJob(
                    external_id="a1",
                    canonical_url="https://example.org/jobs/a1",
                    dedupe_key="acme|python|de",
                    title="Senior Python Engineer",
                    company="Acme GmbH",
                    location="Berlin, Germany",
                    country="DE",
                    work_model="remote",
                    travel_required=0,
                    languages=["en"],
                    seniority="senior",
                    salary_min=80000,
                    salary_max=95000,
                    salary_currency="EUR",
                    description="Requires Python, FastAPI, Kubernetes, Terraform.",
                    requirements=["python", "fastapi", "kubernetes", "terraform"],
                    posted_at="2026-12-23T10:00:00Z",
                ),
                NormalizedJob(
                    external_id="a2",
                    canonical_url="https://example.org/jobs/a2",
                    dedupe_key="helvetia|python|ch",
                    title="Backend Python Developer",
                    company="Helvetia AG",
                    location="Zurich, Switzerland",
                    country="CH",
                    work_model="hybrid",
                    travel_required=0,
                    languages=["en", "de"],
                    seniority="senior",
                    salary_min=130000,
                    salary_max=150000,
                    salary_currency="CHF",
                    description="Requires Python, PostgreSQL, Kubernetes.",
                    requirements=["python", "postgresql", "kubernetes"],
                    posted_at="2026-12-23T11:00:00Z",
                ),
            ],
        )
        client.post("/api/jobs/score")
        jobs = client.get("/api/jobs").json()
        de_job = next(j for j in jobs if j["country"] == "DE")
        ch_job = next(j for j in jobs if j["country"] == "CH")

        # Shortlist DE job, apply to both, move CH to offer and DE to interviewing
        client.post(f"/api/jobs/{de_job['id']}/shortlist?shortlisted=true")
        app_de = client.post(f"/api/jobs/{de_job['id']}/prepare-pack", json={}).json()[
            "application"
        ]
        app_ch = client.post(f"/api/jobs/{ch_job['id']}/prepare-pack", json={}).json()[
            "application"
        ]
        # Drafts must count separately from confirmed_sent before submission
        pre_f = client.get("/api/analytics").json()["funnel"]
        assert pre_f["drafts"] == 2
        assert pre_f["draft_rate"] == 100.0
        assert pre_f["confirmed_sent"] == 0
        assert pre_f["confirmed_sent_rate"] == 0.0

        client.post(
            f"/api/applications/{app_de['id']}/submit",
            json={"confirmed_by_user": True, "confirmation_phrase": "CONFIRM SEND"},
        )
        client.put(f"/api/applications/{app_de['id']}", json={"stage": "interviewing"})
        client.put(f"/api/applications/{app_ch['id']}", json={"stage": "offer"})

        res = client.get("/api/analytics")
        assert res.status_code == 200
        data = res.json()

        f = data["funnel"]
        assert f["discovered"] == 2
        assert f["active"] == 2
        assert f["shortlisted"] == 1
        assert f["drafts"] == 0
        assert f["applied"] == 2
        assert f["confirmed_sent"] == 2
        assert f["confirmed_sent_rate"] == 100.0
        assert f["interviewing"] == 2
        assert f["offers"] == 1
        assert f["interview_rate"] == 100.0
        assert f["offer_rate"] == 50.0

        countries = {c["country"]: c for c in data["by_country"]}
        assert countries["DE"]["applications"] == 1
        assert countries["CH"]["offers"] == 1

        assert len(data["by_source"]) == 1
        assert data["by_source"][0]["response_rate"] == 100.0

        # Kubernetes is missing across both jobs
        gaps = {g["skill"]: g for g in data["top_missing_skills"]}
        assert "kubernetes" in gaps
        assert gaps["kubernetes"]["count"] == 2
        assert gaps["kubernetes"]["shortlisted_count"] == 1
