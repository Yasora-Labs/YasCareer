"""Application workspace, factual tailoring, interview schedule, and confirmation gate."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any

from yascareer.cv_export import build_tailored_application_pack, build_tailored_cover_letter
from yascareer.db import redact_sensitive, utc_now
from yascareer.repository import get_profile, record_event, save_cv_revision

CONFIRMATION_PHRASE = "CONFIRM SEND"
ALLOWED_STAGES = frozenset(
    {
        "draft",
        "ready_for_review",
        "confirmed_sent",
        "interviewing",
        "offer",
        "rejected",
        "withdrawn",
    }
)


class ConfirmationRequiredError(PermissionError):
    """Raised when an external application submit is attempted without explicit confirmation."""


def _job_row_to_dict(job_row: sqlite3.Row) -> dict[str, Any]:
    job = dict(job_row)
    try:
        job["requirements"] = json.loads(job.get("requirements_json") or "[]")
    except ValueError:
        job["requirements"] = []
    try:
        job["languages"] = json.loads(job.get("languages_json") or "[]")
    except ValueError:
        job["languages"] = []
    return job


def build_factual_cv_draft(profile: dict[str, Any], job: dict[str, Any]) -> str:
    """Build a factual CV summary tailored to the job using ONLY profile/CV facts."""
    pack = build_tailored_application_pack(profile, job)
    return pack["tailored_cv"]["tailored_text"]


def build_factual_cover_letter(profile: dict[str, Any], job: dict[str, Any]) -> str:
    """Build a factual cover letter draft adjusted to the job description without inventing."""
    return build_tailored_cover_letter(profile, job)


def create_application(
    conn: sqlite3.Connection,
    job_id: int,
    notes: str = "",
    *,
    stage: str = "draft",
) -> dict[str, Any]:
    if stage not in ("draft", "ready_for_review"):
        raise ValueError("Initial application stage must be 'draft' or 'ready_for_review'")
    job_row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job_row is None:
        raise KeyError(f"Job {job_id} not found")
    profile = get_profile(conn)
    job = _job_row_to_dict(job_row)
    pack = build_tailored_application_pack(profile, job)
    tailored_cv = pack["tailored_cv"]
    cv_draft = tailored_cv["tailored_text"]
    cl_draft = pack["cover_letter"]
    now = utc_now()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO applications (
                job_id, stage, cv_draft, cover_letter_draft, notes,
                confirmation_required, confirmed_by_user, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 1, 0, ?, ?)
            """,
            (job_id, stage, cv_draft, cl_draft, notes, now, now),
        )
        app_id = int(cur.lastrowid)
        record_event(
            conn,
            "application",
            app_id,
            "application_drafted",
            f"Created job-tailored draft for job {job_id}",
        )
    save_cv_revision(
        conn,
        profile_id=int(profile["id"]),
        job_id=job_id,
        application_id=app_id,
        title=f"{job['title']} - {job['company']}"[:160],
        tailored_text=cv_draft,
        sections=tailored_cv["sections"],
        ats_audit=tailored_cv["ats_audit"],
    )
    return get_application(conn, app_id)


def prepare_application_pack(
    conn: sqlite3.Connection,
    job_id: int,
    *,
    notes: str = "",
    stage: str = "ready_for_review",
) -> dict[str, Any]:
    """Adjust CV & cover letter to a job description and save both application and CV revision."""
    job_row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job_row is None:
        raise KeyError(f"Job {job_id} not found")
    profile = get_profile(conn)
    job = _job_row_to_dict(job_row)
    pack = build_tailored_application_pack(profile, job)
    tailored_cv = pack["tailored_cv"]
    cv_draft = tailored_cv["tailored_text"]
    cl_draft = pack["cover_letter"]

    existing = conn.execute(
        "SELECT id, stage FROM applications WHERE job_id = ? ORDER BY id DESC LIMIT 1",
        (job_id,),
    ).fetchone()
    now = utc_now()
    if existing is None:
        with conn:
            cur = conn.execute(
                """
                INSERT INTO applications (
                    job_id, stage, cv_draft, cover_letter_draft, notes,
                    confirmation_required, confirmed_by_user, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 1, 0, ?, ?)
                """,
                (job_id, stage, cv_draft, cl_draft, notes, now, now),
            )
            app_id = int(cur.lastrowid)
            record_event(
                conn,
                "application",
                app_id,
                "application_pack_prepared",
                f"Prepared tailored CV and cover letter for job {job_id}",
            )
    else:
        app_id = int(existing["id"])
        next_stage = existing["stage"]
        if next_stage == "draft" and stage == "ready_for_review":
            next_stage = "ready_for_review"
        with conn:
            conn.execute(
                """
                UPDATE applications
                SET stage = ?, cv_draft = ?, cover_letter_draft = ?,
                    notes = CASE WHEN ? != '' THEN ? ELSE notes END,
                    updated_at = ?
                WHERE id = ?
                """,
                (next_stage, cv_draft, cl_draft, notes, notes, now, app_id),
            )
            record_event(
                conn,
                "application",
                app_id,
                "application_pack_refreshed",
                f"Refreshed tailored CV and cover letter for job {job_id}",
            )

    revision = save_cv_revision(
        conn,
        profile_id=int(profile["id"]),
        job_id=job_id,
        application_id=app_id,
        title=f"{job['title']} - {job['company']}"[:160],
        tailored_text=cv_draft,
        sections=tailored_cv["sections"],
        ats_audit=tailored_cv["ats_audit"],
    )
    return {
        "application": get_application(conn, app_id),
        "cv_revision": revision,
        "ats_audit": tailored_cv["ats_audit"],
    }


def get_application(conn: sqlite3.Connection, app_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT a.*, j.title AS job_title, j.company AS job_company, j.canonical_url AS job_url
        FROM applications a
        JOIN jobs j ON j.id = a.job_id
        WHERE a.id = ?
        """,
        (app_id,),
    ).fetchone()
    if row is None:
        raise KeyError(f"Application {app_id} not found")
    rev_row = conn.execute(
        "SELECT id FROM cv_revisions WHERE application_id = ? OR job_id = ? "
        "ORDER BY (application_id = ?) DESC, id DESC LIMIT 1",
        (app_id, row["job_id"], app_id),
    ).fetchone()
    return {
        "id": row["id"],
        "job_id": row["job_id"],
        "job_title": row["job_title"],
        "job_company": row["job_company"],
        "job_url": row["job_url"],
        "stage": row["stage"],
        "cv_draft": row["cv_draft"],
        "cover_letter_draft": row["cover_letter_draft"],
        "cv_revision_id": int(rev_row["id"]) if rev_row is not None else None,
        "notes": row["notes"],
        "follow_up_date": row["follow_up_date"] if "follow_up_date" in row.keys() else None,
        "response_notes": row["response_notes"] if "response_notes" in row.keys() else "",
        "confirmation_required": bool(row["confirmation_required"]),
        "confirmed_by_user": bool(row["confirmed_by_user"]),
        "confirmation_receipt": row["confirmation_receipt"],
        "confirmed_at": row["confirmed_at"],
        "submitted_at": row["submitted_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_applications(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT a.*, j.title AS job_title, j.company AS job_company, j.canonical_url AS job_url
        FROM applications a
        JOIN jobs j ON j.id = a.job_id
        ORDER BY a.id DESC
        """
    ).fetchall()
    return [get_application(conn, int(r["id"])) for r in rows]


def update_application(
    conn: sqlite3.Connection, app_id: int, updates: dict[str, Any]
) -> dict[str, Any]:
    current = get_application(conn, app_id)
    new_stage = updates.get("stage")
    if new_stage is not None:
        if new_stage not in ALLOWED_STAGES:
            raise ValueError(f"Invalid stage: {new_stage}")
        if new_stage == "confirmed_sent" and not current["confirmed_by_user"]:
            raise ConfirmationRequiredError(
                "Cannot move to confirmed_sent without explicit user confirmation gate."
            )

    mapping: dict[str, Any] = {}
    for field in (
        "stage",
        "cv_draft",
        "cover_letter_draft",
        "notes",
        "follow_up_date",
        "response_notes",
    ):
        if field in updates and updates[field] is not None:
            mapping[field] = updates[field]
    if not mapping:
        return current
    mapping["updated_at"] = utc_now()
    set_clause = ", ".join(f"{k} = ?" for k in mapping)
    with conn:
        conn.execute(
            f"UPDATE applications SET {set_clause} WHERE id = ?",
            list(mapping.values()) + [app_id],
        )
    return get_application(conn, app_id)


def submit_application_with_confirmation(
    conn: sqlite3.Connection,
    app_id: int,
    *,
    confirmed_by_user: bool,
    confirmation_phrase: str,
) -> dict[str, Any]:
    """Hard gate: requires confirmed_by_user=True and exact confirmation phrase."""
    if not confirmed_by_user or confirmation_phrase.strip() != CONFIRMATION_PHRASE:
        raise ConfirmationRequiredError(
            "Explicit user confirmation required "
            f"(confirmed_by_user=true and '{CONFIRMATION_PHRASE}')."
        )
    app_obj = get_application(conn, app_id)
    now = utc_now()
    receipt_raw = f"{app_id}|{app_obj['job_id']}|{now}|{CONFIRMATION_PHRASE}"
    receipt = "rcpt_" + hashlib.sha256(receipt_raw.encode("utf-8")).hexdigest()[:16]
    with conn:
        conn.execute(
            """
            UPDATE applications
            SET stage = 'confirmed_sent', confirmed_by_user = 1,
                confirmation_receipt = ?, confirmed_at = ?, submitted_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (receipt, now, now, now, app_id),
        )
        record_event(
            conn,
            "application",
            app_id,
            "application_confirmed",
            f"User confirmed submission receipt {receipt}",
        )
    return get_application(conn, app_id)


def export_application_markdown(conn: sqlite3.Connection, app_id: int) -> str:
    app_obj = get_application(conn, app_id)
    receipt = app_obj["confirmation_receipt"] or "Pending user confirmation"
    follow_up = app_obj.get("follow_up_date") or "None"
    resp_notes = app_obj.get("response_notes") or "None"
    return (
        f"# Application Pack: {app_obj['job_title']} at {app_obj['job_company']}\n"
        f"- Canonical URL: {app_obj['job_url']}\n"
        f"- Stage: {app_obj['stage']}\n"
        f"- Follow-up Date: {follow_up}\n"
        f"- Response Notes: {resp_notes}\n"
        f"- Confirmation Receipt: {receipt}\n\n"
        f"## Factual CV Draft\n\n{app_obj['cv_draft']}\n\n"
        f"## Cover Letter Draft\n\n{app_obj['cover_letter_draft']}\n"
    )


def classify_manual_email(subject: str, body: str) -> str:
    text = f"{subject} {body}".lower()
    if re.search(r"\b(interview|schedule|calendly|call with|meet with|einladung)\b", text):
        return "interview_invite"
    if re.search(r"\b(unfortunately|regret|not moving forward|absage|declined)\b", text):
        return "rejection"
    if re.search(r"\b(offer|contract|compensation|vertrag)\b", text):
        return "offer"
    return "status_update"


def import_manual_email(
    conn: sqlite3.Connection,
    *,
    application_id: int | None,
    subject: str,
    sender: str,
    body: str,
) -> dict[str, Any]:
    classification = classify_manual_email(subject, body)
    safe_summary = redact_sensitive(f"Manual email ({classification}): {subject}")
    with conn:
        record_event(
            conn,
            "application" if application_id else "email",
            application_id,
            "manual_email_imported",
            safe_summary,
            {"classification": classification, "sender_redacted": redact_sensitive(sender)},
        )
        if application_id is not None:
            stage_map = {
                "interview_invite": "interviewing",
                "rejection": "rejected",
                "offer": "offer",
            }
            if classification in stage_map:
                conn.execute(
                    "UPDATE applications SET stage = ?, updated_at = ? WHERE id = ?",
                    (stage_map[classification], utc_now(), application_id),
                )
    return {"classification": classification, "application_id": application_id}
