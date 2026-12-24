"""Persistent settings, JSON/SQLite backup & restore, and CSV/JSON exports."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from pathlib import Path
from typing import Any

from yascareer import ai
from yascareer.browser_adapter import ALLOWED_BROWSER_ENGINES
from yascareer.db import utc_now
from yascareer.repository import record_event

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "dark",
    "dir": "ltr",
    "default_sync_limit": 25,
    "auto_score_on_sync": True,
    "onboarding_dismissed": False,
    "browser_engine": "auto",
    "ai_provider": "none",
    "ai_model": "",
}

_ALLOWED_THEMES = frozenset({"dark", "light"})
_ALLOWED_DIRS = frozenset({"ltr", "rtl"})


def _csv_safe(value: Any) -> str:
    """Neutralize spreadsheet formula injection in CSV cells."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def get_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return persistent application settings merged with defaults."""
    result = dict(DEFAULT_SETTINGS)
    rows = conn.execute("SELECT key, value_json FROM app_settings").fetchall()
    for row in rows:
        key = row["key"]
        if key in DEFAULT_SETTINGS:
            try:
                result[key] = json.loads(row["value_json"])
            except ValueError:
                pass
    return result


def update_settings(conn: sqlite3.Connection, updates: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist application settings in SQLite."""
    now = utc_now()
    validated: dict[str, Any] = {}
    if "theme" in updates and updates["theme"] is not None:
        if updates["theme"] not in _ALLOWED_THEMES:
            raise ValueError("theme must be 'dark' or 'light'")
        validated["theme"] = updates["theme"]
    if "dir" in updates and updates["dir"] is not None:
        if updates["dir"] not in _ALLOWED_DIRS:
            raise ValueError("dir must be 'ltr' or 'rtl'")
        validated["dir"] = updates["dir"]
    if "default_sync_limit" in updates and updates["default_sync_limit"] is not None:
        limit = int(updates["default_sync_limit"])
        if not 1 <= limit <= 100:
            raise ValueError("default_sync_limit must be between 1 and 100")
        validated["default_sync_limit"] = limit
    if "auto_score_on_sync" in updates and updates["auto_score_on_sync"] is not None:
        validated["auto_score_on_sync"] = bool(updates["auto_score_on_sync"])
    if "onboarding_dismissed" in updates and updates["onboarding_dismissed"] is not None:
        validated["onboarding_dismissed"] = bool(updates["onboarding_dismissed"])
    if "browser_engine" in updates and updates["browser_engine"] is not None:
        engine = str(updates["browser_engine"]).strip().lower()
        if engine not in ALLOWED_BROWSER_ENGINES:
            raise ValueError("browser_engine must be 'auto', 'http', or 'obscura'")
        validated["browser_engine"] = engine

    if updates.get("ai_provider") is not None:
        if updates["ai_provider"] not in ai.PROVIDERS:
            raise ValueError("unknown AI provider")
        validated["ai_provider"] = updates["ai_provider"]
    if updates.get("ai_model") is not None:
        model = str(updates["ai_model"]).strip()
        if model and not ai.valid_model(model):
            raise ValueError("that is not a valid model name")
        validated["ai_model"] = model

    if validated:
        with conn:
            for key, value in validated.items():
                conn.execute(
                    """
                    INSERT INTO app_settings (key, value_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value_json = excluded.value_json,
                        updated_at = excluded.updated_at
                    """,
                    (key, json.dumps(value), now),
                )
    return get_settings(conn)


def export_backup_json(conn: sqlite3.Connection) -> dict[str, Any]:
    """Export full local database state as a portable JSON backup."""
    tables = (
        "profiles",
        "search_profiles",
        "sources",
        "jobs",
        "applications",
        "interviews",
        "cv_revisions",
        "auto_apply_runs",
        "auto_apply_items",
        "dismissed_jobs",
        "autopilot_runs",
        "interview_preps",
        "notifications",
        "app_settings",
        "events",
    )
    data: dict[str, Any] = {
        "schema_version": 2,
        "exported_at": utc_now(),
    }
    for table in tables:
        rows = conn.execute(f"SELECT * FROM {table}").fetchall()
        data[table] = [dict(r) for r in rows]
    return data


def _insert_rows(conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    valid_cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    count = 0
    for row in rows:
        filtered = {k: v for k, v in row.items() if k in valid_cols}
        if not filtered:
            continue
        cols = ", ".join(filtered.keys())
        placeholders = ", ".join("?" for _ in filtered)
        conn.execute(
            f"INSERT INTO {table} ({cols}) VALUES ({placeholders})",
            list(filtered.values()),
        )
        count += 1
    return count


def restore_backup_json(conn: sqlite3.Connection, payload: dict[str, Any]) -> dict[str, int]:
    """Validate and restore a JSON backup into SQLite atomically."""
    if not isinstance(payload, dict):
        raise ValueError("Backup payload must be a JSON object.")
    version = payload.get("schema_version")
    if version not in (1, 2):
        raise ValueError(f"Unsupported backup schema_version: {version!r}")
    for required in ("profiles", "sources", "jobs"):
        if not isinstance(payload.get(required), list):
            raise ValueError(f"Backup missing required list '{required}'.")

    delete_order = (
        "events",
        "notifications",
        "interview_preps",
        "autopilot_runs",
        "dismissed_jobs",
        "interviews",
        "auto_apply_items",
        "auto_apply_runs",
        "cv_revisions",
        "applications",
        "queue_jobs",
        "jobs",
        "search_profiles",
        "sources",
        "profiles",
        "app_settings",
    )
    insert_order = (
        "profiles",
        "search_profiles",
        "sources",
        "jobs",
        "applications",
        "cv_revisions",
        "auto_apply_runs",
        "auto_apply_items",
        "dismissed_jobs",
        "autopilot_runs",
        "interview_preps",
        "notifications",
        "interviews",
        "app_settings",
        "events",
    )
    counts: dict[str, int] = {}
    with conn:
        for table in delete_order:
            conn.execute(f"DELETE FROM {table}")
        for table in insert_order:
            rows = payload.get(table) or []
            if not isinstance(rows, list):
                raise ValueError(f"Backup table '{table}' must be a list.")
            counts[table] = _insert_rows(conn, table, rows)
        record_event(
            conn,
            "system",
            None,
            "backup_restored",
            f"Restored backup (jobs={counts.get('jobs', 0)}, apps={counts.get('applications', 0)})",
        )
    return counts


def create_sqlite_backup_file(conn: sqlite3.Connection, dest_path: Path) -> Path:
    """Create a consistent SQLite database backup using sqlite3.Connection.backup()."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_conn = sqlite3.connect(str(dest_path))
    try:
        conn.backup(dest_conn)
    finally:
        dest_conn.close()
    return dest_path


def export_jobs_json(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT j.id, j.title, j.company, j.location, j.country, j.work_model,
               j.canonical_url, j.posting_status, j.score, j.salary_min, j.salary_max,
               j.salary_currency, j.saved, j.shortlisted, j.duplicate_of_id,
               j.posted_at, j.discovered_at, s.name AS source_name
        FROM jobs j
        LEFT JOIN sources s ON s.id = j.source_id
        ORDER BY COALESCE(j.score, -1) DESC, j.id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def export_jobs_csv(conn: sqlite3.Connection) -> str:
    rows = export_jobs_json(conn)
    buf = io.StringIO()
    writer = csv.writer(buf)
    headers = [
        "id",
        "title",
        "company",
        "location",
        "country",
        "work_model",
        "score",
        "posting_status",
        "saved",
        "shortlisted",
        "duplicate_of_id",
        "source_name",
        "canonical_url",
        "posted_at",
        "discovered_at",
    ]
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_csv_safe(row.get(h)) for h in headers])
    return buf.getvalue()


def export_applications_json(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT a.id, a.job_id, j.title AS job_title, j.company AS job_company,
               j.canonical_url AS job_url, a.stage, a.confirmed_by_user,
               a.confirmation_receipt, a.confirmed_at, a.submitted_at,
               a.follow_up_date, a.response_notes, a.notes, a.created_at, a.updated_at
        FROM applications a
        JOIN jobs j ON j.id = a.job_id
        ORDER BY a.id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def export_applications_csv(conn: sqlite3.Connection) -> str:
    rows = export_applications_json(conn)
    buf = io.StringIO()
    writer = csv.writer(buf)
    headers = [
        "id",
        "job_id",
        "job_title",
        "job_company",
        "stage",
        "confirmed_by_user",
        "confirmation_receipt",
        "follow_up_date",
        "response_notes",
        "notes",
        "job_url",
        "created_at",
        "updated_at",
    ]
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_csv_safe(row.get(h)) for h in headers])
    return buf.getvalue()
