"""Comprehensive tests for settings, backup/restore, exports, source validation, and tracking."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from yascareer.adapters import parse_arbeitnow_payload, validate_source_connection
from yascareer.app import create_app


def test_settings_persistence_and_validation(tmp_path: Path) -> None:
    db_file = tmp_path / "settings.db"
    with TestClient(create_app(db_file)) as client:
        res = client.get("/api/settings")
        assert res.status_code == 200
        assert res.json()["theme"] == "dark"
        assert res.json()["dir"] == "ltr"

        upd = client.put(
            "/api/settings",
            json={"theme": "light", "dir": "rtl", "default_sync_limit": 40},
        )
        assert upd.status_code == 200
        assert upd.json()["theme"] == "light"
        assert upd.json()["dir"] == "rtl"
        assert upd.json()["default_sync_limit"] == 40

        bad = client.put("/api/settings", json={"theme": "neon"})
        assert bad.status_code == 400

    # Re-open app on same SQLite file to verify persistence
    with TestClient(create_app(db_file)) as client2:
        res2 = client2.get("/api/settings")
        assert res2.status_code == 200
        assert res2.json()["theme"] == "light"
        assert res2.json()["dir"] == "rtl"


def test_backup_restore_sqlite_and_exports(tmp_path: Path) -> None:
    db_file = tmp_path / "backup.db"
    with TestClient(create_app(db_file)) as client:
        # Load synthetic demo via API
        demo_res = client.post("/api/demo/load")
        assert demo_res.status_code == 200
        assert demo_res.json()["inserted"] == 2

        # Draft an application with formula-like notes to test CSV neutralization
        jobs = client.get("/api/jobs").json()
        app_res = client.post(
            "/api/applications",
            json={"job_id": jobs[0]["id"], "notes": "=CMD('calc')"},
        )
        assert app_res.status_code == 200
        app_id = app_res.json()["id"]

        # Update tracking fields
        upd_res = client.put(
            f"/api/applications/{app_id}",
            json={
                "stage": "rejected",
                "follow_up_date": "2026-12-30",
                "response_notes": "Role filled internally",
            },
        )
        assert upd_res.status_code == 200
        assert upd_res.json()["stage"] == "rejected"
        assert upd_res.json()["follow_up_date"] == "2026-12-30"

        # Export CSV and JSON
        jobs_csv = client.get("/api/export/jobs.csv")
        assert jobs_csv.status_code == 200
        assert "Nordlicht Systems GmbH (Demo)" in jobs_csv.text

        apps_csv = client.get("/api/export/applications.csv")
        assert apps_csv.status_code == 200
        assert "'=CMD('calc')" in apps_csv.text

        assert len(client.get("/api/export/jobs.json").json()) == 2
        assert len(client.get("/api/export/applications.json").json()) == 1

        # JSON backup
        backup_json = client.get("/api/backup/json").json()
        assert backup_json["schema_version"] == 2
        assert len(backup_json["jobs"]) == 2
        assert len(backup_json["applications"]) == 1

        # SQLite binary backup
        sqlite_resp = client.get("/api/backup/sqlite")
        assert sqlite_resp.status_code == 200
        assert sqlite_resp.content.startswith(b"SQLite format 3\x00")
        bak_path = tmp_path / "downloaded.db"
        bak_path.write_bytes(sqlite_resp.content)
        bak_conn = sqlite3.connect(str(bak_path))
        count = bak_conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        bak_conn.close()
        assert count == 2

    # Restore into a fresh DB
    db_file2 = tmp_path / "restored.db"
    with TestClient(create_app(db_file2)) as client2:
        assert client2.get("/api/stats").json()["active_jobs"] == 0
        restore_res = client2.post("/api/restore/json", json=backup_json)
        assert restore_res.status_code == 200
        assert restore_res.json()["jobs"] == 2
        assert restore_res.json()["applications"] == 1
        assert client2.get("/api/stats").json()["active_jobs"] == 2

        bad_restore = client2.post("/api/restore/json", json={"schema_version": 99})
        assert bad_restore.status_code == 400


def test_source_policy_toggle_and_interview_update(tmp_path: Path) -> None:
    db_file = tmp_path / "sources.db"
    with TestClient(create_app(db_file)) as client:
        # Blocked domain rejected on source creation
        blocked = client.post(
            "/api/sources",
            json={
                "name": "Bad LinkedIn",
                "adapter_type": "arbeitnow",
                "config": {"url": "https://www.linkedin.com/jobs"},
            },
        )
        assert blocked.status_code == 403

        # Valid manual source + toggle + delete
        created = client.post(
            "/api/sources",
            json={"name": "Manual Notes", "adapter_type": "manual", "config": {}},
        )
        assert created.status_code == 200
        sid = created.json()["id"]

        val = client.post(f"/api/sources/{sid}/validate")
        assert val.status_code == 200
        assert val.json()["ok"] is True

        patched = client.patch(f"/api/sources/{sid}", json={"enabled": False})
        assert patched.status_code == 200
        assert patched.json()["enabled"] is False

        deleted = client.delete(f"/api/sources/{sid}")
        assert deleted.status_code == 200

        # Interview create & update
        client.post("/api/demo/load")
        jobs = client.get("/api/jobs").json()
        app_id = client.post("/api/applications", json={"job_id": jobs[0]["id"]}).json()["id"]
        iv = client.post(
            "/api/interviews",
            json={
                "application_id": app_id,
                "scheduled_for": "2026-12-28T10:00",
                "interview_type": "technical",
                "location_or_link": "https://meet.example.invalid/room",
            },
        )
        assert iv.status_code == 200
        iv_id = iv.json()["id"]
        iv_upd = client.patch(f"/api/interviews/{iv_id}", json={"status": "completed"})
        assert iv_upd.status_code == 200
        assert iv_upd.json()["status"] == "completed"


@pytest.mark.asyncio
async def test_validate_source_connection_graceful_offline() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Network unreachable", request=request)

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        res = await validate_source_connection(
            "arbeitnow",
            {"url": "https://www.arbeitnow.com/api/job-board-api"},
            client=client,
        )
        assert res["ok"] is False
        assert res["status"] == "offline"


@pytest.mark.asyncio
async def test_live_bounded_arbeitnow_sample() -> None:
    """Verify bounded live Arbeitnow public API sample (3 items) if network is reachable."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get("https://www.arbeitnow.com/api/job-board-api")
            resp.raise_for_status()
            jobs = parse_arbeitnow_payload(resp.json(), limit=3)
            assert 1 <= len(jobs) <= 3
            assert all(j.canonical_url.startswith("https://") for j in jobs)
    except httpx.HTTPError as exc:
        pytest.skip(f"Live Arbeitnow feed unreachable in this environment: {exc}")
