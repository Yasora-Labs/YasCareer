"""SQLite repository functions for profiles, jobs, sources, queue, CV revisions, and apps."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from yascareer.adapters import (
    NormalizedJob,
    adapter_priority,
    normalize_country,
    normalize_posted_at,
)
from yascareer.cv_parser import detect_primary_stacks
from yascareer.db import redact_sensitive, utc_now


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def record_event(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: int | None,
    event_type: str,
    message: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO events (entity_type, entity_id, event_type, message, metadata_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            entity_type,
            entity_id,
            event_type,
            redact_sensitive(message),
            json.dumps(metadata or {}),
            utc_now(),
        ),
    )


def get_profile(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM profiles ORDER BY id ASC LIMIT 1").fetchone()
    if row is None:
        raise RuntimeError("Default profile missing")
    keys = row.keys()
    skills = _loads(row["skills_json"], [])
    return {
        "id": row["id"],
        "display_name": row["display_name"],
        "headline": row["headline"],
        "summary": row["summary"],
        "skills": skills,
        "detected_stacks": detect_primary_stacks(skills),
        "languages": _loads(row["languages_json"], []),
        "target_roles": _loads(row["target_roles_json"], []),
        "seniority": row["seniority"],
        "remote_rule": row["remote_rule"],
        "max_travel_percent": row["max_travel_percent"],
        "country": row["country"],
        "salary_min": row["salary_min"],
        "salary_currency": row["salary_currency"],
        "exclusions": _loads(row["exclusions_json"], []),
        "has_cv_text": bool(row["raw_cv_text"]),
        "raw_cv_text": row["raw_cv_text"],
        "cv_sections": _loads(row["cv_sections_json"], {}) if "cv_sections_json" in keys else {},
        "cv_layout_meta": (
            _loads(row["cv_layout_meta_json"], {}) if "cv_layout_meta_json" in keys else {}
        ),
        "updated_at": row["updated_at"],
    }


def update_profile(
    conn: sqlite3.Connection,
    updates: dict[str, Any],
    raw_cv_text: str | None = None,
    cv_sections: dict[str, Any] | None = None,
    cv_layout_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    current = conn.execute("SELECT * FROM profiles ORDER BY id ASC LIMIT 1").fetchone()
    if current is None:
        raise RuntimeError("Default profile missing")
    pid = current["id"]
    mapping: dict[str, Any] = {}
    scalar_fields = (
        "display_name",
        "headline",
        "summary",
        "seniority",
        "remote_rule",
        "max_travel_percent",
        "country",
        "salary_min",
        "salary_currency",
    )
    for field in scalar_fields:
        if field in updates and updates[field] is not None:
            mapping[field] = updates[field]
    json_fields = {
        "skills": "skills_json",
        "languages": "languages_json",
        "target_roles": "target_roles_json",
        "exclusions": "exclusions_json",
    }
    for key, col in json_fields.items():
        if key in updates and updates[key] is not None:
            mapping[col] = json.dumps(updates[key])
    if raw_cv_text is not None:
        mapping["raw_cv_text"] = raw_cv_text
    if cv_sections is not None:
        mapping["cv_sections_json"] = json.dumps(cv_sections)
    if cv_layout_meta is not None:
        mapping["cv_layout_meta_json"] = json.dumps(cv_layout_meta)
    mapping["updated_at"] = utc_now()

    set_clause = ", ".join(f"{col} = ?" for col in mapping)
    values = list(mapping.values()) + [pid]
    with conn:
        conn.execute(f"UPDATE profiles SET {set_clause} WHERE id = ?", values)
        record_event(conn, "profile", pid, "profile_updated", "Candidate profile updated")
    return get_profile(conn)


def save_cv_revision(
    conn: sqlite3.Connection,
    *,
    profile_id: int,
    job_id: int | None,
    title: str,
    tailored_text: str,
    sections: dict[str, Any],
    ats_audit: dict[str, Any],
    application_id: int | None = None,
) -> dict[str, Any]:
    now = utc_now()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO cv_revisions (
                profile_id, job_id, application_id, title, tailored_text,
                sections_json, ats_audit_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                job_id,
                application_id,
                title,
                tailored_text,
                json.dumps(sections),
                json.dumps(ats_audit),
                now,
                now,
            ),
        )
        rev_id = int(cur.lastrowid)
        record_event(conn, "cv_revision", rev_id, "cv_tailored", f"Saved tailored CV: {title}")
    return get_cv_revision(conn, rev_id)


def _row_to_cv_revision(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "profile_id": row["profile_id"],
        "job_id": row["job_id"],
        "application_id": row["application_id"],
        "title": row["title"],
        "tailored_text": row["tailored_text"],
        "sections": _loads(row["sections_json"], {}),
        "ats_audit": _loads(row["ats_audit_json"], {}),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def get_cv_revision(conn: sqlite3.Connection, revision_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM cv_revisions WHERE id = ?", (revision_id,)).fetchone()
    if row is None:
        raise KeyError(f"CV revision {revision_id} not found")
    return _row_to_cv_revision(row)


def update_cv_revision(
    conn: sqlite3.Connection,
    revision_id: int,
    *,
    title: str | None = None,
    tailored_text: str | None = None,
    sections: dict[str, Any] | None = None,
    ats_audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    get_cv_revision(conn, revision_id)
    mapping: dict[str, Any] = {}
    if title is not None:
        mapping["title"] = title.strip()[:160]
    if tailored_text is not None:
        mapping["tailored_text"] = tailored_text
    if sections is not None:
        mapping["sections_json"] = json.dumps(sections)
    if ats_audit is not None:
        mapping["ats_audit_json"] = json.dumps(ats_audit)
    if mapping:
        mapping["updated_at"] = utc_now()
        set_clause = ", ".join(f"{col} = ?" for col in mapping)
        with conn:
            conn.execute(
                f"UPDATE cv_revisions SET {set_clause} WHERE id = ?",
                list(mapping.values()) + [revision_id],
            )
            record_event(
                conn, "cv_revision", revision_id, "cv_revision_updated", "Updated CV revision"
            )
    return get_cv_revision(conn, revision_id)


def delete_cv_revision(conn: sqlite3.Connection, revision_id: int) -> None:
    with conn:
        cur = conn.execute("DELETE FROM cv_revisions WHERE id = ?", (revision_id,))
    if cur.rowcount == 0:
        raise KeyError(f"CV revision {revision_id} not found")


def list_cv_revisions(
    conn: sqlite3.Connection, *, job_id: int | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    if job_id is not None:
        rows = conn.execute(
            "SELECT * FROM cv_revisions WHERE job_id = ? ORDER BY updated_at DESC, id DESC LIMIT ?",
            (job_id, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM cv_revisions ORDER BY updated_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [_row_to_cv_revision(r) for r in rows]


def get_or_create_alert_source(conn: sqlite3.Connection, provider: str) -> int:
    """Ensure a local manual source exists for imported job alerts from ``provider``."""
    label = f"Job Alerts ({provider.title()})"
    row = conn.execute(
        "SELECT id FROM sources WHERE adapter_type = 'manual' AND name = ? LIMIT 1",
        (label,),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    now = utc_now()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO sources (
                name, adapter_type, config_json, rate_limit_seconds,
                enabled, last_run_at, last_status, created_at, updated_at
            ) VALUES (?, 'manual', ?, 1.0, 1, ?, 'ok', ?, ?)
            """,
            (label, json.dumps({"alert_provider": provider}), now, now, now),
        )
        return int(cur.lastrowid)


def list_search_profiles(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM search_profiles ORDER BY id ASC").fetchall()
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "preset_key": r["preset_key"],
            "query": r["query"],
            "country": r["country"],
            "remote_only": bool(r["remote_only"]),
            "no_travel": bool(r["no_travel"]),
            "languages": _loads(r["languages_json"], []),
            "min_salary": r["min_salary"],
            "weights": _loads(r["weights_json"], {}),
            "active": bool(r["active"]),
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]


def upsert_jobs(
    conn: sqlite3.Connection,
    source_id: int | None,
    jobs: list[NormalizedJob],
) -> dict[str, int]:
    """Insert or update jobs, marking cross-source duplicates via dedupe_key."""
    now = utc_now()
    inserted = 0
    updated = 0
    duplicates = 0
    src = (
        conn.execute("SELECT adapter_type FROM sources WHERE id = ?", (source_id,)).fetchone()
        if source_id is not None
        else None
    )
    priority = adapter_priority(src["adapter_type"] if src else None)
    with conn:
        for job in jobs:
            posted_norm = normalize_posted_at(job.posted_at)
            existing_url = conn.execute(
                "SELECT id FROM jobs WHERE canonical_url = ?",
                (job.canonical_url,),
            ).fetchone()
            if existing_url:
                conn.execute(
                    """
                    UPDATE jobs
                    SET title = ?, company = ?, location = ?, country = ?, work_model = ?,
                        travel_required = COALESCE(?, travel_required),
                        languages_json = ?, description = ?, requirements_json = ?,
                        posted_at = COALESCE(?, posted_at),
                        last_seen_at = ?, posting_status = 'active'
                    WHERE id = ?
                    """,
                    (
                        job.title,
                        job.company,
                        job.location,
                        job.country,
                        job.work_model,
                        job.travel_required,
                        json.dumps(job.languages),
                        job.description,
                        json.dumps(job.requirements),
                        posted_norm,
                        now,
                        existing_url["id"],
                    ),
                )
                updated += 1
                continue

            existing = conn.execute(
                "SELECT id, source_priority, posting_status FROM jobs "
                "WHERE dedupe_key = ? AND duplicate_of_id IS NULL ORDER BY id ASC LIMIT 1",
                (job.dedupe_key,),
            ).fetchone()
            replaces_existing = existing is not None and (
                priority > existing["source_priority"] or existing["posting_status"] != "active"
            )
            dup_of = existing["id"] if existing is not None and not replaces_existing else None
            if existing is not None:
                duplicates += 1

            cur = conn.execute(
                """
                INSERT INTO jobs (
                    source_id, external_id, canonical_url, dedupe_key, duplicate_of_id,
                    title, company, location, country, work_model, travel_required,
                    languages_json, seniority, salary_min, salary_max, salary_currency,
                    description, requirements_json, posting_status,
                    discovered_at, last_seen_at, posted_at, source_priority
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active',
                          ?, ?, ?, ?)
                """,
                (
                    source_id,
                    job.external_id,
                    job.canonical_url,
                    job.dedupe_key,
                    dup_of,
                    job.title,
                    job.company,
                    job.location,
                    job.country,
                    job.work_model,
                    job.travel_required,
                    json.dumps(job.languages),
                    job.seniority,
                    job.salary_min,
                    job.salary_max,
                    job.salary_currency,
                    job.description,
                    json.dumps(job.requirements),
                    now,
                    now,
                    posted_norm,
                    priority,
                ),
            )
            if replaces_existing:
                new_id = cur.lastrowid
                flags = conn.execute(
                    "SELECT MAX(saved), MAX(shortlisted) FROM jobs WHERE dedupe_key = ?",
                    (job.dedupe_key,),
                ).fetchone()
                conn.execute(
                    "UPDATE jobs SET duplicate_of_id = ? WHERE dedupe_key = ? AND id != ?",
                    (new_id, job.dedupe_key, new_id),
                )
                conn.execute(
                    "UPDATE jobs SET saved = ?, shortlisted = ? WHERE id = ?",
                    (flags[0] or 0, flags[1] or 0, new_id),
                )
            inserted += 1
    return {"inserted": inserted, "updated": updated, "duplicates": duplicates}


def _cutoff(days: int, now: datetime | None = None) -> str:
    moment = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    return moment.replace(microsecond=0).isoformat()


def expire_stale_jobs(
    conn: sqlite3.Connection,
    *,
    stale_after_days: int = 14,
    expired_after_days: int = 30,
    now: datetime | None = None,
) -> dict[str, int]:
    """Age out jobs no source has re-listed: active -> stale -> expired."""
    with conn:
        expired = conn.execute(
            "UPDATE jobs SET posting_status = 'expired' "
            "WHERE posting_status IN ('active', 'stale') AND last_seen_at < ?",
            (_cutoff(expired_after_days, now),),
        ).rowcount
        stale = conn.execute(
            "UPDATE jobs SET posting_status = 'stale' "
            "WHERE posting_status = 'active' AND last_seen_at < ?",
            (_cutoff(stale_after_days, now),),
        ).rowcount
    return {"stale": stale, "expired": expired}


def expire_missing_jobs(conn: sqlite3.Connection, source_id: int, seen_urls: set[str]) -> int:
    """Expire a source's live jobs that a complete listing no longer contains."""
    rows = conn.execute(
        "SELECT id, canonical_url FROM jobs "
        "WHERE source_id = ? AND posting_status IN ('active', 'stale')",
        (source_id,),
    ).fetchall()
    gone = [r["id"] for r in rows if r["canonical_url"] not in seen_urls]
    with conn:
        for job_id in gone:
            conn.execute("UPDATE jobs SET posting_status = 'expired' WHERE id = ?", (job_id,))
    return len(gone)


def touch_source_jobs(conn: sqlite3.Connection, source_id: int) -> int:
    """Mark a source's live jobs as seen now (used when the server answers 304 Not Modified)."""
    with conn:
        return conn.execute(
            "UPDATE jobs SET last_seen_at = ? WHERE source_id = ? AND posting_status = 'active'",
            (utc_now(), source_id),
        ).rowcount


def _row_to_job(row: sqlite3.Row) -> dict[str, Any]:
    posted_norm = normalize_posted_at(row["posted_at"])
    opened_at = posted_norm or row["discovered_at"]
    return {
        "id": row["id"],
        "source_id": row["source_id"],
        "source_name": row["source_name"] if "source_name" in row.keys() else None,
        "external_id": row["external_id"],
        "canonical_url": row["canonical_url"],
        "dedupe_key": row["dedupe_key"],
        "duplicate_of_id": row["duplicate_of_id"],
        "title": row["title"],
        "company": row["company"],
        "location": row["location"],
        "country": row["country"],
        "work_model": row["work_model"],
        "travel_required": row["travel_required"],
        "languages": _loads(row["languages_json"], []),
        "seniority": row["seniority"],
        "salary_min": row["salary_min"],
        "salary_max": row["salary_max"],
        "salary_currency": row["salary_currency"],
        "description": row["description"],
        "requirements": _loads(row["requirements_json"], []),
        "posting_status": row["posting_status"],
        "discovered_at": row["discovered_at"],
        "last_seen_at": row["last_seen_at"],
        "posted_at": posted_norm or row["posted_at"],
        "opened_at": opened_at,
        "opened_at_source": "posted" if posted_norm else "discovered",
        "score": row["score"],
        "score_breakdown": _loads(row["score_breakdown_json"], None),
        "saved": bool(row["saved"]),
        "shortlisted": bool(row["shortlisted"]),
    }


def search_jobs(
    conn: sqlite3.Connection,
    *,
    query: str = "",
    work_model: str = "",
    country: str = "",
    status: str = "active",
    include_duplicates: bool = False,
    saved_only: bool = False,
    shortlisted_only: bool = False,
    sort: str = "score",
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if status:
        clauses.append("j.posting_status = ?")
        params.append(status)
    if not include_duplicates:
        clauses.append("j.duplicate_of_id IS NULL")
    if work_model:
        clauses.append("j.work_model = ?")
        params.append(work_model)
    norm_country = normalize_country(country)
    if norm_country:
        clauses.append("(UPPER(j.country) = UPPER(?) OR j.country = 'GLOBAL')")
        params.append(norm_country)
    if saved_only:
        clauses.append("j.saved = 1")
    if shortlisted_only:
        clauses.append("j.shortlisted = 1")
    terms = [t for t in query.strip().split() if t]
    for term in terms[:8]:
        like = f"%{term}%"
        clauses.append(
            "(j.title LIKE ? OR j.company LIKE ? OR j.description LIKE ? "
            "OR j.location LIKE ? OR j.requirements_json LIKE ?)"
        )
        params.extend([like, like, like, like, like])

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    if sort == "opened_at":
        order_by = (
            "COALESCE(j.posted_at, j.discovered_at) DESC, "
            "COALESCE(j.score, -1) DESC, j.id DESC"
        )
    else:
        order_by = (
            "COALESCE(j.score, -1) DESC, "
            "COALESCE(j.posted_at, j.discovered_at) DESC, j.id DESC"
        )

    sql = f"""
        SELECT j.*, s.name AS source_name
        FROM jobs j
        LEFT JOIN sources s ON s.id = j.source_id
        {where}
        ORDER BY {order_by}
        LIMIT ? OFFSET ?
    """
    params.extend([limit, offset])
    rows = conn.execute(sql, params).fetchall()
    return [_row_to_job(r) for r in rows]


def get_dashboard_stats(conn: sqlite3.Connection) -> dict[str, int]:
    """Return real SQLite counts for the dashboard. Never fabricated."""
    total_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE duplicate_of_id IS NULL").fetchone()[
        0
    ]
    active_jobs = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE posting_status = 'active' AND duplicate_of_id IS NULL"
    ).fetchone()[0]
    duplicate_jobs = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE duplicate_of_id IS NOT NULL"
    ).fetchone()[0]
    saved_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE saved = 1").fetchone()[0]
    shortlisted_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE shortlisted = 1").fetchone()[0]
    applications_total = conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
    pending_queue = conn.execute(
        "SELECT COUNT(*) FROM queue_jobs WHERE status IN ('pending', 'running')"
    ).fetchone()[0]
    sources_enabled = conn.execute("SELECT COUNT(*) FROM sources WHERE enabled = 1").fetchone()[0]
    return {
        "total_jobs": total_jobs,
        "active_jobs": active_jobs,
        "duplicate_jobs": duplicate_jobs,
        "saved_jobs": saved_jobs,
        "shortlisted_jobs": shortlisted_jobs,
        "applications_total": applications_total,
        "pending_queue": pending_queue,
        "sources_enabled": sources_enabled,
    }


def list_sources(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM sources ORDER BY id ASC").fetchall()
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "adapter_type": r["adapter_type"],
            "config": _loads(r["config_json"], {}),
            "rate_limit_seconds": r["rate_limit_seconds"],
            "enabled": bool(r["enabled"]),
            "last_run_at": r["last_run_at"],
            "last_status": r["last_status"],
            "last_error": r["last_error"],
        }
        for r in rows
    ]
