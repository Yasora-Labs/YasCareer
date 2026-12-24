"""Tests for precision parsers, dismiss/blocklist, Autopilot + .eml, bilingual, and prep."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from yascareer.autopilot import (
    build_daily_digest,
    get_autopilot_config,
    ingest_eml_directory,
    is_autopilot_due,
    update_autopilot_config,
)
from yascareer.db import connect, run_migrations, seed_defaults
from yascareer.feedback import dismiss_job, is_company_blocked, list_blocked_companies, unblock_company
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
from yascareer.repository import update_profile


def _conn(tmp_path: Path) -> sqlite3.Connection:
    conn = connect(tmp_path / "p6.db")
    run_migrations(conn)
    seed_defaults(conn)
    return conn


def test_precision_parsers_and_fx() -> None:
    langs = extract_language_requirements("Required: C1 German and B2 English.")
    assert langs["de"] == "C1"
    assert langs["en"] == "B2"

    assert extract_years_experience("Looking for 5+ years of experience with Java.") == 5
    assert extract_years_experience("Mindestens 3 Jahre Berufserfahrung.") == 3

    low, high, cur = extract_salary_from_text("Compensation: CHF 120k - CHF 145k remote.")
    assert (low, high, cur) == (120000, 145000, "CHF")

    eur = convert_salary(120000, "CHF", "EUR")
    assert eur is not None and 120000 < eur < 140000

    assert detect_job_language({"title": "Java Entwickler", "description": "Wir suchen mit Erfahrung und Homeoffice."}) == "de"
    assert detect_job_language({"title": "Backend Engineer", "description": "Remote microservices."}) == "en"


def test_dismiss_blocklist_autopilot_and_interview_prep(tmp_path: Path) -> None:
    conn = _conn(tmp_path)
    try:
        update_profile(
            conn,
            {
                "display_name": "Max Mustermann",
                "skills": ["java", "spring boot", "postgresql"],
                "languages": ["en", "de"],
            },
            raw_cv_text="Java Spring Boot PostgreSQL engineer.",
        )
        conn.execute(
            """
            INSERT INTO jobs (
                canonical_url, dedupe_key, title, company, location, country,
                work_model, languages_json, description, requirements_json,
                posting_status, discovered_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', '2026-12-24T00:00:00+00:00', '2026-12-24T00:00:00+00:00')
            """,
            (
                "https://example.org/jobs/1",
                "dk1",
                "Senior Java Entwickler",
                "AlpenBank AG",
                "Zurich",
                "CH",
                "remote",
                '["de"]',
                "Java, Spring Boot und Kubernetes gesucht.",
                '["java","spring boot"]',
            ),
        )
        job_id = int(conn.execute("SELECT id FROM jobs").fetchone()[0])

        res = dismiss_job(conn, job_id, reason="block_company", block_company=True)
        assert res["status"] == "dismissed"
        assert is_company_blocked(conn, "AlpenBank AG") is True
        assert len(list_blocked_companies(conn)) == 1
        unblock_company(conn, "AlpenBank AG")
        assert is_company_blocked(conn, "AlpenBank AG") is False

        cfg = update_autopilot_config(conn, {"enabled": True, "interval_hours": 4})
        assert cfg["enabled"] is True
        assert is_autopilot_due(conn) is True
        assert get_autopilot_config(conn)["interval_hours"] == 4

        eml_dir = tmp_path / "eml"
        eml_dir.mkdir()
        (eml_dir / "alert.eml").write_text(
            "From: jobalerts-noreply@linkedin.com\n"
            "Subject: Java jobs\n\n"
            "Java Engineer - Acme GmbH - Berlin\nhttps://www.linkedin.com/jobs/view/12345\n",
            encoding="utf-8",
        )
        eml_res = ingest_eml_directory(conn, str(eml_dir))
        assert eml_res["files_seen"] == 1
        assert eml_res["jobs_imported"] == 1

        digest = build_daily_digest(conn, hours=48)
        assert digest["new_jobs_count"] >= 1

        job = dict(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
        job["languages"] = ["de"]
        job["requirements"] = ["java", "spring boot"]

        letter_de = build_bilingual_cover_letter(
            conn.execute("SELECT * FROM profiles").fetchone() and {
                "display_name": "Max Mustermann",
                "skills": ["java", "spring boot"],
                "languages": ["en", "de"],
            },
            job,
            language="de",
        )
        assert "Sehr geehrtes Recruiting-Team" in letter_de

        diff = verify_grounding_diff(
            {"skills": ["java"], "raw_cv_text": "Java backend"},
            "Experienced in Java and Kubernetes.",
        )
        assert diff["grounded"] is False
        assert "kubernetes" in diff["ungrounded_keywords"]

        brief = build_interview_prep_brief(
            {"display_name": "Max Mustermann", "skills": ["java", "spring boot"], "languages": ["en", "de"]},
            job,
        )
        assert brief["brief"]["company"] == "AlpenBank AG"

        saved = prepare_and_save_interview_prep(conn, job_id)
        assert saved["company"] == "AlpenBank AG"
        assert "Interview Prep" in saved["brief_markdown"]
    finally:
        conn.close()
