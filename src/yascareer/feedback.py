"""Dismiss / company-blocklist feedback loop for precision job discovery."""

from __future__ import annotations

import sqlite3
from typing import Any

from yascareer.adapters import normalize_company
from yascareer.db import utc_now
from yascareer.repository import record_event


def dismiss_job(
    conn: sqlite3.Connection,
    job_id: int,
    *,
    reason: str = "dismissed",
    block_company: bool = False,
) -> dict[str, Any]:
    """Dismiss a job and optionally block its company from future active discovery."""
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise KeyError(f"Job {job_id} not found")
    company_norm = normalize_company(str(row["company"] or ""))
    dedupe_key = str(row["dedupe_key"] or "")
    now = utc_now()
    with conn:
        conn.execute(
            """
            INSERT INTO dismissed_jobs (
                job_id, dedupe_key, company_norm, reason, block_company, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                dedupe_key,
                company_norm,
                reason.strip()[:120] or "dismissed",
                1 if block_company else 0,
                now,
            ),
        )
        conn.execute(
            "UPDATE jobs SET posting_status = 'dismissed' "
            "WHERE id = ? OR (dedupe_key != '' AND dedupe_key = ?)",
            (job_id, dedupe_key),
        )
        if block_company and company_norm:
            active_rows = conn.execute(
                "SELECT id, company FROM jobs WHERE posting_status = 'active'"
            ).fetchall()
            to_dismiss = [
                (int(r["id"]),)
                for r in active_rows
                if normalize_company(str(r["company"] or "")) == company_norm
            ]
            if to_dismiss:
                conn.executemany(
                    "UPDATE jobs SET posting_status = 'dismissed' WHERE id = ?",
                    to_dismiss,
                )
        record_event(
            conn,
            "job",
            job_id,
            "job_dismissed",
            f"Dismissed job {job_id} ({reason}, block_company={block_company})",
        )
    return {
        "job_id": job_id,
        "company_norm": company_norm,
        "reason": reason,
        "block_company": bool(block_company),
        "status": "dismissed",
    }


def list_blocked_companies(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT company_norm, reason, COUNT(*) AS dismissals, MAX(created_at) AS last_dismissed_at
        FROM dismissed_jobs
        WHERE block_company = 1 AND company_norm != ''
        GROUP BY company_norm
        ORDER BY last_dismissed_at DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def unblock_company(conn: sqlite3.Connection, company_norm: str) -> dict[str, Any]:
    norm = normalize_company(company_norm)
    with conn:
        cur = conn.execute(
            "UPDATE dismissed_jobs SET block_company = 0 WHERE company_norm = ?",
            (norm,),
        )
    return {"company_norm": norm, "updated": cur.rowcount}


def is_company_blocked(conn: sqlite3.Connection, company: str) -> bool:
    norm = normalize_company(company)
    if not norm:
        return False
    row = conn.execute(
        "SELECT 1 FROM dismissed_jobs WHERE block_company = 1 AND company_norm = ? LIMIT 1",
        (norm,),
    ).fetchone()
    return row is not None
