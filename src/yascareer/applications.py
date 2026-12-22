"""Application workspace, factual drafting, interview schedule, and confirmation gate."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from typing import Any

from yascareer.db import redact_sensitive, utc_now
from yascareer.repository import get_profile, record_event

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


def build_factual_cv_draft(profile: dict[str, Any], job: dict[str, Any]) -> str:
    """Build a factual CV summary tailored to the job using ONLY profile facts."""
    skills = profile.get("skills") or []
    langs = profile.get("languages") or []
    roles = profile.get("target_roles") or []
    lines = [
        f"# {profile.get('display_name') or 'Candidate'}",
        profile.get("headline") or "",
        "",
        f"Target Role: {job.get('title')} at {job.get('company')}",
        f"Work Model Preference: {profile.get('remote_rule')} | Country: {profile.get('country')}",
        "",
        "## Verified Skills",
        ", ".join(skills) if skills else "None listed in profile",
        "",
        "## Languages",
        ", ".join(langs) if langs else "None listed in profile",
        "",
        "## Target Roles",
        ", ".join(roles) if roles else "None listed in profile",
    ]
    return "\n".join(line for line in lines if line is not None).strip()


def build_factual_cover_letter(profile: dict[str, Any], job: dict[str, Any]) -> str:
    """Build a factual cover letter draft without inventing any experience or claims."""
    name = profile.get("display_name") or "Candidate"
    skills = profile.get("skills") or []
    langs = profile.get("languages") or []
    matched = []
    desc_lower = str(job.get("description") or "").lower()
    for sk in skills:
        if sk.lower() in desc_lower:
            matched.append(sk)
    highlighted = matched or skills[:5]
    skills_phrase = ", ".join(highlighted) if highlighted else "the skills listed in my profile"
    lang_phrase = ", ".join(langs) if langs else "English"

    return (
        f"Dear Hiring Team at {job.get('company')},\n\n"
        f"I am writing to express my interest in the {job.get('title')} position.\n"
        f"My documented background includes {skills_phrase}, with working proficiency in "
        f"{lang_phrase}.\n\n"
        f"I would welcome the opportunity to discuss how my factual experience aligns with "
        f"your team's requirements.\n\n"
        f"Sincerely,\n{name}"
    )


def create_application(
    conn: sqlite3.Connection, job_id: int, notes: str = ""
) -> dict[str, Any]:
    job_row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job_row is None:
        raise KeyError(f"Job {job_id} not found")
    profile = get_profile(conn)
    job = dict(job_row)
    cv_draft = build_factual_cv_draft(profile, job)
    cl_draft = build_factual_cover_letter(profile, job)
    now = utc_now()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO applications (
                job_id, stage, cv_draft, cover_letter_draft, notes,
                confirmation_required, confirmed_by_user, created_at, updated_at
            ) VALUES (?, 'draft', ?, ?, ?, 1, 0, ?, ?)
            """,
            (job_id, cv_draft, cl_draft, notes, now, now),
        )
        app_id = int(cur.lastrowid)
        record_event(
            conn,
            "application",
            app_id,
            "application_drafted",
            f"Created local draft for job {job_id}",
        )
    return get_application(conn, app_id)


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
    return {
        "id": row["id"],
        "job_id": row["job_id"],
        "job_title": row["job_title"],
        "job_company": row["job_company"],
        "job_url": row["job_url"],
        "stage": row["stage"],
        "cv_draft": row["cv_draft"],
        "cover_letter_draft": row["cover_letter_draft"],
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
