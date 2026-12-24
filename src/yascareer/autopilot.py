"""Scheduled local Autopilot (sync -> score -> Auto-Apply prep -> .eml watcher) & Daily Digest."""

from __future__ import annotations

import email
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from yascareer.auto_apply import run_auto_apply
from yascareer.db import utc_now
from yascareer.job_alerts import parse_job_alert
from yascareer.notifications import create_notification
from yascareer.repository import get_or_create_alert_source, record_event, upsert_jobs
from yascareer.source_sync import mark_source_failure, sync_source

AUTOPILOT_SETTINGS_KEY = "autopilot_config"

DEFAULT_AUTOPILOT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "interval_hours": 6,
    "sync_limit": 25,
    "run_auto_apply": True,
    "eml_watch_dir": "",
    "last_run_at": None,
}


def get_autopilot_config(conn: sqlite3.Connection) -> dict[str, Any]:
    cfg = dict(DEFAULT_AUTOPILOT_CONFIG)
    row = conn.execute(
        "SELECT value_json FROM app_settings WHERE key = ?",
        (AUTOPILOT_SETTINGS_KEY,),
    ).fetchone()
    if row is not None:
        try:
            stored = json.loads(row["value_json"])
            if isinstance(stored, dict):
                for k in DEFAULT_AUTOPILOT_CONFIG:
                    if k in stored:
                        cfg[k] = stored[k]
        except ValueError:
            pass
    return cfg


def update_autopilot_config(conn: sqlite3.Connection, updates: dict[str, Any]) -> dict[str, Any]:
    cfg = get_autopilot_config(conn)
    if "enabled" in updates and updates["enabled"] is not None:
        cfg["enabled"] = bool(updates["enabled"])
    if "interval_hours" in updates and updates["interval_hours"] is not None:
        val = int(updates["interval_hours"])
        if not 1 <= val <= 168:
            raise ValueError("interval_hours must be between 1 and 168")
        cfg["interval_hours"] = val
    if "sync_limit" in updates and updates["sync_limit"] is not None:
        val = int(updates["sync_limit"])
        if not 1 <= val <= 100:
            raise ValueError("sync_limit must be between 1 and 100")
        cfg["sync_limit"] = val
    if "run_auto_apply" in updates and updates["run_auto_apply"] is not None:
        cfg["run_auto_apply"] = bool(updates["run_auto_apply"])
    if "eml_watch_dir" in updates and updates["eml_watch_dir"] is not None:
        cfg["eml_watch_dir"] = str(updates["eml_watch_dir"]).strip()

    now = utc_now()
    with conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = excluded.updated_at
            """,
            (AUTOPILOT_SETTINGS_KEY, json.dumps(cfg), now),
        )
        record_event(conn, "autopilot", None, "autopilot_config_updated", "Autopilot updated")
    return cfg


def is_autopilot_due(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    cfg = get_autopilot_config(conn)
    if not cfg.get("enabled"):
        return False
    last_raw = cfg.get("last_run_at")
    if not last_raw:
        return True
    try:
        last_dt = datetime.fromisoformat(str(last_raw).replace("Z", "+00:00"))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    moment = now or datetime.now(timezone.utc)
    return (moment - last_dt) >= timedelta(hours=int(cfg.get("interval_hours") or 6))


def ingest_eml_directory(conn: sqlite3.Connection, watch_dir: str) -> dict[str, int]:
    """Import any .eml job alert files in ``watch_dir`` into the jobs pipeline."""
    path = Path(watch_dir)
    if not watch_dir or not path.exists() or not path.is_dir():
        return {"files_seen": 0, "jobs_imported": 0}
    files_seen = 0
    jobs_imported = 0
    processed_dir = path / ".processed"
    for entry in sorted(path.iterdir()):
        if not entry.is_file() or entry.suffix.lower() != ".eml":
            continue
        files_seen += 1
        try:
            raw = entry.read_bytes()
            msg = email.message_from_bytes(raw)
            subject = str(msg.get("Subject") or "")
            sender = str(msg.get("From") or "")
            body_parts: list[str] = []
            if msg.is_multipart():
                for part in msg.walk():
                    ctype = part.get_content_type()
                    if ctype in ("text/plain", "text/html"):
                        payload = part.get_payload(decode=True)
                        if payload:
                            body_parts.append(
                                payload.decode(
                                    part.get_content_charset() or "utf-8", errors="replace"
                                )
                            )
            else:
                payload = msg.get_payload(decode=True)
                if payload:
                    body_parts.append(
                        payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
                    )
            parsed = parse_job_alert(
                subject=subject,
                sender=sender,
                body="\n".join(body_parts),
            )
            jobs = parsed["jobs"]
            if jobs:
                src_id = get_or_create_alert_source(conn, str(parsed["provider"]))
                upsert_jobs(conn, src_id, jobs)
                jobs_imported += len(jobs)
            processed_dir.mkdir(exist_ok=True)
            os.replace(entry, processed_dir / entry.name)
        except Exception:
            continue
    return {"files_seen": files_seen, "jobs_imported": jobs_imported}


async def run_autopilot_cycle(
    conn: sqlite3.Connection,
    worker: Any,
    *,
    trigger: str = "manual",
    client: httpx.AsyncClient | None = None,
    page_adapter: Any | None = None,
) -> dict[str, Any]:
    """Execute one Autopilot cycle: .eml import -> sync enabled sources -> score -> Auto-Apply."""
    cfg = get_autopilot_config(conn)
    limit = int(cfg.get("sync_limit") or 25)
    eml_stats = ingest_eml_directory(conn, str(cfg.get("eml_watch_dir") or ""))

    sources = conn.execute(
        "SELECT * FROM sources WHERE enabled = 1 AND adapter_type != 'manual' ORDER BY id ASC"
    ).fetchall()
    sources_synced = 0
    jobs_inserted = 0
    for src in sources:
        try:
            res = await sync_source(
                conn,
                src,
                limit=limit,
                client=client,
                page_adapter=page_adapter,
            )
            sources_synced += 1
            jobs_inserted += int(res.get("inserted") or 0)
        except Exception as exc:
            mark_source_failure(conn, int(src["id"]), exc)

    jobs_scored = int(worker._score_all_active())
    auto_apply_run_id: int | None = None
    prepared_apps = 0
    if cfg.get("run_auto_apply"):
        aa_run = run_auto_apply(conn)
        auto_apply_run_id = int(aa_run["id"])
        prepared_apps = int(aa_run.get("prepared_count") or 0)

    now = utc_now()
    summary = (
        f"Synced {sources_synced}/{len(sources)} sources (+{jobs_inserted} new), "
        f"scored {jobs_scored}, .eml imported {eml_stats['jobs_imported']}, "
        f"prepared {prepared_apps} application(s)"
    )
    with conn:
        cur = conn.execute(
            """
            INSERT INTO autopilot_runs (
                trigger, status, sources_synced, jobs_inserted, jobs_scored,
                auto_apply_run_id, eml_imported, summary, created_at
            ) VALUES (?, 'ok', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trigger,
                sources_synced,
                jobs_inserted,
                jobs_scored,
                auto_apply_run_id,
                eml_stats["jobs_imported"],
                summary,
                now,
            ),
        )
        run_id = int(cur.lastrowid)
        cfg["last_run_at"] = now
        conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = excluded.updated_at
            """,
            (AUTOPILOT_SETTINGS_KEY, json.dumps(cfg), now),
        )
        record_event(conn, "autopilot", run_id, "autopilot_completed", summary)

    total_new = jobs_inserted + eml_stats["jobs_imported"]
    if total_new > 0:
        create_notification(
            conn,
            kind="new_jobs",
            title=f"{total_new} new job(s) discovered",
            body=summary,
            entity_type="autopilot",
            entity_id=run_id,
        )
    if prepared_apps > 0 and auto_apply_run_id is not None:
        create_notification(
            conn,
            kind="auto_apply_ready",
            title=f"{prepared_apps} tailored application(s) ready for your review",
            body=(
                f"Auto-Apply Run #{auto_apply_run_id} adjusted CVs and cover letters. "
                "Review and type CONFIRM SEND when ready."
            ),
            entity_type="auto_apply",
            entity_id=auto_apply_run_id,
        )
    return get_autopilot_run(conn, run_id)


def get_autopilot_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM autopilot_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise KeyError(f"Autopilot run {run_id} not found")
    return dict(row)


def list_autopilot_runs(conn: sqlite3.Connection, *, limit: int = 20) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM autopilot_runs ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(r) for r in rows]


def build_daily_digest(conn: sqlite3.Connection, *, hours: int = 24) -> dict[str, Any]:
    """Return a concise digest of new jobs, top matches, and recent Autopilot/Auto-Apply runs."""
    cutoff = (
        datetime.now(timezone.utc) - timedelta(hours=hours)
    ).replace(microsecond=0).isoformat()
    new_jobs = conn.execute(
        """
        SELECT id, title, company, location, country, work_model, score, posted_at, discovered_at
        FROM jobs
        WHERE posting_status = 'active' AND duplicate_of_id IS NULL AND discovered_at >= ?
        ORDER BY COALESCE(score, -1) DESC, discovered_at DESC
        LIMIT 20
        """,
        (cutoff,),
    ).fetchall()
    runs = list_autopilot_runs(conn, limit=3)
    return {
        "window_hours": hours,
        "new_jobs_count": len(new_jobs),
        "top_new_jobs": [dict(r) for r in new_jobs[:8]],
        "recent_runs": runs,
    }
