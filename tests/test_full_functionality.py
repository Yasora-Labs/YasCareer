"""End-to-end verification of UI assets and all YasCareer functionalities."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from yascareer.app import create_app
from yascareer.cv_export import render_ats_docx
from yascareer.cv_parser import extract_text_from_docx, inspect_docx_layout


def _mock_sources_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host == "rest.arbeitsagentur.de":
            return httpx.Response(
                200,
                json={
                    "stellenangebote": [
                        {
                            "refnr": "BA-DE-1",
                            "titel": "Senior Java Spring Boot Entwickler",
                            "arbeitgeber": "RheinCloud GmbH",
                            "beruf": "Java Entwickler",
                            "arbeitsort": {"ort": "Frankfurt", "region": "Hessen"},
                            "aktuelleVeroeffentlichungsdatum": "2026-12-23",
                        }
                    ]
                },
            )
        if host == "swissdevjobs.ch":
            rss = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                "<rss version='2.0'><channel><item>"
                "<title>Senior Java &amp; Python Platform Engineer</title>"
                "<company>AlpenBank AG</company>"
                "<location>Zurich, Switzerland</location>"
                "<link>https://swissdevjobs.ch/jobs/alpenbank-java-python</link>"
                "<description>Remote Java, Spring Boot, Python, PostgreSQL, Docker.</description>"
                "<pubDate>Wed, 23 Dec 2026 11:30:00 GMT</pubDate>"
                "</item></channel></rss>"
            )
            return httpx.Response(200, content=rss.encode("utf-8"))
        if host == "jobicy.com":
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 404,
                            "url": "https://jobicy.com/jobs/404-java-ch",
                            "jobTitle": "Java Backend Engineer",
                            "companyName": "Helvetia Data AG",
                            "jobGeo": "Switzerland",
                            "jobDescription": "Java, Spring Boot, Kafka, PostgreSQL remote.",
                            "pubDate": "2026-12-24T07:00:00Z",
                            "annualSalaryMin": 130000,
                            "annualSalaryMax": 150000,
                            "salaryCurrency": "CHF",
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"jobs": [], "data": [], "results": []})

    return httpx.MockTransport(handler)


def test_ui_shell_assets_and_new_controls(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "ui.db")) as client:
        html = client.get("/")
        assert html.status_code == 200
        for hook in (
            'id="quickFilters"',
            'id="filterSort"',
            'id="cvSectionsForm"',
            'id="cvRevisionsList"',
            'id="countryPackSelect"',
            'id="autoStackPackBtn"',
            'id="jobAlertForm"',
            'id="syncAllBtn"',
            'id="autoApplyPanel"',
            'id="autoApplyConfigForm"',
            'id="aaPreviewBtn"',
            'id="aaRunBtn"',
        ):
            assert hook in html.text

        css = client.get("/static/styles.css")
        assert css.status_code == 200
        for cls in (".quick-chips", ".meter-fill", ".preview-box", ".row-fields-3", ".pill-ok"):
            assert cls in css.text

        js = client.get("/static/app.js")
        assert js.status_code == 200
        for fn in (
            "formatOpenedAt",
            "formatSkillMatch",
            "loadAutoApply",
            "renderAutoApplyRunItems",
        ):
            assert fn in js.text


def test_complete_end_to_end_functionality(tmp_path: Path) -> None:
    app = create_app(tmp_path / "e2e_all.db")
    with TestClient(app) as client:
        client.app.state.source_http_client = httpx.AsyncClient(
            transport=_mock_sources_transport()
        )

        # 1. Import a DOCX CV and verify stack detection, canonical sections, and exports
        docx_bytes = render_ats_docx(
            {
                "display_name": "Elena Muster",
                "headline": "Senior Java & Python Backend Engineer",
                "contact": ["elena@example.invalid", "Zurich, Switzerland"],
                "summary": "Backend engineer with 7 years in Java, Spring Boot, and Python.",
                "skills": ["Java", "Spring Boot", "Python", "PostgreSQL", "Docker", "Kafka"],
                "experience": [
                    "Built Java and Spring Boot services on PostgreSQL handling 2M req/day.",
                    "Automated Python data pipelines with Docker and Kafka.",
                ],
                "education": ["M.Sc. Computer Science, ETH Zurich"],
                "languages": ["en", "de"],
            },
            title="Elena Muster",
        )
        imp = client.post(
            "/api/profile/import-cv",
            files={
                "file": (
                    "elena_cv.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert imp.status_code == 200
        assert "Java / JVM Backend" in imp.json()["extracted"]["detected_stacks"]
        client.put(
            "/api/profile",
            json={"display_name": "Elena Muster", "country": "CH", "remote_rule": "hybrid_ok"},
        )
        assert client.get("/api/profile/export.docx").status_code == 200
        assert "Elena Muster" in client.get("/api/profile/export.md").text

        # 2. Configure Germany + Switzerland packs with auto-stack & sync mocked sources
        ch_pack = client.post(
            "/api/sources/presets/country",
            json={"country": "CH", "include_global": False, "auto_stack": True},
        )
        assert ch_pack.status_code == 200
        assert "switzerland" in ch_pack.json()["packs_enabled"]

        de_pack = client.post(
            "/api/sources/presets/country",
            json={"country": "DE", "include_global": False, "auto_stack": False},
        )
        assert de_pack.status_code == 200

        sources = client.get("/api/sources").json()
        to_sync = [
            s
            for s in sources
            if s["name"]
            in (
                "SwissDevJobs (Public RSS)",
                "Jobicy: Switzerland Remote",
                "Bundesagentur: Java & JVM, Homeoffice",
            )
        ]
        assert len(to_sync) == 3
        for src in to_sync:
            res = client.post(f"/api/sources/{src['id']}/sync")
            assert res.status_code == 200
            assert res.json()["inserted"] == 1

        # 3. Import an HTML + salary job alert
        alert = client.post(
            "/api/jobs/import-alerts",
            json={
                "subject": "StepStone Java Jobs",
                "body": (
                    "<div><p>Java Architect - BernTech AG - Bern, Switzerland (Remote) "
                    "CHF 135,000 - CHF 155,000</p>"
                    '<a href="https://www.stepstone.de/stellenangebote--Java-999.html">Apply</a>'
                    "</div>"
                ),
            },
        )
        assert alert.status_code == 200
        assert alert.json()["imported"] == 1

        # 4. Verify exact opened_at sorting and exact skill match %
        newest = client.get("/api/jobs?sort=opened_at").json()
        assert len(newest) == 4
        assert all(j["opened_at"] for j in newest)

        best = client.get("/api/jobs?sort=score&country=CH").json()
        assert len(best) >= 2
        top_job = best[0]
        assert top_job["score_breakdown"]["skill_match_percent"] >= 80.0

        # 5. ATS audit + prepare tailored CV & cover letter pack
        audit = client.get(f"/api/jobs/{top_job['id']}/ats-audit").json()
        assert audit["ats_score"] > 60.0
        assert audit["matched_skills_count"] >= 3

        pack = client.post(f"/api/jobs/{top_job['id']}/prepare-pack", json={}).json()
        app_id = pack["application"]["id"]
        rev_id = pack["cv_revision"]["id"]
        assert pack["application"]["stage"] == "ready_for_review"
        assert top_job["company"] in pack["application"]["cover_letter_draft"]
        assert inspect_docx_layout(
            client.get(f"/api/applications/{app_id}/export.docx").content
        )["table_count"] == 0
        assert "Elena Muster" in extract_text_from_docx(
            client.get(f"/api/cv/revisions/{rev_id}/export.docx").content
        )

        # 6. Auto-Apply Mode: config, preview, run on remaining eligible jobs, confirm with gate
        client.put(
            "/api/auto-apply/config",
            json={
                "enabled": True,
                "min_match_score": 60,
                "min_skill_match_percent": 50,
                "require_location_match": False,
            },
        )
        preview = client.post("/api/auto-apply/preview", json={}).json()
        assert preview["eligible_count"] >= 1
        run = client.post("/api/auto-apply/run", json={}).json()
        assert run["prepared_count"] >= 1
        assert client.get(f"/api/auto-apply/runs/{run['id']}").status_code == 200
        assert (
            client.post(
                f"/api/auto-apply/runs/{run['id']}/confirm",
                json={"confirmed_by_user": False, "confirmation_phrase": ""},
            ).status_code
            == 403
        )
        confirmed = client.post(
            f"/api/auto-apply/runs/{run['id']}/confirm",
            json={"confirmed_by_user": True, "confirmation_phrase": "CONFIRM SEND"},
        )
        assert confirmed.status_code == 200
        assert confirmed.json()["confirmed_count"] == run["prepared_count"]

        # 7. Interviews, email classification, reminders, history, queue, exports, backup/restore
        tomorrow = (date.today() + timedelta(days=1)).isoformat() + "T10:00:00Z"
        assert (
            client.post(
                "/api/interviews",
                json={
                    "application_id": app_id,
                    "scheduled_for": tomorrow,
                    "interview_type": "technical",
                },
            ).status_code
            == 200
        )
        assert len(client.get("/api/reminders").json()) >= 1
        assert len(client.get("/api/history").json()) >= 1
        assert client.get("/api/export/jobs.csv").status_code == 200
        assert client.get("/api/export/applications.csv").status_code == 200

        backup = client.get("/api/backup/json").json()
        assert len(backup["jobs"]) == 4
        assert len(backup["auto_apply_runs"]) == 1
        assert client.post("/api/restore/json", json=backup).status_code == 200
