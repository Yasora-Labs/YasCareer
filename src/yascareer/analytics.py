"""Local job-search analytics: conversion funnel, source/country ROI, and skill-gap insights."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from typing import Any


def _pct(num: int, den: int) -> float:
    if den <= 0:
        return 0.0
    return round((num / den) * 100.0, 1)


def build_analytics(conn: sqlite3.Connection) -> dict[str, Any]:
    """Compute conversion funnel, response rates by source/country, and top missing skills."""
    job_rows = conn.execute(
        """
        SELECT j.id, j.country, j.work_model, j.posting_status, j.shortlisted, j.saved,
               j.score, j.score_breakdown_json, COALESCE(s.name, 'Local') AS source_name
        FROM jobs j
        LEFT JOIN sources s ON s.id = j.source_id
        WHERE j.duplicate_of_id IS NULL
        """
    ).fetchall()

    app_rows = conn.execute(
        """
        SELECT a.id, a.job_id, a.stage, a.confirmed_by_user,
               j.country, COALESCE(s.name, 'Local') AS source_name
        FROM applications a
        LEFT JOIN jobs j ON j.id = a.job_id
        LEFT JOIN sources s ON s.id = j.source_id
        """
    ).fetchall()

    interview_app_ids = {
        int(r["application_id"])
        for r in conn.execute("SELECT DISTINCT application_id FROM interviews").fetchall()
    }

    discovered = len(job_rows)
    active = 0
    shortlisted = 0
    score_dist = {
        "strong_70_plus": 0,
        "moderate_45_69": 0,
        "low_under_45": 0,
        "unscored": 0,
    }
    work_models: Counter[str] = Counter()
    missing_all: Counter[str] = Counter()
    missing_shortlisted: Counter[str] = Counter()

    src_jobs: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "jobs": 0,
            "score_sum": 0.0,
            "scored_count": 0,
            "applications": 0,
            "responses": 0,
            "interviews": 0,
            "offers": 0,
        }
    )
    country_jobs: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "jobs": 0,
            "score_sum": 0.0,
            "scored_count": 0,
            "applications": 0,
            "responses": 0,
            "interviews": 0,
            "offers": 0,
        }
    )

    for row in job_rows:
        src = str(row["source_name"] or "Local")
        cty = str(row["country"] or "UNKNOWN").upper()
        is_active = row["posting_status"] == "active"
        is_short = bool(row["shortlisted"])
        is_saved = bool(row["saved"])

        if is_active:
            active += 1
            work_models[str(row["work_model"] or "unknown").lower()] += 1
        if is_short:
            shortlisted += 1

        src_jobs[src]["jobs"] += 1
        country_jobs[cty]["jobs"] += 1

        score = row["score"]
        if score is None:
            score_dist["unscored"] += 1
        else:
            s_val = float(score)
            src_jobs[src]["score_sum"] += s_val
            src_jobs[src]["scored_count"] += 1
            country_jobs[cty]["score_sum"] += s_val
            country_jobs[cty]["scored_count"] += 1
            if s_val >= 70.0:
                score_dist["strong_70_plus"] += 1
            elif s_val >= 45.0:
                score_dist["moderate_45_69"] += 1
            else:
                score_dist["low_under_45"] += 1

        if is_active or is_short or is_saved:
            try:
                bd = json.loads(row["score_breakdown_json"] or "{}")
            except ValueError:
                bd = {}
            gaps = bd.get("missing_must_have") or bd.get("missing_skills") or []
            seen_gap: set[str] = set()
            for skill in gaps:
                sk = str(skill).strip().lower()
                if not sk or sk in seen_gap:
                    continue
                seen_gap.add(sk)
                missing_all[sk] += 1
                if is_short or is_saved:
                    missing_shortlisted[sk] += 1

    applied = len(app_rows)
    drafts = 0
    confirmed_sent = 0
    interviewing = 0
    offers = 0
    rejected = 0

    for app in app_rows:
        stage = str(app["stage"] or "draft").lower()
        app_id = int(app["id"])
        src = str(app["source_name"] or "Local")
        cty = str(app["country"] or "UNKNOWN").upper()

        has_iv = stage in ("interviewing", "offer") or app_id in interview_app_ids
        is_offer = stage == "offer"
        is_rejected = stage == "rejected"
        is_sent = bool(app["confirmed_by_user"]) or stage in (
            "confirmed_sent",
            "interviewing",
            "offer",
            "rejected",
        )
        has_response = has_iv or is_offer or is_rejected

        if is_sent:
            confirmed_sent += 1
        elif stage in ("draft", "ready_for_review"):
            drafts += 1
        if has_iv:
            interviewing += 1
        if is_offer:
            offers += 1
        if is_rejected:
            rejected += 1

        src_jobs[src]["applications"] += 1
        country_jobs[cty]["applications"] += 1
        if has_response:
            src_jobs[src]["responses"] += 1
            country_jobs[cty]["responses"] += 1
        if has_iv:
            src_jobs[src]["interviews"] += 1
            country_jobs[cty]["interviews"] += 1
        if is_offer:
            src_jobs[src]["offers"] += 1
            country_jobs[cty]["offers"] += 1

    def _finalize(groups: dict[str, dict[str, Any]], key_name: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for name, stats in groups.items():
            avg = (
                round(stats["score_sum"] / stats["scored_count"], 1)
                if stats["scored_count"] > 0
                else None
            )
            out.append(
                {
                    key_name: name,
                    "jobs": stats["jobs"],
                    "avg_score": avg,
                    "applications": stats["applications"],
                    "interviews": stats["interviews"],
                    "offers": stats["offers"],
                    "response_rate": _pct(stats["responses"], stats["applications"]),
                }
            )
        out.sort(key=lambda r: (-r["applications"], -r["jobs"], r[key_name]))
        return out

    top_missing = [
        {
            "skill": sk,
            "count": cnt,
            "shortlisted_count": missing_shortlisted.get(sk, 0),
        }
        for sk, cnt in missing_all.most_common(10)
    ]

    return {
        "funnel": {
            "discovered": discovered,
            "active": active,
            "shortlisted": shortlisted,
            "drafts": drafts,
            "applied": applied,
            "confirmed_sent": confirmed_sent,
            "interviewing": interviewing,
            "offers": offers,
            "rejected": rejected,
            "shortlist_rate": _pct(shortlisted, discovered),
            "draft_rate": _pct(drafts, discovered),
            "apply_rate": _pct(applied, discovered),
            "confirmed_sent_rate": _pct(confirmed_sent, discovered),
            "interview_rate": _pct(interviewing, applied),
            "offer_rate": _pct(offers, applied),
        },
        "by_source": _finalize(src_jobs, "source"),
        "by_country": _finalize(country_jobs, "country"),
        "by_work_model": dict(work_models),
        "score_distribution": score_dist,
        "top_missing_skills": top_missing,
    }
