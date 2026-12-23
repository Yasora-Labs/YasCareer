"""Offline tests for the "Track any company" ATS auto-detector and POST /api/sources/detect."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from _source_fixtures import FakePageAdapter, fx, fxb
from yascareer.adapters import BlockedSourceError
from yascareer.app import create_app
from yascareer.ats_detect import (
    DetectionError,
    detect_ats_source,
    detect_from_html,
    detect_from_url,
)
from yascareer.browser_adapter import BrowserAdapterError


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _ok_handler(request: httpx.Request) -> httpx.Response:
    """Allow-all robots.txt plus canned ATS feeds."""
    host, path = request.url.host, request.url.path
    if path == "/robots.txt":
        return httpx.Response(200, text="User-agent: *\nAllow: /\n")
    if host.endswith(".jobs.personio.de") or host.endswith(".jobs.personio.com"):
        return httpx.Response(200, content=fxb("personio.xml"))
    if host == "boards-api.greenhouse.io":
        return httpx.Response(200, content=fxb("greenhouse.json"))
    if host in ("api.lever.co", "api.eu.lever.co"):
        return httpx.Response(200, content=fxb("lever.json"))
    return httpx.Response(404)


@pytest.mark.parametrize(
    ("url", "adapter", "config"),
    [
        ("https://acme.jobs.personio.de", "personio", {"company": "acme", "domain": "de"}),
        ("https://acme.jobs.personio.com/", "personio", {"company": "acme", "domain": "com"}),
        (
            "https://acme-labs.jobs.personio.de/job/123?language=en&display=en",
            "personio",
            {"company": "acme-labs", "domain": "de"},
        ),
        ("https://boards.greenhouse.io/acme", "greenhouse", {"board_token": "acme"}),
        ("https://job-boards.greenhouse.io/acme/jobs/4001", "greenhouse", {"board_token": "acme"}),
        (
            "https://boards.greenhouse.io/embed/job_board?for=acme",
            "greenhouse",
            {"board_token": "acme"},
        ),
        (
            "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
            "greenhouse",
            {"board_token": "acme"},
        ),
        ("https://jobs.lever.co/acme", "lever", {"company": "acme"}),
        ("https://jobs.lever.co/acme/a1b2c3d4-0000", "lever", {"company": "acme"}),
        ("https://jobs.eu.lever.co/globex", "lever", {"company": "globex", "region": "eu"}),
        ("https://api.lever.co/v0/postings/acme?mode=json", "lever", {"company": "acme"}),
    ],
)
def test_detect_from_url_patterns(url: str, adapter: str, config: dict) -> None:
    hit = detect_from_url(url)
    assert hit is not None
    assert (hit.adapter_type, hit.config) == (adapter, config)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/careers",
        "https://jobs.personio.de/",  # no company sub-domain
        "https://evil.example/boards.greenhouse.io/acme",
        "https://boards.greenhouse.io/",
        "https://boards.greenhouse.io/ac%2Fme",
        "https://jobs.lever.co/",
        "https://notjobs.lever.co.evil.example/acme",
    ],
)
def test_detect_from_url_rejects_lookalikes(url: str) -> None:
    assert detect_from_url(url) is None


def test_detect_from_html_prefers_embedded_ats_over_jsonld() -> None:
    gh = detect_from_html(fx("careers_embed_greenhouse.html"), "https://acme.example/careers")
    assert gh is not None and gh.adapter_type == "greenhouse" and gh.via == "page_link"
    assert gh.config == {"board_token": "acme"}
    lever = detect_from_html(fx("careers_embed_lever.html"), "https://globex.example/jobs")
    assert lever is not None and lever.config == {"company": "globex-eu", "region": "eu"}
    ld = detect_from_html(fx("careers_jsonld.html"), "https://initech.example/careers")
    assert ld is not None and ld.adapter_type == "jsonld" and ld.company == "Initech GmbH"
    assert ld.extra["postings"] == 3
    assert detect_from_html(fx("careers_none.html"), "https://x.example/careers") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("url", "adapter", "name"),
    [
        ("https://acme.jobs.personio.de/?language=en", "personio", "Acme (Personio)"),
        ("https://boards.greenhouse.io/acme", "greenhouse", "Acme (Greenhouse)"),
        ("https://jobs.lever.co/acme", "lever", "Acme (Lever)"),
    ],
)
async def test_detect_known_ats_validates_feed_without_loading_page(
    url: str, adapter: str, name: str
) -> None:
    page = FakePageAdapter({})
    async with _client(_ok_handler) as c:
        res = await detect_ats_source(url, client=c, page_adapter=page)
    assert res["detected"] and res["adapter_type"] == adapter and res["name"] == name
    assert res["validation"]["ok"] and res["via"] == "url"
    assert page.fetched == []  # no page scraping needed for a known ATS host


@pytest.mark.asyncio
async def test_detect_unreachable_feed_is_reported_not_raised() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    async with _client(handler) as c:
        res = await detect_ats_source("https://ghost.jobs.personio.de", client=c)
    assert res["detected"] is True
    assert res["validation"] == {
        "ok": False,
        "status": "error",
        "message": "Source returned HTTP 404.",
    }


@pytest.mark.asyncio
async def test_detect_custom_domain_finds_embedded_ats_via_page_adapter() -> None:
    page = FakePageAdapter({"https://acme.example/careers": fx("careers_embed_greenhouse.html")})
    async with _client(_ok_handler) as c:
        res = await detect_ats_source("https://acme.example/careers/", client=c, page_adapter=page)
    assert res["adapter_type"] == "greenhouse" and res["via"] == "page_link"
    assert res["config"] == {"board_token": "acme"} and res["validation"]["ok"]
    assert page.fetched == ["https://acme.example/careers"]


@pytest.mark.asyncio
async def test_detect_jsonld_fallback_and_nothing_found() -> None:
    page = FakePageAdapter(
        {
            "https://initech.example/careers": fx("careers_jsonld.html"),
            "https://plain.example/jobs": fx("careers_none.html"),
        }
    )
    async with _client(_ok_handler) as c:
        ld = await detect_ats_source("https://initech.example/careers", client=c, page_adapter=page)
        none = await detect_ats_source("https://plain.example/jobs", client=c, page_adapter=page)
    assert ld["adapter_type"] == "jsonld" and ld["name"] == "Initech GmbH (Careers page)"
    assert ld["config"] == {"url": "https://initech.example/careers"}
    assert ld["validation"]["ok"] and "3 JobPosting" in ld["validation"]["message"]
    assert none["detected"] is False and "No supported public feed" in none["message"]


@pytest.mark.asyncio
async def test_detect_respects_robots_txt_and_never_loads_disallowed_page() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/robots.txt"
        return httpx.Response(200, text="User-agent: *\nDisallow: /\n")

    page = FakePageAdapter({"https://closed.example/careers": "<html></html>"})
    async with _client(handler) as c:
        with pytest.raises(BlockedSourceError, match="robots.txt"):
            await detect_ats_source("https://closed.example/careers", client=c, page_adapter=page)
    assert page.fetched == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "expect_allowed"),
    [(404, True), (403, True), (500, False), (429, False)],
)
async def test_robots_status_semantics(status: int, expect_allowed: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    page = FakePageAdapter({"https://acme.example/careers": fx("careers_embed_greenhouse.html")})
    async with _client(handler) as c:
        if expect_allowed:
            # missing/forbidden robots.txt (4xx) means "no rules"; the feed is then validated
            await detect_ats_source("https://acme.example/careers", client=c, page_adapter=page)
        else:
            with pytest.raises(BlockedSourceError):
                await detect_ats_source("https://acme.example/careers", client=c, page_adapter=page)


@pytest.mark.asyncio
async def test_detect_input_validation_and_errors() -> None:
    for bad in ("", "ftp://acme.example/jobs", "acme.example/careers"):
        with pytest.raises(ValueError):
            await detect_ats_source(bad)
    for blocked in (
        "https://www.linkedin.com/company/acme/jobs",
        "https://www.indeed.com/cmp/acme",
        "http://127.0.0.1:8000/careers",
        "http://169.254.169.254/latest",
    ):
        with pytest.raises(BlockedSourceError):
            await detect_ats_source(blocked)

    class Broken:
        async def fetch_page(self, url: str, *, timeout_s: float = 15.0):
            raise BrowserAdapterError("boom")

    async with _client(_ok_handler) as c:
        with pytest.raises(DetectionError, match="Could not load"):
            await detect_ats_source("https://acme.example/careers", client=c, page_adapter=Broken())


# ------------------------------------------------------------------ API endpoint


def test_detect_endpoint_adds_validates_and_syncs_a_company(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "d.db")) as client:
        client.app.state.source_http_client = _client(_ok_handler)
        client.app.state.page_adapter = FakePageAdapter({})

        preview = client.post("/api/sources/detect", json={"url": "https://acme.jobs.personio.de"})
        assert preview.status_code == 200
        body = preview.json()
        assert body["detected"] and body["added"] is False and body["source_id"] is None
        assert body["validation"]["ok"]
        assert (
            len([s for s in client.get("/api/sources").json() if s["adapter_type"] == "personio"])
            == 0
        )

        added = client.post(
            "/api/sources/detect", json={"url": "https://acme.jobs.personio.de/xml", "add": True}
        ).json()
        assert added["added"] is True and added["source_id"]
        src = next(s for s in client.get("/api/sources").json() if s["id"] == added["source_id"])
        assert src["adapter_type"] == "personio" and src["config"] == {
            "company": "acme",
            "domain": "de",
        }
        assert src["enabled"] is True and src["name"] == "Acme (Personio)"

        again = client.post(
            "/api/sources/detect", json={"url": "https://acme.jobs.personio.de", "add": True}
        ).json()
        assert again["added"] is False and again["source_id"] == added["source_id"]
        assert "already tracked" in again["message"]

        # detected sources flow through the normal validate + sync endpoints
        sid = added["source_id"]
        assert client.post(f"/api/sources/{sid}/validate").json()["ok"] is True
        synced = client.post(f"/api/sources/{sid}/sync")
        assert synced.status_code == 200 and synced.json()["inserted"] == 2
        job = next(j for j in client.get("/api/jobs").json() if j["external_id"] == "555001")
        assert job["company"] == "Acme" and job["source_name"] == "Acme (Personio)"


def test_detect_endpoint_error_mapping_and_unvalidated_not_added(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /secret\n")
        return httpx.Response(404)

    with TestClient(create_app(tmp_path / "e.db")) as client:
        client.app.state.source_http_client = _client(handler)
        client.app.state.page_adapter = FakePageAdapter({})
        post = client.post
        assert post("/api/sources/detect", json={"url": "nonsense"}).status_code == 400
        assert (
            post("/api/sources/detect", json={"url": "https://www.linkedin.com/jobs"}).status_code
            == 403
        )
        assert (
            post("/api/sources/detect", json={"url": "https://x.example/secret"}).status_code == 403
        )

        nope = post(
            "/api/sources/detect", json={"url": "https://ghost.jobs.personio.de", "add": True}
        )
        assert nope.status_code == 200
        assert nope.json()["added"] is False and "Not added" in nope.json()["message"]
        assert [
            s for s in client.get("/api/sources").json() if s["adapter_type"] == "personio"
        ] == []

        client.app.state.page_adapter = FakePageAdapter(
            {"https://x.example/careers": fx("careers_none.html")}
        )
        miss = post(
            "/api/sources/detect", json={"url": "https://x.example/careers", "add": True}
        ).json()
        assert miss["detected"] is False and miss["added"] is False


def test_new_adapter_types_are_creatable_and_policy_checked(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "c.db")) as client:
        ok = client.post(
            "/api/sources",
            json={"name": "Lever Acme", "adapter_type": "lever", "config": {"company": "acme"}},
        )
        assert ok.status_code == 200
        bad = client.post(
            "/api/sources",
            json={"name": "Bad", "adapter_type": "lever", "config": {"company": "../x"}},
        )
        assert bad.status_code == 400
        blocked = client.post(
            "/api/sources",
            json={
                "name": "LI",
                "adapter_type": "feed",
                "config": {"url": "https://www.linkedin.com/jobs.rss"},
            },
        )
        assert blocked.status_code == 403
        internal = client.post(
            "/api/sources",
            json={"name": "x", "adapter_type": "jsonld", "config": {"url": "http://127.0.0.1/x"}},
        )
        assert internal.status_code == 403
