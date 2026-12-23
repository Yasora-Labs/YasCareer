"""Cross-source dedupe (direct ATS wins as canonical) and posting expiry."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from _source_fixtures import fx, fxb
from yascareer.adapters import (
    adapter_priority,
    compute_dedupe_key,
    normalize_company,
    normalize_location,
    normalize_title,
    parse_arbeitnow_payload,
)
from yascareer.db import db_session
from yascareer.regional_adapters import parse_feed, parse_lever_payload, parse_personio_xml
from yascareer.repository import expire_stale_jobs, search_jobs, upsert_jobs
from yascareer.source_sync import sync_source


def _source(conn, adapter: str, name: str, config: dict | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO sources (name, adapter_type, config_json, rate_limit_seconds, enabled, "
        "created_at, updated_at) VALUES (?, ?, ?, 0.5, 1, 'x', 'x')",
        (name, adapter, json.dumps(config or {})),
    )
    conn.commit()
    return int(cur.lastrowid)


def _aggregator_copy():
    return parse_arbeitnow_payload(
        {
            "data": [
                {
                    "slug": "acme-python",
                    "company_name": "Acme GmbH",
                    "title": "Senior Python Engineer (m/w/d)",
                    "description": "<p>Remote. English.</p>",
                    "remote": True,
                    "url": "https://www.arbeitnow.com/jobs/acme-python?utm_source=x",
                    "location": "Berlin, Germany",
                    "created_at": 1766134800,
                }
            ]
        }
    )


def _ats_copy():
    return parse_lever_payload(json.loads(fx("lever.json")), {"company": "acme"})[:1]


def test_normalization_collapses_the_noise_between_sources() -> None:
    assert normalize_company("Acme GmbH") == normalize_company("ACME") == "acme"
    assert normalize_company("Müller & Söhne GmbH & Co. KG") == "mueller soehne"
    assert normalize_company("Initech, Inc.") == "initech"
    assert normalize_company("GmbH") == "gmbh"  # never reduce a name to nothing
    assert normalize_title("Senior Python Engineer (m/w/d)") == "senior python engineer"
    assert normalize_title("Senior Python Engineer [f/m/x]") == "senior python engineer"
    assert normalize_title("Senior  Python-Engineer (W/M/D)") == "senior python engineer"
    assert normalize_location("Berlin, Germany") == normalize_location("Berlin") == "berlin"
    assert normalize_location("München (Hybrid)") == normalize_location("Munich, DE") == "muenchen"
    assert normalize_location("Remote - Worldwide") == "remote"
    assert compute_dedupe_key("Acme GmbH", "Python Engineer (m/w/d)", "Berlin, Germany") == (
        compute_dedupe_key("acme", "Python Engineer", "berlin")
    )
    assert compute_dedupe_key("Acme", "Python Engineer", "Berlin") != compute_dedupe_key(
        "Acme", "Rust Engineer", "Berlin"
    )
    assert compute_dedupe_key("Acme", "Python Engineer", "Berlin") != compute_dedupe_key(
        "Acme", "Python Engineer", "Hamburg"
    )


def test_adapter_priority() -> None:
    assert {adapter_priority(a) for a in ("greenhouse", "lever", "personio", "jsonld")} == {2}
    assert {
        adapter_priority(a) for a in ("arbeitnow", "remotive", "feed", "bundesagentur", None)
    } == {1}


def test_same_role_across_aggregator_and_ats_shares_a_key() -> None:
    assert _aggregator_copy()[0].dedupe_key == _ats_copy()[0].dedupe_key


@pytest.mark.parametrize("ats_first", [False, True])
def test_direct_ats_record_is_canonical_in_either_arrival_order(
    tmp_path: Path, ats_first: bool
) -> None:
    with db_session(tmp_path / "x.db") as conn:
        agg_id = _source(conn, "arbeitnow", "agg")
        ats_id = _source(conn, "lever", "ats")
        steps = [(agg_id, _aggregator_copy()), (ats_id, _ats_copy())]
        for source_id, jobs in reversed(steps) if ats_first else steps:
            upsert_jobs(conn, source_id, jobs)

        visible = search_jobs(conn)
        assert len(visible) == 1
        assert visible[0]["source_id"] == ats_id
        assert visible[0]["canonical_url"].startswith("https://jobs.lever.co/acme/")
        everything = search_jobs(conn, include_duplicates=True)
        assert len(everything) == 2
        dup = next(j for j in everything if j["source_id"] == agg_id)
        assert dup["duplicate_of_id"] == visible[0]["id"]


def test_promotion_keeps_user_marks_and_repoints_all_duplicates(tmp_path: Path) -> None:
    with db_session(tmp_path / "x.db") as conn:
        a = _source(conn, "arbeitnow", "agg1")
        b = _source(conn, "remotive", "agg2")
        ats = _source(conn, "personio", "ats", {"company": "acme"})
        upsert_jobs(conn, a, _aggregator_copy())
        second = _aggregator_copy()
        second = [
            type(second[0])(**{**second[0].__dict__, "canonical_url": "https://remotive.com/job/9"})
        ]
        upsert_jobs(conn, b, second)
        first_id = search_jobs(conn)[0]["id"]
        conn.execute("UPDATE jobs SET saved = 1, shortlisted = 1 WHERE id = ?", (first_id,))
        conn.commit()

        personio = parse_personio_xml(fxb("personio.xml"), {"company": "acme"})[:1]
        assert personio[0].dedupe_key == second[0].dedupe_key
        counts = upsert_jobs(conn, ats, personio)
        assert counts == {"inserted": 1, "updated": 0, "duplicates": 1}

        visible = search_jobs(conn)
        assert len(visible) == 1 and visible[0]["source_id"] == ats
        assert visible[0]["saved"] and visible[0]["shortlisted"]
        rows = search_jobs(conn, include_duplicates=True)
        assert len(rows) == 3
        assert {r["duplicate_of_id"] for r in rows if r["id"] != visible[0]["id"]} == {
            visible[0]["id"]
        }


def test_two_aggregators_keep_first_seen_as_canonical(tmp_path: Path) -> None:
    with db_session(tmp_path / "x.db") as conn:
        a = _source(conn, "arbeitnow", "agg1")
        b = _source(conn, "feed", "agg2")
        upsert_jobs(conn, a, _aggregator_copy())
        feed_job = parse_feed(
            b"<rss><channel><item><title>Acme GmbH: Senior Python Engineer</title>"
            b"<region>Berlin</region><link>https://boards.example/acme-py</link></item></channel></rss>",
            {"title_format": "company_colon_title"},
            feed_url="https://boards.example/feed.rss",
        )
        assert feed_job[0].dedupe_key == _aggregator_copy()[0].dedupe_key
        assert upsert_jobs(conn, b, feed_job)["duplicates"] == 1
        assert search_jobs(conn)[0]["source_id"] == a


def test_live_record_replaces_stale_canonical_even_from_aggregator(tmp_path: Path) -> None:
    with db_session(tmp_path / "x.db") as conn:
        a = _source(conn, "arbeitnow", "agg1")
        b = _source(conn, "feed", "agg2")
        upsert_jobs(conn, a, _aggregator_copy())
        conn.execute("UPDATE jobs SET posting_status = 'expired'")
        conn.commit()
        fresh = [
            type(_aggregator_copy()[0])(
                **{**_aggregator_copy()[0].__dict__, "canonical_url": "https://other.example/1"}
            )
        ]
        upsert_jobs(conn, b, fresh)
        visible = search_jobs(conn)
        assert len(visible) == 1 and visible[0]["source_id"] == b


# ------------------------------------------------------------------ expiry


def test_age_based_expiry_moves_active_to_stale_to_expired(tmp_path: Path) -> None:
    from datetime import datetime, timedelta, timezone

    with db_session(tmp_path / "x.db") as conn:
        a = _source(conn, "arbeitnow", "agg")
        jobs = [
            type(_aggregator_copy()[0])(
                **{
                    **_aggregator_copy()[0].__dict__,
                    "canonical_url": f"https://www.arbeitnow.com/jobs/{n}",
                    "title": f"Role {n}",
                    "dedupe_key": compute_dedupe_key("Acme", f"Role {n}", "Berlin"),
                }
            )
            for n in range(3)
        ]
        upsert_jobs(conn, a, jobs)
        now = datetime.now(timezone.utc)
        for n, days in enumerate((1, 20, 45)):
            stamp = (now - timedelta(days=days)).replace(microsecond=0).isoformat()
            conn.execute("UPDATE jobs SET last_seen_at = ? WHERE title = ?", (stamp, f"Role {n}"))
        conn.commit()
        result = expire_stale_jobs(conn)
        assert result == {"stale": 1, "expired": 1}
        status = {j["title"]: j["posting_status"] for j in search_jobs(conn, status="")}
        assert status == {"Role 0": "active", "Role 1": "stale", "Role 2": "expired"}
        assert [j["title"] for j in search_jobs(conn)] == ["Role 0"]  # default view: active only
        # re-listing revives a job
        upsert_jobs(conn, a, [j for j in jobs if j.title == "Role 2"])
        assert {j["title"]: j["posting_status"] for j in search_jobs(conn, status="")}[
            "Role 2"
        ] == "active"


@pytest.mark.asyncio
async def test_direct_ats_listing_expires_withdrawn_roles_but_never_on_empty(
    tmp_path: Path,
) -> None:
    payload = {"value": json.loads(fx("greenhouse.json"))}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload["value"])

    with db_session(tmp_path / "x.db") as conn:
        sid = _source(conn, "greenhouse", "Acme (Greenhouse)", {"board_token": "acme"})

        def row():
            return conn.execute("SELECT * FROM sources WHERE id = ?", (sid,)).fetchone()

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            first = await sync_source(conn, row(), limit=25, client=c)
            assert first["inserted"] == 2 and first["expired"] == 0

            payload["value"] = {"jobs": payload["value"]["jobs"][:1]}  # role 4002 withdrawn
            second = await sync_source(conn, row(), limit=25, client=c)
            assert second["expired"] == 1
            states = {j["external_id"]: j["posting_status"] for j in search_jobs(conn, status="")}
            assert states == {"4001": "active", "4002": "expired"}

            payload["value"] = {"jobs": []}  # an empty answer is not trusted as "all gone"
            third = await sync_source(conn, row(), limit=25, client=c)
            assert third["expired"] == 0
            assert {j["external_id"] for j in search_jobs(conn)} == {"4001"}

            # a truncated listing (more roles than `limit`) never expires the unseen rest
            payload["value"] = json.loads(fx("greenhouse.json"))
            await sync_source(conn, row(), limit=25, client=c)
            truncated = await sync_source(conn, row(), limit=1, client=c)
            assert truncated["fetched"] == 1 and truncated["expired"] == 0
            assert {j["external_id"] for j in search_jobs(conn)} == {"4001", "4002"}
