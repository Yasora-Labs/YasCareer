"""Offline tests for precision, Autopilot + .eml, notifications, bilingual PDF, and prep."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from yascareer.adapters import NormalizedJob
from yascareer.app import create_app
from yascareer.autopilot import (
    build_daily_digest,
    get_autopilot_config,
    ingest_eml_directory,
    is_autopilot_due,
    update_autopilot_config,
)
from yascareer.cv_export import build_tailored_application_pack, render_ats_pdf
from yascareer.feedback import (
    dismiss_job,
    is_company_blocked,
    list_blocked_companies,
    unblock_company,
)
from yascareer.interview_prep import (
    build_bilingual_cover_letter,
    build_interview_prep_brief,
    prepare_and_save_interview_prep,
    verify_grounding_diff,
)
from yascareer.precision import (
    convert_salary,
    detect_job_language,
    extract_language_requirements,
    extract_salary_from_text,
    extract_years_experience,
)
from yascareer.repository import upsert_jobs


def test_precision_parsers_fx_and_bilingual_pdf() -> None:
    langs = extract_language_requirements("Required: C1 German and B2 English.")
    assert langs["de"] == "C1"
    assert langs["en"] == "B2"

    assert extract_years_experience("Looking for 5+ years of experience with Java.") == 5
    assert extract_years_experience("Mindestens 3 Jahre Berufserfahrung.") == 3

    low, high, cur = extract_salary_from_text("Compensation: CHF 120k - CHF 145k remote.")
    assert (low, high, cur) == (120000, 145000, "CHF")

    eur = convert_salary(120000, "CHF", "EUR")
    assert eur is not None and 120000 < eur < 140000

    de_job = {
        "title": "Java Entwickler",
        "company": "AlpenBank AG",
        "description": "Wir suchen Java und Spring Boot Erfahrung mit Homeoffice.",
        "languages": ["de"],
        "requirements": ["java", "spring boot"],
    }
    en_job = {
        "title": "Backend Engineer",
        "company": "CloudCo",
        "description": "Remote microservices.",
        "languages": ["en"],
        "requirements": ["python"],
    }
    assert detect_job_language(de_job) == "de"
    assert detect_job_language(en_job) == "en"

    profile = {
        "display_name": "Max Mustermann",
        "skills": ["java", "spring boot", "postgresql"],
        "languages": ["en", "de"],
        "raw_cv_text": "Java Spring Boot PostgreSQL engineer.",
    }
    pack_de = build_tailored_application_pack(profile, de_job)
    assert pack_de["language"] == "de"
    assert "Sehr geehrtes Recruiting-Team" in pack_de["cover_letter"]
    assert "KENNTNISSE" in pack_de["tailored_cv"]["tailored_text"]

    pdf_bytes = render_ats_pdf(pack_de["tailored_cv"]["sections"])
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert b"Max Mustermann" in pdf_bytes

    letter_de = build_bilingual_cover_letter(profile, de_job, language="de")
    assert "AlpenBank AG" in letter_de

    diff = verify_grounding_diff(profile, "Experienced in Java and Kubernetes.")
    assert diff["grounded"] is False
    assert "kubernetes" in diff["ungrounded_keywords"]

    brief = build_interview_prep_brief(profile, de_job)
    assert brief["brief"]["company"] == "AlpenBank AG"


def test_api_autopilot_notifications_dismiss_pdf_and_interview_prep(tmp_path: Path) -> None:
    app = create_app(tmp_path / "full_p6.db")
    with TestClient(app) as client:
        client.post(
            "/api/profile/import-cv",
            data={
                "text": (
                    "Max Mustermann\nSenior Java Engineer\n"
                    "Skills: Java, Spring Boot, PostgreSQL, Docker\n"
                    "Experience\n- Built Java and Spring Boot APIs on PostgreSQL.\n"
                    "Languages: en, de\n"
                )
            },
        )
        client.put(
            "/api/profile",
            json={
                "display_name": "Max Mustermann",
                "country": "CH",
                "remote_rule": "remote_only",
            },
        )

        # Seed two jobs
        upsert_jobs(
            client.app.state.db,
            1,
            [
                NormalizedJob(
                    external_id="ch-1",
                    canonical_url="https://swissdevjobs.ch/jobs/alpen-1",
                    dedupe_key="alpen|java|zurich",
                    title="Senior Java Entwickler",
                    company="AlpenBank AG",
                    location="Zurich, Switzerland",
                    country="CH",
                    work_model="remote",
                    travel_required=0,
                    languages=["de", "en"],
                    seniority="senior",
                    salary_min=None,
                    salary_max=None,
                    salary_currency=None,
                    description=(
                        "Wir suchen 5+ Jahre Erfahrung in Java, Spring Boot und Docker. "
                        "Deutsch C1 erforderlich. CHF 130k - CHF 150k."
                    ),
                    requirements=["java", "spring boot", "docker"],
                    posted_at="2026-12-24T08:00:00Z",
                ),
                NormalizedJob(
                    external_id="spam-2",
                    canonical_url="https://example.org/jobs/spam-2",
                    dedupe_key="spam|sales|berlin",
                    title="Cold Calling Sales",
                    company="SpamCorp GmbH",
                    location="Berlin, Germany",
                    country="DE",
                    work_model="onsite",
                    travel_required=1,
                    languages=["de"],
                    seniority="mid",
                    salary_min=None,
                    salary_max=None,
                    salary_currency=None,
                    description="Onsite sales role.",
                    requirements=[],
                    posted_at="2026-12-23T08:00:00Z",
                ),
            ],
        )
        client.post("/api/jobs/score")
        jobs = client.get("/api/jobs").json()
        alpen_job = next(j for j in jobs if j["company"] == "AlpenBank AG")
        spam_job = next(j for j in jobs if j["company"] == "SpamCorp GmbH")

        # Precision fields present in score breakdown
        bd = alpen_job["score_breakdown"]
        assert bd["cefr_requirements"].get("de") == "C1"
        assert bd["years_experience"] == 5
        assert bd["normalized_salary"] is not None

        # Dismiss & block company (must match normalized company name, not substring)
        upsert_jobs(
            client.app.state.db,
            1,
            [
                NormalizedJob(
                    external_id="ai-labs",
                    canonical_url="https://example.org/jobs/ai-labs",
                    dedupe_key="ailabs|eng|remote",
                    title="Junior Eng",
                    company="AI Labs GmbH",
                    location="Berlin, Germany",
                    country="DE",
                    work_model="remote",
                    travel_required=0,
                    languages=["en"],
                    seniority="junior",
                    salary_min=None,
                    salary_max=None,
                    salary_currency=None,
                    description="Role at AI Labs.",
                    requirements=[],
                    posted_at="2026-12-22T08:00:00Z",
                ),
                NormalizedJob(
                    external_id="mail-1",
                    canonical_url="https://example.org/jobs/mail-1",
                    dedupe_key="mailchimp|eng|remote",
                    title="Senior Backend Engineer",
                    company="MailCorp AG",
                    location="Zurich, Switzerland",
                    country="CH",
                    work_model="remote",
                    travel_required=0,
                    languages=["en"],
                    seniority="senior",
                    salary_min=None,
                    salary_max=None,
                    salary_currency=None,
                    description="Contains 'ai' substring but is a different company.",
                    requirements=[],
                    posted_at="2026-12-22T09:00:00Z",
                ),
            ],
        )
        jobs_after = client.get("/api/jobs").json()
        ai_labs_job = next(j for j in jobs_after if j["company"] == "AI Labs GmbH")
        assert any(j["company"] == "MailCorp AG" for j in jobs_after)
        assert (
            client.post(
                f"/api/jobs/{ai_labs_job['id']}/dismiss",
                json={"reason": "wrong_role", "block_company": True},
            ).status_code
            == 200
        )
        assert is_company_blocked(client.app.state.db, "AI Labs GmbH") is True
        assert is_company_blocked(client.app.state.db, "MailCorp AG") is False
        active_companies = {
            j["company"] for j in client.get("/api/jobs?status=active").json()
        }
        assert "MailCorp AG" in active_companies
        assert "AI Labs GmbH" not in active_companies
        assert client.delete("/api/blocked-companies/ai%20labs").status_code == 200

        dis = client.post(
            f"/api/jobs/{spam_job['id']}/dismiss",
            json={"reason": "wrong_role", "block_company": True},
        )
        assert dis.status_code == 200
        assert is_company_blocked(client.app.state.db, "SpamCorp GmbH") is True
        assert len(client.get("/api/blocked-companies").json()) == 1
        assert client.delete("/api/blocked-companies/spamcorp").status_code == 200
        assert is_company_blocked(client.app.state.db, "SpamCorp GmbH") is False

        # Interview prep endpoint + saved notification
        prep = client.post(f"/api/jobs/{alpen_job['id']}/interview-prep", json={})
        assert prep.status_code == 200
        prep_data = prep.json()
        assert prep_data["company"] == "AlpenBank AG"
        assert "Interview Prep" in prep_data["brief_markdown"]
        assert len(client.get("/api/interview-preps").json()) == 1

        # Prepare bilingual pack + PDF export
        pack = client.post(f"/api/jobs/{alpen_job['id']}/prepare-pack", json={}).json()
        app_id = pack["application"]["id"]
        rev_id = pack["cv_revision"]["id"]
        assert client.get("/api/profile/export.pdf").content.startswith(b"%PDF-1.4")
        assert client.get(f"/api/cv/revisions/{rev_id}/export.pdf").content.startswith(b"%PDF-1.4")
        assert client.get(f"/api/applications/{app_id}/export.pdf").content.startswith(b"%PDF-1.4")

        # Autopilot config + .eml directory watcher + manual cycle + Daily Digest
        eml_dir = tmp_path / "eml"
        eml_dir.mkdir()
        (eml_dir / "alert.eml").write_text(
            "From: jobalerts-noreply@linkedin.com\n"
            "Subject: Java jobs\n\n"
            "Java Engineer - Helvetia Labs - Zurich\n"
            "https://www.linkedin.com/jobs/view/99999\n",
            encoding="utf-8",
        )
        ap_cfg = client.put(
            "/api/autopilot/config",
            json={
                "enabled": True,
                "interval_hours": 4,
                "run_auto_apply": True,
                "eml_watch_dir": str(eml_dir),
            },
        )
        assert ap_cfg.status_code == 200
        assert is_autopilot_due(client.app.state.db) is True
        assert get_autopilot_config(client.app.state.db)["interval_hours"] == 4

        # Disable external sources so Autopilot runs cleanly offline with .eml watcher
        for src in client.get("/api/sources").json():
            client.patch(f"/api/sources/{src['id']}", json={"enabled": False})

        ap_run = client.post("/api/autopilot/run")
        assert ap_run.status_code == 200
        assert ap_run.json()["eml_imported"] == 1
        assert len(client.get("/api/autopilot/runs").json()) == 1

        digest = client.get("/api/digest?hours=48").json()
        assert digest["new_jobs_count"] >= 2

        # Notifications center: unread items created and can be marked read
        notifs = client.get("/api/notifications").json()
        assert notifs["unread_count"] >= 2
        first_id = notifs["items"][0]["id"]
        assert client.post(f"/api/notifications/{first_id}/read").json()["read"] is True
        assert client.post("/api/notifications/read-all").status_code == 200
        assert client.get("/api/notifications").json()["unread_count"] == 0

        # Backup & restore preserves new tables
        backup = client.get("/api/backup/json").json()
        assert len(backup["interview_preps"]) == 1
        assert len(backup["autopilot_runs"]) == 1
        assert len(backup["notifications"]) >= 2
        assert client.post("/api/restore/json", json=backup).status_code == 200

        # Verify unit helpers directly too
        assert list_blocked_companies(client.app.state.db) == []
        assert build_daily_digest(client.app.state.db)["new_jobs_count"] >= 1
        assert ingest_eml_directory(client.app.state.db, str(eml_dir))["files_seen"] == 0
        upd_ap = update_autopilot_config(client.app.state.db, {"interval_hours": 8})
        assert upd_ap["interval_hours"] == 8
        assert dismiss_job(client.app.state.db, alpen_job["id"])["status"] == "dismissed"
        assert unblock_company(client.app.state.db, "AlpenBank AG")["company_norm"] == "alpenbank"
        assert prepare_and_save_interview_prep(client.app.state.db, alpen_job["id"])["id"] >= 2
