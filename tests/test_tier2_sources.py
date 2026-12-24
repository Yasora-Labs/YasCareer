"""Offline tests for international source packs, auto-stack setup, ATS/API adapters, and alerts."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from yascareer.adapters import _infer_country, resolve_source_url
from yascareer.app import create_app
from yascareer.job_alerts import canonicalize_alert_url, detect_alert_provider, parse_job_alert
from yascareer.presets import default_pack_for_country
from yascareer.regional_adapters import (
    parse_adzuna_payload,
    parse_ashby_payload,
    parse_jooble_payload,
    parse_smartrecruiters_payload,
    parse_workable_payload,
)


def test_default_pack_for_country_mapping() -> None:
    assert default_pack_for_country("DE") == "germany"
    assert default_pack_for_country("CH") == "switzerland"
    assert default_pack_for_country("AT") == "austria"
    assert default_pack_for_country("UK") == "uk"
    assert default_pack_for_country("IE") == "uk"
    assert default_pack_for_country("US") == "us"
    assert default_pack_for_country("CA") == "canada"
    assert default_pack_for_country("NL") == "netherlands"
    assert default_pack_for_country("BE") == "netherlands"
    assert default_pack_for_country("FR") == "france"
    assert default_pack_for_country("SE") == "nordics"
    assert default_pack_for_country("ES") == "spain_portugal"
    assert default_pack_for_country("IT") == "italy"
    assert default_pack_for_country("PL") == "poland_cee"
    assert default_pack_for_country("AU") == "australia_nz"
    assert default_pack_for_country("JP") == "global_remote"

    assert _infer_country("Stockholm, Sweden") == "SE"
    assert _infer_country("Zurich, Switzerland") == "CH"
    assert _infer_country("Toronto, Canada") == "CA"
    assert _infer_country("Warsaw, Poland") == "PL"
    assert _infer_country("Sydney, Australia") == "AU"


def test_country_pack_and_auto_stack_endpoint(tmp_path: Path) -> None:
    app = create_app(tmp_path / "country_packs.db")
    with TestClient(app) as client:
        res = client.post(
            "/api/sources/presets/country",
            json={"country": "NL", "include_global": True},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["country"] == "NL"
        assert data["packs_enabled"] == ["netherlands", "global_remote"]
        assert len(data["source_ids"]) >= 4

        # Set a Java/Spring Boot profile and auto-configure for Germany
        client.put(
            "/api/profile",
            json={"skills": ["java", "spring boot", "hibernate", "kafka"], "country": "DE"},
        )
        auto_de = client.post(
            "/api/sources/presets/country",
            json={"country": "DE", "include_global": True, "auto_stack": True},
        )
        assert auto_de.status_code == 200
        de_names = [s["name"] for s in auto_de.json()["stack_sources"]]
        assert "Bundesagentur: Java (Auto stack)" in de_names

        # Auto-configure for Switzerland creates a Jobicy Switzerland stack feed
        auto_ch = client.post(
            "/api/sources/presets/country",
            json={"country": "CH", "include_global": False, "auto_stack": True},
        )
        assert auto_ch.status_code == 200
        ch_names = [s["name"] for s in auto_ch.json()["stack_sources"]]
        assert "Jobicy Switzerland: Java (Auto stack)" in ch_names

        # Auto-configure for Canada creates a Remotive stack feed
        auto_ca = client.post(
            "/api/sources/presets/country",
            json={"country": "CA", "include_global": False, "auto_stack": True},
        )
        assert auto_ca.status_code == 200
        ca_names = [s["name"] for s in auto_ca.json()["stack_sources"]]
        assert "Remotive: Java (Auto stack)" in ca_names


def test_new_ats_and_api_key_adapters() -> None:
    ashby_jobs = parse_ashby_payload(
        {
            "jobs": [
                {
                    "id": "ash-1",
                    "title": "Senior Python Engineer",
                    "location": "Berlin, Germany",
                    "jobUrl": "https://jobs.ashbyhq.com/acme/ash-1",
                    "isRemote": True,
                    "descriptionPlain": "Python FastAPI backend engineering.",
                    "department": "Engineering",
                    "publishedAt": "2026-12-20T10:00:00Z",
                }
            ]
        },
        {"company": "acme"},
    )
    assert len(ashby_jobs) == 1
    assert ashby_jobs[0].work_model == "remote"
    assert ashby_jobs[0].country == "DE"

    sr_jobs = parse_smartrecruiters_payload(
        {
            "content": [
                {
                    "id": "sr-99",
                    "name": "Backend Developer (m/w/d)",
                    "company": {"name": "EuroTech GmbH"},
                    "location": {"city": "Munich", "country": "de", "remote": True},
                    "department": {"label": "Platform"},
                    "releasedDate": "2026-12-21T08:00:00Z",
                }
            ]
        },
        {"company": "eurotech"},
    )
    assert len(sr_jobs) == 1
    assert sr_jobs[0].company == "EuroTech GmbH"
    assert sr_jobs[0].country == "DE"

    workable_jobs = parse_workable_payload(
        {
            "name": "CloudWorks",
            "jobs": [
                {
                    "shortcode": "CW123",
                    "title": "Platform Engineer",
                    "url": "https://apply.workable.com/cloudworks/j/CW123/",
                    "city": "Amsterdam",
                    "country": "Netherlands",
                    "telecommuting": True,
                    "department": "Infrastructure",
                }
            ],
        },
        {"company": "cloudworks"},
    )
    assert len(workable_jobs) == 1
    assert workable_jobs[0].country == "NL"
    assert workable_jobs[0].work_model == "remote"

    adzuna_jobs = parse_adzuna_payload(
        {
            "results": [
                {
                    "id": "az-1",
                    "title": "Python Developer",
                    "company": {"display_name": "Berlin Labs"},
                    "location": {"display_name": "Berlin, Germany"},
                    "description": "Remote Python & PostgreSQL role.",
                    "redirect_url": "https://www.adzuna.de/land/ad/az-1",
                    "salary_min": 75000,
                    "salary_max": 90000,
                    "category": {"label": "IT Jobs"},
                }
            ]
        },
        {"country": "de"},
    )
    assert len(adzuna_jobs) == 1
    assert adzuna_jobs[0].salary_min == 75000
    assert adzuna_jobs[0].salary_currency == "EUR"

    jooble_jobs = parse_jooble_payload(
        {
            "jobs": [
                {
                    "id": "jb-1",
                    "title": "Data Engineer",
                    "company": "Alpine Data",
                    "location": "Zurich, Switzerland",
                    "snippet": "Python ETL and SQL pipelines.",
                    "link": "https://ch.jooble.org/desc/jb-1",
                }
            ]
        },
        {"country": "CH"},
    )
    assert len(jooble_jobs) == 1
    assert jooble_jobs[0].country == "CH"

    with pytest.raises(ValueError, match="app_id"):
        resolve_source_url("adzuna", {"country": "de"})
    with pytest.raises(ValueError, match="api_key"):
        resolve_source_url("jooble", {})


def test_job_alert_parsers_text_html_and_salary() -> None:
    assert detect_alert_provider(sender="jobalerts-noreply@linkedin.com") == "linkedin"
    assert detect_alert_provider(body="https://www.xing.com/jobs/berlin-python-123") == "xing"
    assert (
        detect_alert_provider(body="https://www.stepstone.de/stellenangebote--Python-123.html")
        == "stepstone"
    )
    assert detect_alert_provider(body="https://de.indeed.com/viewjob?jk=abc123&utm_source=x") == (
        "indeed"
    )
    assert detect_alert_provider(body="https://www.glassdoor.de/job-listing/java-123.htm") == (
        "glassdoor"
    )
    assert detect_alert_provider(body="https://www.welcometothejungle.com/en/jobs/dev") == "wttj"

    clean_li = canonicalize_alert_url(
        "https://www.linkedin.com/comm/jobs/view/4012345678/?trk=eml&utm_source=mail",
        "linkedin",
    )
    assert clean_li == "https://www.linkedin.com/jobs/view/4012345678"

    clean_in = canonicalize_alert_url(
        "https://de.indeed.com/viewjob?jk=abc999&utm_source=alert&from=email",
        "indeed",
    )
    assert clean_in == "https://de.indeed.com/viewjob?jk=abc999"

    alert_body = (
        "Senior Python Backend Engineer\n"
        "Hansa Tech GmbH · Berlin, Germany (Remote)\n"
        "Salary: €80,000 - €95,000\n"
        "https://www.linkedin.com/comm/jobs/view/4012345678/?trk=eml\n"
        "\n"
        "Manage your alert preferences:\n"
        "https://www.linkedin.com/psettings/unsubscribe\n"
    )
    parsed = parse_job_alert(
        subject="New Python jobs in Germany",
        sender="jobalerts-noreply@linkedin.com",
        body=alert_body,
    )
    assert parsed["provider"] == "linkedin"
    jobs = parsed["jobs"]
    assert len(jobs) == 1
    assert jobs[0].title == "Senior Python Backend Engineer"
    assert jobs[0].company == "Hansa Tech GmbH"
    assert jobs[0].country == "DE"
    assert jobs[0].work_model == "remote"
    assert jobs[0].salary_min == 80000
    assert jobs[0].salary_max == 95000
    assert jobs[0].salary_currency == "EUR"

    # HTML email alert support
    html_alert = (
        "<div><p>Java Spring Boot Engineer - RhineBank AG - Frankfurt, Germany</p>"
        '<a href="https://www.stepstone.de/stellenangebote--Java-12345.html?utm_source=a">'
        "View job</a></div>"
    )
    html_parsed = parse_job_alert(subject="StepStone Alert", body=html_alert)
    assert html_parsed["provider"] == "stepstone"
    assert len(html_parsed["jobs"]) == 1
    assert html_parsed["jobs"][0].country == "DE"


def test_import_job_alerts_endpoint(tmp_path: Path) -> None:
    app = create_app(tmp_path / "alerts.db")
    with TestClient(app) as client:
        client.put(
            "/api/profile",
            json={
                "skills": ["python", "fastapi", "postgresql"],
                "languages": ["en", "de"],
                "country": "DE",
                "remote_rule": "remote_only",
            },
        )
        body = (
            "Python FastAPI Engineer - Rhein Cloud GmbH - Remote, Germany\n"
            "https://www.xing.com/jobs/remote-python-fastapi-987654?utm_source=email\n"
        )
        res = client.post(
            "/api/jobs/import-alerts",
            json={"subject": "XING Job Alert", "body": body},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["provider"] == "xing"
        assert data["imported"] == 1
        assert data["inserted"] == 1
        assert data["scored"] >= 1

        jobs = client.get("/api/jobs").json()
        assert len(jobs) == 1
        assert jobs[0]["company"] == "Rhein Cloud GmbH"
        assert jobs[0]["score"] is not None
