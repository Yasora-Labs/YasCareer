"""Assisted Auto-Apply Mode: policy-gated batch CV/cover-letter preparation & confirmation."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from yascareer.applications import (
    CONFIRMATION_PHRASE,
    ConfirmationRequiredError,
    prepare_application_pack,
    submit_application_with_confirmation,
)
from yascareer.db import utc_now
from yascareer.repository import get_profile, record_event, search_jobs
from yascareer.scoring import score_job

AUTO_APPLY_SETTINGS_KEY = "auto_apply_config"

DEFAULT_AUTO_APPLY_CONFIG: dict[str, Any] = {
    "enabled": False,
    "min_match_score": 70.0,
    "min_skill_match_percent": 60.0,
    "max_applications_per_run": 10,
    "require_work_model_match": True,
    "require_language_match": True,
    "require_location_match": True,
    "exclude_keywords": [],
    "auto_prepare_tailored_docs": True,
    "require_final_confirmation": True,
}


def get_auto_apply_config(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return persistent Auto-Apply policy merged with safe defaults."""
    cfg = dict(DEFAULT_AUTO_APPLY_CONFIG)
    row = conn.execute(
        "SELECT value_json FROM app_settings WHERE key = ?",
        (AUTO_APPLY_SETTINGS_KEY,),
    ).fetchone()
    if row is not None:
        try:
            stored = json.loads(row["value_json"])
            if isinstance(stored, dict):
                for key in DEFAULT_AUTO_APPLY_CONFIG:
                    if key in stored:
                        cfg[key] = stored[key]
        except ValueError:
            pass
    return cfg


def update_auto_apply_config(conn: sqlite3.Connection, updates: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist Auto-Apply policy settings in SQLite."""
    cfg = get_auto_apply_config(conn)
    if "enabled" in updates and updates["enabled"] is not None:
        cfg["enabled"] = bool(updates["enabled"])
    if "min_match_score" in updates and updates["min_match_score"] is not None:
        val = float(updates["min_match_score"])
        if not 0.0 <= val <= 100.0:
            raise ValueError("min_match_score must be between 0 and 100")
        cfg["min_match_score"] = round(val, 1)
    if "min_skill_match_percent" in updates and updates["min_skill_match_percent"] is not None:
        val = float(updates["min_skill_match_percent"])
        if not 0.0 <= val <= 100.0:
            raise ValueError("min_skill_match_percent must be between 0 and 100")
        cfg["min_skill_match_percent"] = round(val, 1)
    if "max_applications_per_run" in updates and updates["max_applications_per_run"] is not None:
        val = int(updates["max_applications_per_run"])
        if not 1 <= val <= 50:
            raise ValueError("max_applications_per_run must be between 1 and 50")
        cfg["max_applications_per_run"] = val
    for bool_key in (
        "require_work_model_match",
        "require_language_match",
        "require_location_match",
        "auto_prepare_tailored_docs",
    ):
        if bool_key in updates and updates[bool_key] is not None:
            cfg[bool_key] = bool(updates[bool_key])
    if "exclude_keywords" in updates and updates["exclude_keywords"] is not None:
        cfg["exclude_keywords"] = [
            str(x).strip().lower() for x in updates["exclude_keywords"] if str(x).strip()
        ]
    # Hard safety invariant: final confirmation gate is always enforced before confirmed_sent.
    cfg["require_final_confirmation"] = True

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
            (AUTO_APPLY_SETTINGS_KEY, json.dumps(cfg), now),
        )
        record_event(conn, "auto_apply", None, "auto_apply_config_updated", "Auto-Apply updated")
    return cfg


def evaluate_job_for_auto_apply(
    job: dict[str, Any],
    profile: dict[str, Any],
    config: dict[str, Any],
    *,
    applied_job_ids: set[int],
) -> dict[str, Any]:
    """Deterministically evaluate whether a single job qualifies for Auto-Apply preparation."""
    job_id = int(job["id"])
    scored = score_job(job, profile)
    match_score = float(scored["score"])
    skill_pct = float(scored["skill_match_percent"])
    reasons: list[str] = []

    if job_id in applied_job_ids:
        reasons.append("Already has an application draft or submission")
    if match_score < float(config["min_match_score"]):
        reasons.append(
            f"Match score {match_score}% is below minimum {config['min_match_score']}%"
        )
    if skill_pct < float(config["min_skill_match_percent"]):
        reasons.append(
            f"Skill match {skill_pct}% is below minimum {config['min_skill_match_percent']}%"
        )
    if config.get("require_work_model_match") and scored["work_status"] == "rejected":
        reasons.append("Work model or travel requirement rejected by profile rules")
    if config.get("require_language_match") and scored["breakdown"]["language"] == 0.0:
        reasons.append("Language mismatch with profile")
    if config.get("require_location_match") and scored["breakdown"]["location"] < 50.0:
        reasons.append("Location/country differs from profile")
    if scored.get("exclusion_hits"):
        reasons.append(f"Profile exclusions matched: {', '.join(scored['exclusion_hits'])}")

    extra_excl = [
        str(x).strip().lower() for x in (config.get("exclude_keywords") or []) if str(x).strip()
    ]
    if extra_excl:
        blob = f"{job.get('title') or ''} {job.get('description') or ''}".lower()
        hits = [kw for kw in extra_excl if re.search(rf"\b{re.escape(kw)}\b", blob)]
        if hits:
            reasons.append(f"Auto-Apply excluded terms matched: {', '.join(hits)}")

    return {
        "job_id": job_id,
        "title": job.get("title") or "",
        "company": job.get("company") or "",
        "location": job.get("location") or "",
        "work_model": job.get("work_model") or "unknown",
        "opened_at": job.get("opened_at") or job.get("posted_at") or job.get("discovered_at"),
        "canonical_url": job.get("canonical_url") or "",
        "eligible": len(reasons) == 0,
        "match_score": match_score,
        "skill_match_percent": skill_pct,
        "matched_skills": scored["matched_skills"],
        "missing_skills": scored["missing_skills"],
        "reasons": reasons,
    }


def _merge_config(conn: sqlite3.Connection, override: dict[str, Any] | None) -> dict[str, Any]:
    cfg = get_auto_apply_config(conn)
    if override:
        for k, v in override.items():
            if (
                k in DEFAULT_AUTO_APPLY_CONFIG
                and v is not None
                and k != "require_final_confirmation"
            ):
                cfg[k] = v
    cfg["require_final_confirmation"] = True
    return cfg


def preview_auto_apply(
    conn: sqlite3.Connection, *, config_override: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Dry-run Auto-Apply: classify active jobs into eligible vs skipped with exact reasons."""
    cfg = _merge_config(conn, config_override)
    profile = get_profile(conn)
    jobs = search_jobs(conn, status="active", limit=200)
    applied_rows = conn.execute("SELECT DISTINCT job_id FROM applications").fetchall()
    applied_ids = {int(r["job_id"]) for r in applied_rows}
    evaluated = [
        evaluate_job_for_auto_apply(job, profile, cfg, applied_job_ids=applied_ids)
        for job in jobs
    ]
    eligible = sorted(
        [e for e in evaluated if e["eligible"]],
        key=lambda x: (x["match_score"], x["skill_match_percent"]),
        reverse=True,
    )
    skipped = [e for e in evaluated if not e["eligible"]]
    limit = int(cfg["max_applications_per_run"])
    return {
        "config": cfg,
        "evaluated_count": len(evaluated),
        "eligible_count": len(eligible),
        "will_prepare_count": min(len(eligible), limit),
        "skipped_count": len(skipped),
        "eligible": eligible[:limit],
        "skipped": skipped,
    }


def run_auto_apply(
    conn: sqlite3.Connection, *, config_override: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Run Auto-Apply batch: prepare and save tailored CV + cover letter for qualifying jobs.

    Prepared applications enter ``ready_for_review`` and remain gated behind explicit
    ``CONFIRM SEND`` batch confirmation so nothing is ever marked sent silently.
    """
    preview = preview_auto_apply(conn, config_override=config_override)
    cfg = preview["config"]
    now = utc_now()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO auto_apply_runs (
                mode, status, config_json, evaluated_count, eligible_count,
                prepared_count, confirmed_count, skipped_count, created_at, updated_at
            ) VALUES ('assisted', 'prepared', ?, ?, ?, 0, 0, ?, ?, ?)
            """,
            (
                json.dumps(cfg),
                preview["evaluated_count"],
                preview["eligible_count"],
                preview["skipped_count"],
                now,
                now,
            ),
        )
        run_id = int(cur.lastrowid)

    prepared_count = 0
    for item in preview["eligible"]:
        pack = prepare_application_pack(
            conn,
            int(item["job_id"]),
            notes=(
                f"Auto-Apply run #{run_id} "
                f"(Match {item['match_score']}%, Skills {item['skill_match_percent']}%)"
            ),
            stage="ready_for_review",
        )
        app_obj = pack["application"]
        rev_obj = pack["cv_revision"]
        with conn:
            conn.execute(
                """
                INSERT INTO auto_apply_items (
                    run_id, job_id, application_id, cv_revision_id, status,
                    match_score, skill_match_percent, reason, apply_url, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'prepared', ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    int(item["job_id"]),
                    int(app_obj["id"]),
                    int(rev_obj["id"]),
                    float(item["match_score"]),
                    float(item["skill_match_percent"]),
                    "Prepared tailored CV and cover letter; awaiting CONFIRM SEND",
                    str(item["canonical_url"]),
                    now,
                    now,
                ),
            )
        prepared_count += 1

    for skipped in preview["skipped"][:50]:
        with conn:
            conn.execute(
                """
                INSERT INTO auto_apply_items (
                    run_id, job_id, application_id, cv_revision_id, status,
                    match_score, skill_match_percent, reason, apply_url, created_at, updated_at
                ) VALUES (?, ?, NULL, NULL, 'skipped', ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    int(skipped["job_id"]),
                    float(skipped["match_score"]),
                    float(skipped["skill_match_percent"]),
                    "; ".join(skipped["reasons"]),
                    str(skipped["canonical_url"]),
                    now,
                    now,
                ),
            )

    with conn:
        conn.execute(
            "UPDATE auto_apply_runs SET prepared_count = ?, updated_at = ? WHERE id = ?",
            (prepared_count, utc_now(), run_id),
        )
        record_event(
            conn,
            "auto_apply",
            run_id,
            "auto_apply_run_prepared",
            f"Auto-Apply run #{run_id} prepared {prepared_count} tailored application(s)",
        )
    return get_auto_apply_run(conn, run_id)


def confirm_auto_apply_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    confirmed_by_user: bool,
    confirmation_phrase: str,
    item_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Explicitly confirm and mark prepared Auto-Apply applications as confirmed_sent."""
    if not confirmed_by_user or confirmation_phrase.strip() != CONFIRMATION_PHRASE:
        raise ConfirmationRequiredError(
            "Explicit user confirmation required "
            f"(confirmed_by_user=true and '{CONFIRMATION_PHRASE}')."
        )
    run = get_auto_apply_run(conn, run_id)
    selected = set(item_ids) if item_ids is not None else None
    receipts: list[dict[str, Any]] = []
    now = utc_now()

    for item in run["items"]:
        if item["status"] != "prepared" or item["application_id"] is None:
            continue
        if selected is not None and int(item["id"]) not in selected:
            continue
        submitted = submit_application_with_confirmation(
            conn,
            int(item["application_id"]),
            confirmed_by_user=True,
            confirmation_phrase=confirmation_phrase,
        )
        with conn:
            conn.execute(
                "UPDATE auto_apply_items SET status = 'confirmed_sent', "
                "reason = ?, updated_at = ? WHERE id = ?",
                (f"Confirmed sent ({submitted['confirmation_receipt']})", now, int(item["id"])),
            )
        receipts.append(
            {
                "item_id": int(item["id"]),
                "application_id": int(item["application_id"]),
                "job_id": int(item["job_id"]),
                "confirmation_receipt": submitted["confirmation_receipt"],
                "apply_url": item["apply_url"],
            }
        )

    confirmed_total = conn.execute(
        "SELECT COUNT(*) FROM auto_apply_items WHERE run_id = ? AND status = 'confirmed_sent'",
        (run_id,),
    ).fetchone()[0]
    all_confirmed = confirmed_total >= run["prepared_count"] and run["prepared_count"] > 0
    next_status = "confirmed" if all_confirmed else "partially_confirmed"
    with conn:
        conn.execute(
            "UPDATE auto_apply_runs SET confirmed_count = ?, status = ?, updated_at = ? "
            "WHERE id = ?",
            (int(confirmed_total), next_status, utc_now(), run_id),
        )
    updated = get_auto_apply_run(conn, run_id)
    return {**updated, "receipts": receipts}


def _row_to_run(
    conn: sqlite3.Connection, row: sqlite3.Row, *, include_items: bool
) -> dict[str, Any]:
    try:
        cfg = json.loads(row["config_json"] or "{}")
    except ValueError:
        cfg = {}
    out: dict[str, Any] = {
        "id": row["id"],
        "mode": row["mode"],
        "status": row["status"],
        "config": cfg,
        "evaluated_count": row["evaluated_count"],
        "eligible_count": row["eligible_count"],
        "prepared_count": row["prepared_count"],
        "confirmed_count": row["confirmed_count"],
        "skipped_count": row["skipped_count"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_items:
        item_rows = conn.execute(
            """
            SELECT i.*, j.title AS job_title, j.company AS job_company
            FROM auto_apply_items i
            JOIN jobs j ON j.id = i.job_id
            WHERE i.run_id = ?
            ORDER BY i.id ASC
            """,
            (row["id"],),
        ).fetchall()
        out["items"] = [dict(r) for r in item_rows]
    return out


def get_auto_apply_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM auto_apply_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise KeyError(f"Auto-Apply run {run_id} not found")
    return _row_to_run(conn, row, include_items=True)


def list_auto_apply_runs(conn: sqlite3.Connection, *, limit: int = 25) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM auto_apply_runs ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [_row_to_run(conn, r, include_items=False) for r in rows]
