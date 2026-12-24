"""Bilingual EN/DE tailoring, grounding diff checker, and role+company interview prep brief."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from yascareer.ats_optimizer import audit_cv_for_job, extract_job_keywords
from yascareer.cv_export import build_tailored_cv
from yascareer.cv_parser import canonicalize_skill
from yascareer.db import utc_now
from yascareer.precision import detect_job_language
from yascareer.repository import get_profile, record_event


def verify_grounding_diff(profile: dict[str, Any], draft_text: str) -> dict[str, Any]:
    """Flag skills/keywords in an AI-polished draft that are not in the canonical CV/profile."""
    known_skills = {
        canonicalize_skill(str(s)) for s in (profile.get("skills") or []) if str(s).strip()
    }
    raw_cv = str(profile.get("raw_cv_text") or "").lower()
    sections = profile.get("cv_sections") or {}
    for key in ("summary", "experience", "projects", "education", "certifications"):
        val = sections.get(key)
        if isinstance(val, list):
            raw_cv += "\n" + "\n".join(str(x).lower() for x in val)
        elif isinstance(val, str):
            raw_cv += "\n" + val.lower()

    draft_keywords = extract_job_keywords(
        {"title": "", "description": draft_text, "requirements": []}
    )
    ungrounded: list[str] = []
    for kw in draft_keywords:
        if kw not in known_skills and kw not in raw_cv:
            ungrounded.append(kw)
    return {
        "grounded": len(ungrounded) == 0,
        "ungrounded_keywords": ungrounded,
    }


def build_bilingual_cover_letter(
    profile: dict[str, Any],
    job: dict[str, Any],
    *,
    language: str | None = None,
) -> str:
    """Generate a grounded cover letter in German (DE) or English (EN) matching the posting."""
    lang = (language or detect_job_language(job)).lower()
    built = build_tailored_cv(profile, job)
    audit = built["ats_audit"]
    sections = built["sections"]

    name = str(profile.get("display_name") or sections.get("display_name") or "Candidate").strip()
    company = str(job.get("company") or "Hiring Team").strip()
    role_title = str(job.get("title") or "the open position").strip()
    matched = audit.get("matched_skills") or []
    verified_skills = sections.get("skills") or profile.get("skills") or []
    highlighted = matched[:6] if matched else verified_skills[:5]
    skills_str = ", ".join(highlighted) if highlighted else "meinen dokumentierten Kenntnissen"
    highlights = [
        str(x).strip() for x in (sections.get("experience") or [])[:2] if str(x).strip()
    ]

    if lang == "de":
        parts = [
            f"Sehr geehrtes Recruiting-Team bei {company},",
            (
                f"hiermit bewerbe ich mich auf die Position als {role_title} bei {company}. "
                f"Mein dokumentierter Hintergrund deckt relevante Schwerpunkte in {skills_str} ab."
            ),
        ]
        if highlights:
            parts.append(
                "Ausgewählte, belegte Erfahrungen aus meinem Lebenslauf:\n"
                + "\n".join(f"- {h}" for h in highlights)
            )
        parts.append(
            "Über ein persönliches Gespräch freue ich mich, um zu zeigen, wie meine Erfahrung "
            "Ihr Team unterstützen kann."
        )
        parts.append(f"Mit freundlichen Grüßen\n{name}")
        return "\n\n".join(parts)

    parts = [
        f"Dear Hiring Team at {company},",
        (
            f"I am applying for the {role_title} role at {company}. "
            f"My documented background aligns directly with {skills_str}."
        ),
    ]
    if highlights:
        parts.append(
            "Relevant verified highlights from my CV:\n"
            + "\n".join(f"- {h}" for h in highlights)
        )
    parts.append(
        "I would welcome the chance to discuss how my factual experience fits your team."
    )
    parts.append(f"Sincerely,\n{name}")
    return "\n\n".join(parts)


def build_interview_prep_brief(
    profile: dict[str, Any],
    job: dict[str, Any],
) -> dict[str, Any]:
    """Generate a structured interview prep brief tailored to the job description and company."""
    lang = detect_job_language(job)
    audit = audit_cv_for_job(profile, job)
    company = str(job.get("company") or "Company").strip()
    role_title = str(job.get("title") or "Role").strip()
    matched = audit.get("matched_skills") or []
    missing_must = audit.get("missing_must_have") or []
    missing_nice = audit.get("missing_nice_to_have") or []
    evidence = audit.get("screening_evidence") or []

    questions: list[str] = []
    for sk in matched[:3]:
        questions.append(
            f"Walk through a production decision involving {sk} and its measurable impact."
        )
    for gap in missing_must[:2]:
        questions.append(
            f"How would you ramp up quickly on {gap} while leveraging your existing stack?"
        )
    questions.append(
        f"What are the main architectural and delivery priorities for {company} over the next 6 months?"
    )

    company_checks = [
        f"Review {company}'s product domain, recent releases, and engineering blog/careers notes.",
        f"Confirm work-model, compensation band, and language expectations for {role_title}.",
        "Prepare 2 concise stories with verified metrics from your CV experience bullets.",
    ]

    brief = {
        "company": company,
        "role_title": role_title,
        "language": lang,
        "ats_score": audit.get("ats_score"),
        "keyword_match_percent": audit.get("keyword_match_percent"),
        "must_have_match_percent": audit.get("must_have_match_percent"),
        "strengths": matched,
        "evidence": evidence,
        "gaps_to_address": missing_must,
        "nice_to_have_gaps": missing_nice,
        "questions_to_prepare": questions,
        "company_checklist": company_checks,
    }

    md_lines = [
        f"# Interview Prep: {role_title} at {company}",
        (
            f"- Language mode: {lang.upper()} | ATS score: {audit.get('ats_score')}% | "
            f"Keyword match: {audit.get('keyword_match_percent')}%"
        ),
        "",
        "## Verified Strengths to Highlight",
        *([f"- {s}" for s in matched] or ["- Review profile skills before call."]),
        "",
        "## Core Gaps to Address Honestly",
        *([f"- {g}" for g in missing_must] or ["- No core keyword gaps detected."]),
        "",
        "## Likely Interview Questions",
        *[f"- {q}" for q in questions],
        "",
        "## Company & Role Checklist",
        *[f"- {c}" for c in company_checks],
    ]
    return {"brief": brief, "markdown": "\n".join(md_lines).strip() + "\n"}


def prepare_and_save_interview_prep(
    conn: sqlite3.Connection,
    job_id: int,
    *,
    application_id: int | None = None,
) -> dict[str, Any]:
    job_row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job_row is None:
        raise KeyError(f"Job {job_id} not found")
    job = dict(job_row)
    try:
        job["requirements"] = json.loads(job.get("requirements_json") or "[]")
    except ValueError:
        job["requirements"] = []
    try:
        job["languages"] = json.loads(job.get("languages_json") or "[]")
    except ValueError:
        job["languages"] = []

    profile = get_profile(conn)
    built = build_interview_prep_brief(profile, job)
    brief = built["brief"]
    now = utc_now()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO interview_preps (
                job_id, application_id, company, role_title, language,
                brief_json, brief_markdown, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                application_id,
                brief["company"],
                brief["role_title"],
                brief["language"],
                json.dumps(brief),
                built["markdown"],
                now,
                now,
            ),
        )
        prep_id = int(cur.lastrowid)
        record_event(
            conn,
            "job",
            job_id,
            "interview_prep_created",
            f"Prepared interview brief for {brief['role_title']} at {brief['company']}",
        )
    return get_interview_prep(conn, prep_id)


def get_interview_prep(conn: sqlite3.Connection, prep_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM interview_preps WHERE id = ?", (prep_id,)).fetchone()
    if row is None:
        raise KeyError(f"Interview prep {prep_id} not found")
    return {
        "id": row["id"],
        "job_id": row["job_id"],
        "application_id": row["application_id"],
        "company": row["company"],
        "role_title": row["role_title"],
        "language": row["language"],
        "brief": json.loads(row["brief_json"] or "{}"),
        "brief_markdown": row["brief_markdown"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_interview_preps(
    conn: sqlite3.Connection, *, job_id: int | None = None
) -> list[dict[str, Any]]:
    if job_id is not None:
        rows = conn.execute(
            "SELECT * FROM interview_preps WHERE job_id = ? ORDER BY id DESC", (job_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM interview_preps ORDER BY id DESC LIMIT 50").fetchall()
    return [get_interview_prep(conn, int(r["id"])) for r in rows]
