"""Offline tests for Germany/Switzerland sources, opened_at, skill %, tailoring, and Auto-Apply."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from yascareer.adapters import NormalizedJob, normalize_posted_at, resolve_source_url
from yascareer.app import create_app
from yascareer.cv_parser import extract_text_from_docx
from yascareer.regional_adapters import (
    parse_himalayas_payload,
    parse_jobicy_payload,
    parse_remoteok_payload,
    parse_themuse_payload,
)
from yascareer.repository import upsert_jobs


def test_new_public_api_adapters_and_opening_timestamps() -> None:
    assert normalize_posted_at(1734800000) == "2024-12-21T16:53:20+00:00"
    assert normalize_posted_at(1734800000000) == "2024-12-21T16:53:20+00:00"
    assert normalize_posted_at("2026-12-20") == "2026-12-20"
    assert normalize_posted_at("2026-12-23T14:30:00Z") == "2026-12-23T14:30:00+00:00"

    assert "geo=switzerland" in str(resolve_source_url("jobicy", {"geo": "switzerland"}))
    assert "himalayas.app" in str(resolve_source_url("himalayas", {"country": "CH"}))
    assert "remoteok.com/api" in str(resolve_source_url("remoteok", {}))
    assert "Zurich" in str(resolve_source_url("themuse", {"location": "Zurich, Switzerland"}))

    jobicy = parse_jobicy_payload(
        {
            "jobs": [
                {
                    "id": 101,
                    "url": "https://jobicy.com/jobs/101-java-ch",
                    "jobTitle": "Senior Java Engineer",
                    "companyName": "Helvetia Cloud AG",
                    "jobGeo": "Switzerland",
                    "jobDescription": "<p>Java, Spring Boot, Kafka.</p>",
                    "pubDate": "2026-12-23T08:15:00Z",
                    "annualSalaryMin": 120000,
                    "annualSalaryMax": 145000,
                    "salaryCurrency": "CHF",
                }
            ]
        },
        {"geo": "switzerland"},
    )
    assert len(jobicy) == 1
    assert jobicy[0].country == "CH"
    assert jobicy[0].posted_at == "2026-12-23T08:15:00+00:00"
    assert jobicy[0].salary_currency == "CHF"

    himalayas = parse_himalayas_payload(
        {
            "jobs": [
                {
                    "guid": "him-1",
                    "title": "Backend Python Engineer",
                    "companyName": "Alpine Systems",
                    "applicationLink": "https://himalayas.app/companies/alpine/jobs/1",
                    "locationRestrictions": ["Switzerland", "Germany"],
                    "pubDate": 1766480000,
                    "minSalary": 110000,
                    "maxSalary": 130000,
                    "currency": "CHF",
                    "description": "Python FastAPI PostgreSQL",
                }
            ]
        },
        {"country": "CH"},
    )
    assert len(himalayas) == 1
    assert himalayas[0].country == "CH"
    assert himalayas[0].posted_at.endswith("+00:00")

    remoteok = parse_remoteok_payload(
        [
            {"legal": "RemoteOK API notice"},
            {
                "id": "999",
                "position": "Staff Go Engineer",
                "company": "GlobalNet",
                "location": "Europe",
                "url": "https://remoteok.com/remote-jobs/999",
                "date": "2026-12-22T12:00:00+00:00",
                "tags": ["go", "kubernetes"],
                "salary_min": 130000,
                "salary_max": 160000,
                "description": "Go and Kubernetes platform.",
            },
        ],
        {},
    )
    assert len(remoteok) == 1
    assert remoteok[0].country == "EU"
    assert remoteok[0].posted_at == "2026-12-22T12:00:00+00:00"

    muse = parse_themuse_payload(
        {
            "results": [
                {
                    "id": 777,
                    "name": "Java Backend Developer",
                    "company": {"name": "Zürich FinTech"},
                    "locations": [{"name": "Zurich, Switzerland"}],
                    "publication_date": "2026-12-21T09:00:00Z",
                    "refs": {"landing_page": "https://www.themuse.com/jobs/zurich/777"},
                    "contents": "<p>Java, Spring Boot, PostgreSQL.</p>",
                    "categories": [{"name": "Software Engineering"}],
                }
            ]
        },
        {"location": "Zurich, Switzerland"},
    )
    assert len(muse) == 1
    assert muse[0].country == "CH"
    assert muse[0].posted_at == "2026-12-21T09:00:00+00:00"


def _seed_sample_jobs(client: TestClient) -> None:
    conn = client.app.state.db
    upsert_jobs(
        conn,
        1,
        [
            NormalizedJob(
                external_id="java-ch-1",
                canonical_url="https://swissdevjobs.ch/jobs/helvetia-java-1",
                dedupe_key="helvetia|java|zurich",
                title="Senior Java Spring Boot Engineer",
                company="Helvetia Cloud AG",
                location="Zurich, Switzerland",
                country="CH",
                work_model="remote",
                travel_required=0,
                languages=["en", "de"],
                seniority="senior",
                salary_min=125000,
                salary_max=145000,
                salary_currency="CHF",
                description="Build Java, Spring Boot, PostgreSQL, and Docker microservices.",
                requirements=["java", "spring boot", "postgresql", "docker"],
                posted_at="2026-12-23T10:30:00Z",
            ),
            NormalizedJob(
                external_id="rust-onsite-2",
                canonical_url="https://germantechjobs.de/jobs/low-match-2",
                dedupe_key="lowco|rust|munich",
                title="Embedded Rust Engineer",
                company="Hardware GmbH",
                location="Munich, Germany",
                country="DE",
                work_model="onsite",
                travel_required=1,
                languages=["de"],
                seniority="senior",
                salary_min=65000,
                salary_max=75000,
                salary_currency="EUR",
                description="On-site Rust, C++, and embedded firmware with travel required.",
                requirements=["rust", "c++"],
                posted_at="2026-12-24T06:00:00Z",
            ),
        ],
    )
    client.post("/api/jobs/score")


def test_exact_skill_match_opened_at_prepare_pack_and_auto_apply(tmp_path: Path) -> None:
    app = create_app(tmp_path / "auto_apply.db")
    with TestClient(app) as client:
        # Import a factual Java CV
        cv_text = (
            "Lukas Example\n"
            "Senior Java Developer\n"
            "lukas@example.invalid | Zurich\n"
            "Summary\n"
            "Backend engineer building Java and Spring Boot APIs.\n"
            "Skills\n"
            "Java, Spring Boot, PostgreSQL, Docker, Kafka\n"
            "Experience\n"
            "- Built Java and Spring Boot microservices on PostgreSQL serving 1M req/day.\n"
            "- Maintained internal build scripts.\n"
            "Education\n"
            "- M.Sc. Computer Science\n"
            "Languages: en, de\n"
        )
        assert client.post("/api/profile/import-cv", data={"text": cv_text}).status_code == 200
        client.put(
            "/api/profile",
            json={"display_name": "Lukas Example", "country": "CH", "remote_rule": "remote_only"},
        )
        _seed_sample_jobs(client)

        # Sort by opened_at puts the 2026-12-24 job first
        by_opened = client.get("/api/jobs?sort=opened_at").json()
        assert by_opened[0]["external_id"] == "rust-onsite-2"
        assert by_opened[0]["opened_at"] == "2026-12-24T06:00:00+00:00"
        assert by_opened[0]["opened_at_source"] == "posted"

        # Sort by score puts the 100% skill-matched Java job first
        by_score = client.get("/api/jobs?sort=score").json()
        java_job = by_score[0]
        assert java_job["external_id"] == "java-ch-1"
        bd = java_job["score_breakdown"]
        assert bd["skill_match_percent"] == 100.0
        assert bd["matched_skills_count"] == bd["required_skills_count"]

        # Auto-Apply config + preview
        cfg_res = client.put(
            "/api/auto-apply/config",
            json={"enabled": True, "min_match_score": 70, "min_skill_match_percent": 75},
        )
        assert cfg_res.status_code == 200
        assert cfg_res.json()["require_final_confirmation"] is True

        preview = client.post("/api/auto-apply/preview", json={}).json()
        assert preview["evaluated_count"] == 2
        assert preview["eligible_count"] == 1
        assert preview["eligible"][0]["job_id"] == java_job["id"]
        assert preview["skipped_count"] == 1

        # Run Auto-Apply -> prepares tailored CV + cover letter and saves both
        run = client.post("/api/auto-apply/run", json={}).json()
        assert run["status"] == "prepared"
        assert run["prepared_count"] == 1
        assert run["confirmed_count"] == 0
        prep_item = next(i for i in run["items"] if i["status"] == "prepared")
        app_id = prep_item["application_id"]
        assert app_id is not None
        assert prep_item["cv_revision_id"] is not None

        # Verify application has job-tailored CV & cover letter and exports DOCX
        app_obj = client.get(f"/api/applications/{app_id}").json()
        assert app_obj["stage"] == "ready_for_review"
        assert "Helvetia Cloud AG" in app_obj["cover_letter_draft"]
        assert "Spring Boot" in app_obj["cv_draft"]
        assert "rust" not in app_obj["cv_draft"].lower()
        app_docx = client.get(f"/api/applications/{app_id}/export.docx")
        assert app_docx.status_code == 200
        assert "Spring Boot" in extract_text_from_docx(app_docx.content)

        # Confirmation gate enforced on Auto-Apply batch confirm
        bad_confirm = client.post(
            f"/api/auto-apply/runs/{run['id']}/confirm",
            json={"confirmed_by_user": True, "confirmation_phrase": "yes"},
        )
        assert bad_confirm.status_code == 403

        ok_confirm = client.post(
            f"/api/auto-apply/runs/{run['id']}/confirm",
            json={"confirmed_by_user": True, "confirmation_phrase": "CONFIRM SEND"},
        )
        assert ok_confirm.status_code == 200
        confirmed = ok_confirm.json()
        assert confirmed["status"] == "confirmed"
        assert confirmed["confirmed_count"] == 1
        assert len(confirmed["receipts"]) == 1
        assert confirmed["receipts"][0]["confirmation_receipt"].startswith("rcpt_")

        # Backup & restore preserves auto_apply_runs and auto_apply_items
        backup = client.get("/api/backup/json").json()
        assert len(backup["auto_apply_runs"]) == 1
        assert len(backup["auto_apply_items"]) == 2
        restored = client.post("/api/restore/json", json=backup)
        assert restored.status_code == 200
        assert restored.json()["auto_apply_runs"] == 1
        assert restored.json()["auto_apply_items"] == 2
