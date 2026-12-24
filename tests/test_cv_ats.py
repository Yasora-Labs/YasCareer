"""Offline tests for DOCX CV intake, ATS audit, grounded tailoring, and DOCX export."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from yascareer.app import create_app
from yascareer.ats_optimizer import audit_cv_for_job
from yascareer.cv_export import build_tailored_cv, render_ats_docx
from yascareer.cv_parser import (
    extract_text_from_docx,
    inspect_docx_layout,
    parse_cv_sections,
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
        "Built high-throughput Python and FastAPI microservices on PostgreSQL.",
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


def test_parse_cv_sections_and_ats_audit() -> None:
    cv_text = (
        "Alex Example\n"
        "Senior Backend Engineer\n"
        "Summary\n"
        "Backend engineer focused on Python and FastAPI services.\n"
        "Skills\n"
        "Python, FastAPI, PostgreSQL, Docker\n"
        "Experience\n"
        "- Built Python and FastAPI APIs with PostgreSQL.\n"
        "Education\n"
        "- B.Sc. Computer Science\n"
        "Languages: en, de\n"
    )
    sections = parse_cv_sections(cv_text)
    assert "python" in sections["skills"]
    assert "de" in sections["languages"]
    assert len(sections["experience"]) == 1
    assert len(sections["education"]) == 1

    profile = {
        "display_name": "Alex Example",
        "headline": "Senior Backend Engineer",
        "skills": ["python", "fastapi", "postgresql", "docker"],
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
        "description": "Build Python, FastAPI, PostgreSQL, and Kubernetes services.",
        "requirements": ["python", "fastapi", "kubernetes"],
        "languages": ["en"],
        "country": "DE",
        "work_model": "remote",
    }
    audit = audit_cv_for_job(profile, job)
    assert "python" in audit["matched_skills"]
    assert "fastapi" in audit["matched_skills"]
    assert "kubernetes" in audit["missing_skills"]
    assert audit["keyword_match_percent"] > 50.0
    assert audit["eligibility"]["language_ok"] is True
    assert audit["eligibility"]["location_ok"] is True
    assert any(ev["skill"] == "python" for ev in audit["screening_evidence"])

    scored = score_job(job, profile)
    assert scored["ats_match_percent"] == audit["keyword_match_percent"]
    assert "kubernetes" in scored["missing_skills"]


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
    # Must never fabricate missing skills like Kubernetes into the tailored CV.
    assert "kubernetes" not in built["tailored_text"].lower()
    # Most relevant experience bullet should be prioritized first.
    assert "FastAPI" in built["sections"]["experience"][0]
    assert built["sections"]["skills"][:2] == ["python", "fastapi"]


def test_cv_ats_api_endpoints(tmp_path: Path) -> None:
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

        rev_docx = client.get(f"/api/cv/revisions/{rev['id']}/export.docx")
        assert rev_docx.status_code == 200
        assert rev_docx.content[:2] == b"PK"
        assert inspect_docx_layout(rev_docx.content)["table_count"] == 0
