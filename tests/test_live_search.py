"""Tests for country normalization, multi-word search, and live Discover search."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from yascareer.adapters import NormalizedJob, normalize_country
from yascareer.app import create_app
from yascareer.db import db_session
from yascareer.regional_adapters import parse_bundesagentur_payload
from yascareer.repository import search_jobs, upsert_jobs


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("   ", ""),
        ("Germany", "DE"),
        ("germany", "DE"),
        ("Deutschland", "DE"),
        ("de", "DE"),
        ("DEU", "DE"),
        ("Germany (DE)", "DE"),
        ("Austria", "AT"),
        ("Österreich", "AT"),
        ("AT", "AT"),
        ("Switzerland", "CH"),
        ("Schweiz", "CH"),
        ("Suisse", "CH"),
        ("CH", "CH"),
        ("United Kingdom", "UK"),
        ("UK", "UK"),
        ("GB", "UK"),
        ("United States", "US"),
        ("USA", "US"),
        ("US", "US"),
        ("Netherlands", "NL"),
        ("The Netherlands", "NL"),
        ("France", "FR"),
        ("Spain", "ES"),
        ("España", "ES"),
        ("Italy", "IT"),
        ("Poland", "PL"),
        ("Canada", "CA"),
        ("Australia", "AU"),
        ("global", "GLOBAL"),
        ("Worldwide", "GLOBAL"),
        ("JP", "JP"),
    ],
)
def test_normalize_country(raw: str, expected: str) -> None:
    assert normalize_country(raw) == expected


def _job(
    external_id: str,
    url: str,
    title: str,
    company: str,
    location: str,
    country: str,
    work_model: str = "remote",
    description: str = "",
) -> NormalizedJob:
    return NormalizedJob(
        external_id=external_id,
        canonical_url=url,
        dedupe_key=f"dk-{external_id}",
        title=title,
        company=company,
        location=location,
        country=country,
        work_model=work_model,
        travel_required=0,
        languages=["en"],
        seniority="senior",
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        description=description,
        requirements=["sap", "abap"],
        posted_at="2026-12-20T10:00:00+00:00",
    )


def test_search_jobs_country_aliases_and_multi_word(tmp_path: Path) -> None:
    db_file = tmp_path / "search.db"
    with db_session(db_file) as conn:
        upsert_jobs(
            conn,
            None,
            [
                _job(
                    "1",
                    "https://example.com/1",
                    "SAP S/4HANA Entwickler (ABAP/Fiori)",
                    "Alpha GmbH",
                    "Berlin, Germany",
                    "DE",
                ),
                _job(
                    "2",
                    "https://example.com/2",
                    "Senior SAP ABAP Engineer",
                    "Beta Ltd",
                    "London, UK",
                    "UK",
                ),
                _job(
                    "3",
                    "https://example.com/3",
                    "Global SAP ABAP Consultant",
                    "Gamma Remote",
                    "Worldwide",
                    "GLOBAL",
                ),
            ],
        )
        de_hits = search_jobs(conn, query="sap abap", country="Germany")
        assert {j["external_id"] for j in de_hits} == {"1", "3"}

        de_local = search_jobs(conn, query="SAP ABAP", country="Deutschland")
        assert {j["external_id"] for j in de_local} == {"1", "3"}

        uk_hits = search_jobs(conn, query="sap abap", country="GB")
        assert {j["external_id"] for j in uk_hits} == {"2", "3"}

        uk_name = search_jobs(conn, query="sap abap", country="United Kingdom")
        assert {j["external_id"] for j in uk_name} == {"2", "3"}


def _mock_transport(
    seen_urls: list[str],
    *,
    arbeitnow_status: int = 200,
    remotive_status: int = 200,
    ba_status: int = 200,
    ba_items: list[dict[str, Any]] | None = None,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        host = request.url.host
        if host == "rest.arbeitsagentur.de":
            if ba_status != 200:
                return httpx.Response(ba_status, json={"error": "rate limited"})
            items = (
                ba_items
                if ba_items is not None
                else [
                    {
                        "referenznummer": "BA-1001",
                        "stellenangebotsTitel": "SAP Entwickler (m/w/d)",
                        "hauptberuf": "Informatiker/in",
                        "alleBerufe": ["SAP Entwickler"],
                        "firma": "NordTech GmbH",
                        "stellenlokationen": [
                            {"adresse": {"ort": "Hamburg", "region": "HAMBURG"}}
                        ],
                        "datumErsteVeroeffentlichung": "2026-12-20",
                    }
                ]
            )
            return httpx.Response(200, json={"ergebnisliste": items})
        if host == "www.arbeitnow.com":
            if arbeitnow_status != 200:
                return httpx.Response(arbeitnow_status, json={"error": "too many requests"})
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "slug": "sap-abap-berlin",
                            "company_name": "BerlinERP",
                            "title": "Senior SAP ABAP Developer",
                            "description": "<p>ABAP on S/4HANA in Berlin</p>",
                            "remote": True,
                            "url": "https://www.arbeitnow.com/view/sap-abap-berlin",
                            "tags": ["sap", "abap"],
                            "location": "Berlin, Germany",
                            "created_at": "2026-12-21T08:00:00Z",
                        },
                        {
                            "slug": "unrelated-marketing",
                            "company_name": "OtherCo",
                            "title": "Marketing Manager",
                            "description": "<p>Brand campaigns</p>",
                            "remote": True,
                            "url": "https://www.arbeitnow.com/view/unrelated-marketing",
                            "tags": ["marketing"],
                            "location": "Munich, Germany",
                            "created_at": "2026-12-21T08:00:00Z",
                        },
                    ]
                },
            )
        if host == "remotive.com":
            if remotive_status != 200:
                return httpx.Response(remotive_status, json={"error": "server error"})
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 9001,
                            "url": "https://remotive.com/remote-jobs/software/sap-abap-9001",
                            "title": "Remote SAP ABAP Specialist",
                            "company_name": "CloudERP",
                            "candidate_required_location": "Worldwide",
                            "description": "<p>SAP ABAP Cloud and RAP</p>",
                            "tags": ["sap", "abap"],
                            "publication_date": "2026-12-22T09:00:00",
                        },
                        {
                            "id": 9002,
                            "url": "https://remotive.com/remote-jobs/software/sap-us-9002",
                            "title": "US-Only SAP ABAP Specialist",
                            "company_name": "StatesERP",
                            "candidate_required_location": "United States",
                            "description": "<p>SAP ABAP S/4HANA</p>",
                            "tags": ["sap", "abap"],
                            "publication_date": "2026-12-22T09:00:00",
                        },
                    ]
                },
            )
        raise AssertionError(f"Unexpected URL: {request.url}")

    return httpx.MockTransport(handler)


def test_live_search_endpoint_persists_dedupes_and_handles_germany(tmp_path: Path) -> None:
    app = create_app(tmp_path / "live.db")
    seen: list[str] = []
    with TestClient(app) as client:
        app.state.source_http_client = httpx.AsyncClient(transport=_mock_transport(seen))

        # Validation error when empty
        empty = client.post("/api/jobs/live-search", json={"query": "", "country": ""})
        assert empty.status_code == 400

        # Invalid work_model
        bad_wm = client.post(
            "/api/jobs/live-search", json={"query": "SAP", "country": "DE", "work_model": "mars"}
        )
        assert bad_wm.status_code == 400

        # Live search with friendly country name "Germany"
        res = client.post(
            "/api/jobs/live-search",
            json={"query": "SAP ABAP", "country": "Germany", "limit": 25},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["country"] == "DE"
        assert body["added"] == 3  # BA + Arbeitnow matching + Remotive Worldwide (excludes US-only)
        assert body["errors"] == []
        by_adapter = {s["adapter"]: s for s in body["sources"]}
        assert set(by_adapter) == {"bundesagentur", "arbeitnow", "remotive"}
        assert by_adapter["bundesagentur"]["added"] == 1
        assert by_adapter["arbeitnow"]["fetched"] == 2
        assert by_adapter["arbeitnow"]["matched"] == 1
        assert by_adapter["remotive"]["matched"] == 1

        # Returned jobs include BA row even though its summary title lacked "ABAP"
        titles = {j["title"] for j in body["jobs"]}
        assert "SAP Entwickler (m/w/d)" in titles
        assert "Senior SAP ABAP Developer" in titles
        assert "Remote SAP ABAP Specialist" in titles
        assert "US-Only SAP ABAP Specialist" not in titles
        assert all(j["score"] is not None for j in body["jobs"])

        assert any("rest.arbeitsagentur.de" in u and "was=SAP+ABAP" in u for u in seen)
        assert any("remotive.com" in u and "search=SAP+ABAP" in u for u in seen)

        # Second call deduplicates cleanly and reuses non-enabled live sources
        res2 = client.post(
            "/api/jobs/live-search",
            json={"query": "SAP ABAP", "country": "DE", "limit": 25},
        )
        assert res2.status_code == 200
        assert res2.json()["added"] == 0
        assert res2.json()["updated"] == 3

        sources = client.get("/api/sources").json()
        live_sources = [s for s in sources if s["name"].startswith("Live search:")]
        assert len(live_sources) == 3
        assert all(not s["enabled"] for s in live_sources)

        # GET /api/jobs with "Germany" also finds stored jobs
        listed = client.get("/api/jobs", params={"query": "sap abap", "country": "Germany"})
        assert listed.status_code == 200
        assert {j["title"] for j in listed.json()} >= {
            "Senior SAP ABAP Developer",
            "Remote SAP ABAP Specialist",
        }


def test_live_search_skips_bundesagentur_for_non_de_and_handles_partial_errors(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path / "partial.db")
    seen: list[str] = []
    with TestClient(app) as client:
        app.state.source_http_client = httpx.AsyncClient(
            transport=_mock_transport(seen, arbeitnow_status=429, remotive_status=500)
        )
        res = client.post(
            "/api/jobs/live-search",
            json={"query": "SAP ABAP", "country": "United States", "limit": 10},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["country"] == "US"
        adapters = {s["adapter"]: s for s in body["sources"]}
        assert "bundesagentur" not in adapters
        assert not any("rest.arbeitsagentur.de" in u for u in seen)
        assert adapters["arbeitnow"]["status"] == "rate_limited"
        assert adapters["remotive"]["status"] == "error"
        assert len(body["errors"]) == 2
        assert body["jobs"] == []


def test_live_search_includes_bundesagentur_when_country_empty(tmp_path: Path) -> None:
    app = create_app(tmp_path / "no_country.db")
    seen: list[str] = []
    with TestClient(app) as client:
        app.state.source_http_client = httpx.AsyncClient(transport=_mock_transport(seen))
        res = client.post(
            "/api/jobs/live-search",
            json={"query": "SAP ABAP", "country": "", "limit": 10},
        )
        assert res.status_code == 200
        body = res.json()
        assert {s["adapter"] for s in body["sources"]} == {"bundesagentur", "arbeitnow", "remotive"}
        assert any("rest.arbeitsagentur.de" in u for u in seen)


def test_live_search_rejects_query_over_100_chars(tmp_path: Path) -> None:
    app = create_app(tmp_path / "long_query.db")
    with TestClient(app) as client:
        res = client.post(
            "/api/jobs/live-search",
            json={"query": "a" * 101, "country": "DE"},
        )
        assert res.status_code == 422


def test_parse_bundesagentur_handles_malformed_shapes_safely() -> None:
    assert parse_bundesagentur_payload({"ergebnisliste": "not-a-list"}, {}) == []
    jobs = parse_bundesagentur_payload(
        {
            "ergebnisliste": [
                "not-a-dict",
                42,
                {
                    "referenznummer": "BA-SAFE-1",
                    "stellenangebotsTitel": "SAP ABAP Developer",
                    "hauptberuf": "Softwareentwickler",
                    "alleBerufe": "ABAP",
                    "weitereBerufe": "SAP",
                    "firma": "SafeCorp GmbH",
                    "stellenlokationen": [{"adresse": {"ort": "Berlin", "region": "BERLIN"}}],
                },
            ]
        },
        {},
    )
    assert len(jobs) == 1
    assert jobs[0].requirements == ["softwareentwickler"]
    assert jobs[0].description == "SAP ABAP Developer. Softwareentwickler"
