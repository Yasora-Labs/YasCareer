"""Offline tests for DOCX CV intake, stack detection, ATS audit, tailoring, and exports."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from yascareer.app import create_app
from yascareer.ats_optimizer import audit_cv_for_job
from yascareer.cv_export import build_tailored_cv, render_ats_docx, render_ats_markdown
from yascareer.cv_parser import (
    canonicalize_skill,
    detect_primary_stacks,
    extract_text_from_docx,
    inspect_docx_layout,
    parse_cv_sections,
    parse_cv_text,
)
from yascareer.scoring import score_job


def _make_docx(document_xml: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()


SAMPLE_SECTIONS = {
    "display_name": "Alex Example",
    "headline": "Senior Backend Engineer",
    "contact": ["alex@example.invalid", "Berlin, Germany"],
    "summary": "Backend engineer with 6 years building Python and FastAPI APIs.",
    "skills": ["python", "fastapi", "postgresql", "docker", "pytest"],
    "experience": [
        "Built high-throughput Python and FastAPI microservices reducing latency by 35%.",
        "Maintained legacy internal reporting scripts.",
    ],
    "projects": ["Open-source SQLite job tracker with pytest CI."],
    "education": ["M.Sc. Computer Science, TU Berlin"],
    "certifications": ["AWS Certified Developer"],
    "languages": ["en", "de"],
}


def test_docx_roundtrip_and_clean_layout() -> None:
    raw_docx = render_ats_docx(SAMPLE_SECTIONS, title="Alex Example")
    text = extract_text_from_docx(raw_docx)
    meta = inspect_docx_layout(raw_docx)

    assert "Alex Example" in text
    assert "Senior Backend Engineer" in text
    assert "FastAPI" in text
    assert meta["source_format"] == "docx"
    assert meta["table_count"] == 0
    assert meta["drawing_count"] == 0
    assert meta["textbox_count"] == 0
    assert meta["column_count"] == 1

    md = render_ats_markdown(SAMPLE_SECTIONS, title="Alex Example")
    assert "# Alex Example" in md
    assert "## Experience" in md
    assert "## Skills" in md


def test_docx_rejects_doctype_and_detects_tables() -> None:
    bad_xml = '<!DOCTYPE foo [<!ENTITY xxe "bad">]><w:document/>'
    with pytest.raises(ValueError, match="DOCTYPE"):
        extract_text_from_docx(_make_docx(bad_xml))

    table_xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:tbl><w:tr><w:tc><w:p><w:r><w:t>Cell text</w:t></w:r></w:p>"
        "</w:tc></w:tr></w:tbl><w:sectPr><w:cols w:num=\"2\"/></w:sectPr></w:body>"
        "</w:document>"
    )
    table_docx = _make_docx(table_xml)
    assert "Cell text" in extract_text_from_docx(table_docx)
    meta = inspect_docx_layout(table_docx)
    assert meta["table_count"] == 1
    assert meta["column_count"] == 2


def test_java_stack_detection_aliases_and_german_cv_sections() -> None:
    assert canonicalize_skill("SpringBoot") == "spring boot"
    assert canonicalize_skill("k8s") == "kubernetes"
    assert canonicalize_skill("postgres") == "postgresql"
    assert canonicalize_skill("golang") == "go"

    de_cv = (
        "Max Mustermann\n"
        "Senior Java Developer\n"
        "max@example.invalid | München\n"
        "Kurzprofil\n"
        "Erfahrener Java-Entwickler mit Fokus auf SpringBoot, Kafka und K8s.\n"
        "Kenntnisse\n"
        "Java, SpringBoot, Hibernate, Maven, Postgres, Kafka, Docker, K8s\n"
        "Berufserfahrung\n"
        "- Entwickelt skalierbare Java Microservices mit 99.9% Uptime.\n"
        "Ausbildung\n"
        "- Dipl.-Inf. TU München\n"
        "Sprachen: de, en\n"
    )
    parsed = parse_cv_text(de_cv)
    assert "java" in parsed.skills
    assert "spring boot" in parsed.skills
    assert "postgresql" in parsed.skills
    assert "kubernetes" in parsed.skills
    assert "Java / JVM Backend" in parsed.detected_stacks
    assert set(parsed.languages) >= {"de", "en"}

    stacks = detect_primary_stacks(parsed.skills)
    assert stacks[0]["stack"] == "Java / JVM Backend"
    assert stacks[0]["search_term"] == "Java"

    sections = parse_cv_sections(de_cv)
    assert sections["summary"]
    assert len(sections["experience"]) == 1
    assert len(sections["education"]) == 1


def test_parse_cv_sections_and_ats_audit_must_have_vs_nice_to_have() -> None:
    cv_text = (
        "Alex Example\n"
        "Senior Backend Engineer\n"
        "alex@example.invalid\n"
        "Summary\n"
        "Backend engineer focused on Python and FastAPI services.\n"
        "Skills\n"
        "Python, FastAPI, Postgres, Docker\n"
        "Experience\n"
        "- Built Python and FastAPI APIs with PostgreSQL handling 50k req/min.\n"
        "Education\n"
        "- B.Sc. Computer Science\n"
        "Languages: en, de\n"
    )
    sections = parse_cv_sections(cv_text)
    assert "python" in sections["skills"]
    assert "postgresql" in sections["skills"]
    assert "de" in sections["languages"]

    profile = {
        "display_name": "Alex Example",
        "headline": "Senior Backend Engineer",
        "skills": ["python", "fastapi", "postgres", "docker"],
        "languages": ["en", "de"],
        "country": "DE",
        "remote_rule": "remote_only",
        "raw_cv_text": cv_text,
        "cv_sections": sections,
        "cv_layout_meta": {"table_count": 0, "column_count": 1},
    }
    job = {
        "title": "Senior Python Backend Engineer",
        "company": "Nordic Cloud GmbH",
        "description": (
            "Build Python, FastAPI, PostgreSQL, and Kubernetes services. "
            "Nice to have: experience with Terraform and Kafka."
        ),
        "requirements": ["python", "fastapi", "kubernetes"],
        "languages": ["en"],
        "country": "DE",
        "work_model": "remote",
    }
    audit = audit_cv_for_job(profile, job)
    # Alias matching: profile 'postgres' matches job 'postgresql'
    assert "postgresql" in audit["matched_skills"]
    assert "python" in audit["matched_skills"]
    assert "kubernetes" in audit["missing_must_have"]
    assert "terraform" in audit["missing_nice_to_have"]
    assert audit["keyword_match_percent"] > 40.0
    assert audit["eligibility"]["language_ok"] is True
    assert audit["eligibility"]["location_ok"] is True
    assert any(ev["skill"] == "python" for ev in audit["screening_evidence"])

    checks = {c["check"]: c["passed"] for c in audit["ats_checks"]}
    assert checks["contact_info_present"] is True
    assert checks["experience_impact_metrics"] is True

    scored = score_job(job, profile)
    assert scored["ats_match_percent"] == audit["keyword_match_percent"]
    assert "kubernetes" in scored["missing_must_have"]


def test_build_tailored_cv_stays_strictly_grounded() -> None:
    profile = {
        "display_name": "Alex Example",
        "headline": "Senior Backend Engineer",
        "skills": ["docker", "python", "fastapi"],
        "languages": ["en", "de"],
        "country": "DE",
        "remote_rule": "remote_only",
        "raw_cv_text": "",
        "cv_sections": {
            "summary": "Backend engineer experienced in Python and FastAPI.",
            "skills": ["docker", "python", "fastapi"],
            "experience": [
                "Maintained internal documentation.",
                "Designed Python and FastAPI microservices.",
            ],
            "education": ["B.Sc. Computer Science"],
        },
    }
    job = {
        "title": "Python FastAPI Engineer",
        "company": "Acme GmbH",
        "description": "Requires Python, FastAPI, and Kubernetes.",
        "requirements": ["python", "fastapi", "kubernetes"],
        "languages": ["en"],
        "country": "DE",
        "work_model": "remote",
    }
    built = build_tailored_cv(profile, job)
    assert built["grounded"] is True
    assert "kubernetes" not in built["tailored_text"].lower()
    assert "FastAPI" in built["sections"]["experience"][0]
    assert built["sections"]["skills"][:2] == ["python", "fastapi"]


def test_cv_ats_api_endpoints_and_backup_roundtrip(tmp_path: Path) -> None:
    app = create_app(tmp_path / "cv_ats.db")
    with TestClient(app) as client:
        raw_docx = render_ats_docx(SAMPLE_SECTIONS, title="Alex Example")
        res = client.post(
            "/api/profile/import-cv",
            files={
                "file": (
                    "resume.docx",
                    raw_docx,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["extracted"]["source_format"] == "docx"
        assert body["extracted"]["skills_count"] >= 3
        assert "Python Backend" in body["extracted"]["detected_stacks"]

        sec_res = client.get("/api/profile/cv-sections")
        assert sec_res.status_code == 200
        assert "python" in sec_res.json()["cv_sections"]["skills"]

        upd = client.put(
            "/api/profile/cv-sections",
            json={"summary": "Updated grounded summary for backend roles."},
        )
        assert upd.status_code == 200
        assert upd.json()["summary"] == "Updated grounded summary for backend roles."

        prof_docx = client.get("/api/profile/export.docx")
        assert prof_docx.status_code == 200
        assert prof_docx.content[:2] == b"PK"
        assert "Updated grounded summary" in extract_text_from_docx(prof_docx.content)

        prof_md = client.get("/api/profile/export.md")
        assert prof_md.status_code == 200
        assert "Updated grounded summary" in prof_md.text

        demo = client.post("/api/demo/load")
        assert demo.status_code == 200
        jobs = client.get("/api/jobs").json()
        assert jobs
        job_id = jobs[0]["id"]

        audit_res = client.get(f"/api/jobs/{job_id}/ats-audit")
        assert audit_res.status_code == 200
        assert "ats_score" in audit_res.json()

        tailor_res = client.post(f"/api/jobs/{job_id}/tailor-cv", json={})
        assert tailor_res.status_code == 200
        rev = tailor_res.json()
        assert rev["job_id"] == job_id
        assert rev["tailored_text"]

        revs = client.get(f"/api/cv/revisions?job_id={job_id}").json()
        assert any(r["id"] == rev["id"] for r in revs)

        # Update revision title and verify Markdown + DOCX exports
        patched = client.put(
            f"/api/cv/revisions/{rev['id']}",
            json={"title": "Tailored Backend CV v2"},
        )
        assert patched.status_code == 200
        assert patched.json()["title"] == "Tailored Backend CV v2"

        rev_docx = client.get(f"/api/cv/revisions/{rev['id']}/export.docx")
        assert rev_docx.status_code == 200
        assert rev_docx.content[:2] == b"PK"
        assert inspect_docx_layout(rev_docx.content)["table_count"] == 0

        rev_md = client.get(f"/api/cv/revisions/{rev['id']}/export.md")
        assert rev_md.status_code == 200
        assert "## Skills" in rev_md.text

        # Backup & restore preserves cv_revisions
        backup = client.get("/api/backup/json").json()
        assert len(backup["cv_revisions"]) == 1
        restored = client.post("/api/restore/json", json=backup)
        assert restored.status_code == 200
        assert restored.json()["cv_revisions"] == 1

        # Delete revision
        deleted = client.delete(f"/api/cv/revisions/{rev['id']}")
        assert deleted.status_code == 200
        assert client.get(f"/api/cv/revisions/{rev['id']}").status_code == 404
