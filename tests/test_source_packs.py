"""Offline tests: regional/global source packs, polite fetching, conditional requests."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from _source_fixtures import FakePageAdapter, fx, fxb
from yascareer.adapters import (
    BlockedSourceError,
    DomainRateLimiter,
    FeedFormatError,
    RateLimitedError,
    fetch_source_jobs,
    fetch_with_retry,
    resolve_source_url,
    validate_source_connection,
)
from yascareer.app import create_app
from yascareer.db import db_session
from yascareer.presets import PRESETS, list_packs, set_presets_enabled
from yascareer.regional_adapters import (
    parse_bundesagentur_payload,
    parse_feed,
    parse_jsonld_jobs,
    parse_lever_payload,
    parse_personio_xml,
)
from yascareer.repository import search_jobs
from yascareer.source_sync import sync_source


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ------------------------------------------------------------------ Bundesagentur


@pytest.mark.asyncio
async def test_bundesagentur_request_has_public_key_and_filters() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=json.loads(fx("bundesagentur.json")))

    cfg = {"was": "Python", "wo": "Berlin", "umkreis": 25, "homeoffice": True,
           "published_since_days": 7}  # fmt: skip
    async with _client(handler) as c:
        jobs = await fetch_source_jobs("bundesagentur", cfg, limit=10, client=c)

    req = seen[0]
    assert req.url.host == "rest.arbeitsagentur.de"
    assert req.url.path == "/jobboerse/jobsuche-service/pc/v4/jobs"
    assert req.headers["x-api-key"] == "jobboerse-jobsuche"
    q = dict(req.url.params)
    assert q["was"] == "Python" and q["wo"] == "Berlin" and q["umkreis"] == "25"
    assert q["arbeitszeit"] == "ho" and q["veroeffentlichtseit"] == "7" and q["size"] == "10"
    assert len(jobs) == 2  # the entry without refnr is skipped


def test_bundesagentur_parser_normalizes_fields() -> None:
    jobs = parse_bundesagentur_payload(json.loads(fx("bundesagentur.json")), {"homeoffice": True})
    first = jobs[0]
    assert first.company == "Acme GmbH"
    assert first.location == "Berlin, Berlin"
    assert first.country == "DE" and first.languages == ["de"]
    assert first.work_model == "hybrid"  # Homeoffice filter = home office possible
    assert first.canonical_url == "https://www.arbeitsagentur.de/jobsuche/jobdetail/10001-ABC123-S"
    assert first.posted_at == "2026-12-20"
    # without the Homeoffice filter nothing claims remote work
    plain = parse_bundesagentur_payload(json.loads(fx("bundesagentur.json")), {})
    assert plain[1].work_model == "unknown"


def test_bundesagentur_url_validation() -> None:
    assert "arbeitszeit" not in str(resolve_source_url("bundesagentur", {}))
    with pytest.raises(ValueError):
        resolve_source_url("bundesagentur", {"umkreis": 999, "wo": "Berlin"})
    with pytest.raises(ValueError):
        resolve_source_url("bundesagentur", {"published_since_days": "abc"})
    with pytest.raises(FeedFormatError):
        parse_bundesagentur_payload([], {})


# ------------------------------------------------------------------ RSS / Atom


def test_rss_feed_we_work_remotely_convention() -> None:
    jobs = parse_feed(
        fxb("wwr.rss"),
        {"remote_only": True},
        feed_url="https://weworkremotely.com/categories/remote-programming-jobs.rss",
    )
    assert [j.company for j in jobs] == ["Acme", "Globex"]
    assert jobs[0].title == "Senior Python Engineer"
    assert (
        jobs[0].canonical_url
        == "https://weworkremotely.com/remote-jobs/acme-senior-python-engineer"
    )
    assert jobs[0].work_model == "remote" and jobs[0].travel_required == 0
    assert jobs[0].location == "Anywhere in the World" and jobs[0].country == "GLOBAL"
    assert jobs[0].posted_at == "2026-12-21T09:30:00+00:00"
    assert "programming" in jobs[0].requirements


def test_atom_feed_and_xml_safety() -> None:
    jobs = parse_feed(
        fxb("atom_jobs.xml"),
        {"company_name": "Initech"},
        feed_url="https://initech.example/feed.xml",
    )
    assert len(jobs) == 1
    assert jobs[0].canonical_url == "https://initech.example/jobs/data-engineer"
    assert jobs[0].company == "Initech" and jobs[0].work_model == "hybrid"
    assert set(jobs[0].languages) == {"en", "de"}

    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><rss><channel/></rss>'
    with pytest.raises(FeedFormatError):
        parse_feed(bomb, {}, feed_url="https://x.example/f.xml")
    with pytest.raises(FeedFormatError):
        parse_feed(b"<html></html>", {}, feed_url="https://x.example/f.xml")
    with pytest.raises(FeedFormatError):
        parse_feed(b"not xml at all", {}, feed_url="https://x.example/f.xml")


@pytest.mark.asyncio
async def test_feed_conditional_request_etag_and_last_modified() -> None:
    calls: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(dict(request.headers))
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(
            200,
            content=fxb("wwr.rss"),
            headers={"ETag": '"v1"', "Last-Modified": "Mon, 21 Dec 2026 09:30:00 GMT"},
        )

    cfg = {"url": "https://weworkremotely.com/remote-jobs.rss", "remote_only": True}
    state: dict = {"etag": None, "last_modified": None}
    async with _client(handler) as c:
        first = await fetch_source_jobs("feed", cfg, client=c, conditional=state)
        assert len(first) == 2 and state["not_modified"] is False
        assert state["etag"] == '"v1"'
        assert state["last_modified"] == "Mon, 21 Dec 2026 09:30:00 GMT"

        again = await fetch_source_jobs("feed", cfg, client=c, conditional=state)
    assert again == [] and state["not_modified"] is True
    assert "if-none-match" not in calls[0]
    assert calls[1]["if-none-match"] == '"v1"'
    assert calls[1]["if-modified-since"] == "Mon, 21 Dec 2026 09:30:00 GMT"


# ------------------------------------------------------------------ Personio / Lever / Greenhouse


def test_personio_parser_keeps_default_language_url() -> None:
    jobs = parse_personio_xml(fxb("personio.xml"), {"company": "acme", "domain": "de"})
    assert len(jobs) == 2
    first = jobs[0]
    assert first.canonical_url == "https://acme.jobs.personio.de/job/555001"
    assert "language" not in first.canonical_url
    assert first.company == "Acme" and first.location == "Berlin"
    assert "Design backend services" in first.description and "Your profile" in first.description
    assert first.requirements == ["python", "fastapi"] and first.work_model == "remote"
    assert jobs[1].seniority == "junior"
    with pytest.raises(FeedFormatError):
        parse_personio_xml(b"<html/>", {"company": "acme"})


@pytest.mark.asyncio
async def test_personio_feed_follows_redirect_without_forcing_language() -> None:
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(f"{request.url.host}{request.url.path}?{request.url.query.decode()}")
        if request.url.host == "acme.jobs.personio.de":
            return httpx.Response(302, headers={"location": "https://acme.jobs.personio.com/xml"})
        return httpx.Response(200, content=fxb("personio.xml"))

    async with _client(handler) as c:
        jobs = await fetch_source_jobs("personio", {"company": "acme"}, client=c)
    assert hosts == ["acme.jobs.personio.de/xml?", "acme.jobs.personio.com/xml?"]
    assert len(jobs) == 2


def test_personio_and_lever_slug_validation() -> None:
    for bad in ({}, {"company": "a/b"}, {"company": "x.evil.com"}):
        with pytest.raises(ValueError):
            resolve_source_url("personio", bad)
        with pytest.raises(ValueError):
            resolve_source_url("lever", bad)
    with pytest.raises(ValueError):
        resolve_source_url("personio", {"company": "acme", "domain": "evil.com"})
    assert resolve_source_url("personio", {"company": "Acme", "domain": "com"}) == (
        "https://acme.jobs.personio.com/xml"
    )
    assert resolve_source_url("lever", {"company": "acme"}) == (
        "https://api.lever.co/v0/postings/acme?mode=json"
    )
    assert resolve_source_url("lever", {"company": "acme", "region": "eu"}).startswith(
        "https://api.eu.lever.co/"
    )


def test_lever_parser() -> None:
    jobs = parse_lever_payload(json.loads(fx("lever.json")), {"company": "acme"})
    assert len(jobs) == 2
    a, b = jobs
    assert a.company == "Acme" and a.work_model == "remote" and a.country == "DE"
    assert "Requirements: Python SQL" in a.description
    assert a.posted_at == "2025-12-19T09:00:00+00:00"
    assert b.work_model == "onsite" and b.description == "Run the office."
    with pytest.raises(FeedFormatError, match="Document not found"):
        parse_lever_payload({"ok": False, "error": "Document not found"}, {"company": "nope"})


@pytest.mark.asyncio
async def test_lever_and_greenhouse_fetch_use_documented_endpoints() -> None:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        if request.url.host == "api.lever.co":
            return httpx.Response(200, content=fxb("lever.json"))
        return httpx.Response(200, content=fxb("greenhouse.json"))

    async with _client(handler) as c:
        lever = await fetch_source_jobs("lever", {"company": "acme"}, client=c)
        gh = await fetch_source_jobs("greenhouse", {"board_token": "acme"}, client=c)
    assert urls == [
        "https://api.lever.co/v0/postings/acme?mode=json",
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true",
    ]
    assert len(lever) == 2 and len(gh) == 2
    assert gh[0].company == "Acme"  # real company name from the payload, not the board token
    assert gh[0].canonical_url == "https://boards.greenhouse.io/acme/jobs/4001"
    assert gh[0].description == "Remote role. English."
    assert gh[0].posted_at == "2026-12-01T09:00:00-05:00"


# ------------------------------------------------------------------ JSON-LD


def test_jsonld_parser_skips_expired_and_invalid_blocks() -> None:
    jobs = parse_jsonld_jobs(
        fx("careers_jsonld.html"), "https://initech.example/careers", {}, limit=10
    )
    assert [j.title for j in jobs] == ["Backend Engineer", "Support Engineer"]
    be = jobs[0]
    assert be.company == "Initech GmbH" and be.location == "Berlin, DE"
    assert be.work_model == "remote" and be.external_id == "BE-1"
    assert (be.salary_min, be.salary_max, be.salary_currency) == (70000, 90000, "EUR")
    assert be.description == "Python services. Fully remote. English."
    assert jobs[1].location == "Hamburg"


@pytest.mark.asyncio
async def test_jsonld_source_respects_robots_and_uses_page_adapter() -> None:
    robots = {"body": "User-agent: *\nAllow: /\n"}
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        assert request.url.path == "/robots.txt"
        return httpx.Response(200, text=robots["body"])

    page = FakePageAdapter({"https://initech.example/careers": fx("careers_jsonld.html")})
    cfg = {"url": "https://initech.example/careers"}
    async with _client(handler) as c:
        jobs = await fetch_source_jobs("jsonld", cfg, client=c, page_adapter=page)
        assert len(jobs) == 2 and page.fetched == ["https://initech.example/careers"]

        robots["body"] = "User-agent: *\nDisallow: /careers\n"
        with pytest.raises(BlockedSourceError, match="robots.txt"):
            await fetch_source_jobs("jsonld", cfg, client=c, page_adapter=page)
        assert len(page.fetched) == 1  # the page itself is never requested when disallowed
    assert requested == ["/robots.txt", "/robots.txt"]


# ------------------------------------------------------------------ polite fetching / 429


@pytest.mark.asyncio
async def test_429_honours_retry_after_then_succeeds() -> None:
    attempts = {"n": 0}
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        return httpx.Response(200, json={"ok": True})

    async with _client(handler) as c:
        resp = await fetch_with_retry("https://api.example.org/jobs", client=c, sleep=fake_sleep)
    assert resp.json() == {"ok": True} and attempts["n"] == 2 and slept == [3.0]


@pytest.mark.asyncio
async def test_429_backoff_exhausted_raises_clean_error() -> None:
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429)

    async with _client(handler) as c:
        with pytest.raises(RateLimitedError) as err:
            await fetch_with_retry(
                "https://api.example.org/jobs", client=c, rate_limit_seconds=0.5, sleep=fake_sleep
            )
    assert slept == [0.5, 1.0]
    assert "api.example.org is rate limiting requests (HTTP 429)" in str(err.value)


@pytest.mark.asyncio
async def test_long_retry_after_is_not_waited_out() -> None:
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "600"})

    async with _client(handler) as c:
        with pytest.raises(RateLimitedError) as err:
            await fetch_with_retry("https://api.example.org/jobs", client=c, sleep=fake_sleep)
    assert slept == [] and err.value.retry_after == 600.0
    assert "Try again in about 601s" in str(err.value)


@pytest.mark.asyncio
async def test_403_and_404_are_not_retried_and_5xx_is() -> None:
    counts = {"403": 0, "404": 0, "503": 0}

    async def no_sleep(_: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        code = request.url.path.strip("/")
        counts[code] += 1
        return httpx.Response(int(code))

    async with _client(handler) as c:
        for code in ("403", "404", "503"):
            with pytest.raises(httpx.HTTPStatusError):
                await fetch_with_retry(f"https://api.example.org/{code}", client=c, sleep=no_sleep)
    assert counts == {"403": 1, "404": 1, "503": 3}


@pytest.mark.asyncio
async def test_per_domain_rate_limiter_spaces_same_host_only() -> None:
    now = {"t": 100.0}
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        now["t"] += seconds

    limiter = DomainRateLimiter(clock=lambda: now["t"], sleep=fake_sleep)
    await limiter.wait("a.example", 2.0)
    await limiter.wait("b.example", 2.0)  # different host: no delay
    await limiter.wait("a.example", 2.0)  # same host: waits the full interval
    assert slept == [2.0]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    async with _client(handler) as c:
        await fetch_with_retry(
            "https://c.example/x", client=c, limiter=limiter, rate_limit_seconds=4
        )
        await fetch_with_retry(
            "https://c.example/y", client=c, limiter=limiter, rate_limit_seconds=4
        )
    assert slept == [2.0, 4.0]


@pytest.mark.asyncio
async def test_validate_source_reports_429_and_bad_config() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "30"})

    async with _client(handler) as c:
        res = await validate_source_connection("bundesagentur", {"homeoffice": True}, client=c)
    assert res["status"] == "rate_limited" and "Try again in about 31s" in res["message"]
    bad = await validate_source_connection("lever", {"company": "../etc"})
    assert bad["status"] == "invalid"
    blocked = await validate_source_connection("feed", {"url": "https://www.linkedin.com/jobs.rss"})
    assert blocked["status"] == "blocked"


# ------------------------------------------------------------------ presets + API sync


def test_presets_install_toggle_and_match_existing_sources(tmp_path: Path) -> None:
    with db_session(tmp_path / "p.db") as conn:
        packs = {p["key"]: p for p in list_packs(conn)}
        assert set(packs) == {"germany", "uk", "us", "netherlands", "france", "global_remote"}
        germany = {x["key"]: x for x in packs["germany"]["presets"]}
        # the seeded Arbeitnow source already represents its preset
        assert germany["de_arbeitnow"]["installed"] and germany["de_arbeitnow"]["enabled"]
        assert not germany["de_bundesagentur_homeoffice"]["installed"]

        ids = set_presets_enabled(conn, pack="global_remote", enabled=True)
        assert len(ids) == len([p for p in PRESETS if p.pack == "global_remote"])
        assert set_presets_enabled(conn, pack="global_remote", enabled=True) == ids  # idempotent
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (ids[0],)).fetchone()
        assert json.loads(row["config_json"])["preset_key"] in {p.key for p in PRESETS}
        resolve_source_url(row["adapter_type"], json.loads(row["config_json"]))  # policy-valid

        set_presets_enabled(conn, key="global_wwr_all", enabled=False)
        flat = {x["key"]: x for p in list_packs(conn) for x in p["presets"]}
        assert flat["global_wwr_all"]["installed"] and not flat["global_wwr_all"]["enabled"]
        assert flat["global_remotive"]["enabled"]
        with pytest.raises(KeyError):
            set_presets_enabled(conn, key="nope", enabled=True)
        with pytest.raises(ValueError):
            set_presets_enabled(conn, enabled=True)


def test_every_preset_is_policy_valid() -> None:
    for preset in PRESETS:
        assert resolve_source_url(preset.adapter_type, preset.config)


def test_preset_api_and_sync_endpoint_surfaces_errors(tmp_path: Path) -> None:
    mode = {"kind": "ok"}

    def handler(request: httpx.Request) -> httpx.Response:
        if mode["kind"] == "429":
            return httpx.Response(429, headers={"Retry-After": "120"})
        if mode["kind"] == "500":
            return httpx.Response(500)
        return httpx.Response(200, content=fxb("wwr.rss"), headers={"ETag": '"abc"'})

    with TestClient(create_app(tmp_path / "api.db")) as client:
        client.app.state.source_http_client = _client(handler)
        listing = client.get("/api/sources/presets").json()
        assert {p["key"] for p in listing["packs"]} == {
            "germany",
            "uk",
            "us",
            "netherlands",
            "france",
            "global_remote",
        }

        res = client.post(
            "/api/sources/presets/toggle", json={"pack": "global_remote", "enabled": True}
        )
        assert res.status_code == 200
        wwr = next(
            x
            for p in res.json()["packs"]
            for x in p["presets"]
            if x["key"] == "global_wwr_programming"
        )
        assert wwr["enabled"] and wwr["installed"]
        sid = wwr["source_id"]

        ok = client.post(f"/api/sources/{sid}/sync")
        assert ok.status_code == 200
        body = ok.json()
        assert body["fetched"] == 2 and body["inserted"] == 2 and body["not_modified"] is False
        sources = {s["id"]: s for s in client.get("/api/sources").json()}
        assert sources[sid]["last_status"] == "ok"

        mode["kind"] = "429"
        limited = client.post(f"/api/sources/{sid}/sync")
        assert limited.status_code == 429
        assert limited.headers["retry-after"] == "121"
        assert "rate limiting" in limited.json()["detail"]
        assert {s["id"]: s for s in client.get("/api/sources").json()}[sid]["last_status"] == (
            "rate_limited"
        )

        mode["kind"] = "500"
        broken = client.post(f"/api/sources/{sid}/sync")
        assert broken.status_code == 502

        assert (
            client.post(
                "/api/sources/presets/toggle", json={"key": "x", "enabled": True}
            ).status_code
            == 404
        )
        assert client.post("/api/sources/presets/toggle", json={"enabled": True}).status_code == 400
        off = client.post(
            "/api/sources/presets/toggle", json={"key": "global_wwr_programming", "enabled": False}
        )
        assert off.status_code == 200
        jobs = client.get("/api/jobs").json()
        assert {j["company"] for j in jobs} >= {"Acme", "Globex"}


@pytest.mark.asyncio
async def test_sync_source_stores_validators_and_keeps_jobs_alive_on_304(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("if-none-match") == '"v7"':
            return httpx.Response(304)
        return httpx.Response(200, content=fxb("wwr.rss"), headers={"ETag": '"v7"'})

    with db_session(tmp_path / "s.db") as conn:
        conn.execute(
            "INSERT INTO sources (name, adapter_type, config_json, rate_limit_seconds, enabled, "
            "created_at, updated_at) VALUES ('wwr', 'feed', ?, 0.5, 1, 'x', 'x')",
            (
                json.dumps(
                    {"url": "https://weworkremotely.com/remote-jobs.rss", "remote_only": True}
                ),
            ),
        )
        conn.commit()
        sid = conn.execute("SELECT id FROM sources WHERE name = 'wwr'").fetchone()["id"]

        async with _client(handler) as c:
            first = await sync_source(
                conn, conn.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone(), client=c
            )
            assert first["inserted"] == 2 and first["not_modified"] is False
            row = conn.execute("SELECT * FROM sources WHERE id = ?", (sid,)).fetchone()
            assert row["http_etag"] == '"v7"'

            conn.execute("UPDATE jobs SET last_seen_at = '2000-01-01T00:00:00+00:00'")
            conn.commit()
            second = await sync_source(conn, row, client=c)
        assert second["not_modified"] is True and second["fetched"] == 0
        # 304 proved the jobs are still listed: they were touched, not aged out
        assert {j["posting_status"] for j in search_jobs(conn, status="")} == {"active"}
