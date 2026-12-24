"""Deterministic ATS audit and CV-grounded job screening evidence."""

from __future__ import annotations

import re
from typing import Any

from yascareer.cv_parser import KNOWN_SKILLS, parse_cv_sections

_EXTRA_ATS_KEYWORDS: tuple[str, ...] = (
    "api",
    "microservices",
    "agile",
    "scrum",
    "testing",
    "security",
    "cloud",
    "devops",
    "sre",
    "etl",
    "spark",
    "airflow",
    "kafka",
    "snowflake",
    "dbt",
    "c++",
    "c#",
    "ruby",
    "php",
    "vue",
    "angular",
    "svelte",
    "mongodb",
    "elasticsearch",
    "ansible",
    "helm",
    "prometheus",
    "grafana",
    "pytorch",
    "tensorflow",
    "scikit-learn",
)

_ALL_KEYWORDS: tuple[str, ...] = tuple(dict.fromkeys((*KNOWN_SKILLS, *_EXTRA_ATS_KEYWORDS)))

_NON_SKILL_TAGS = frozenset(
    {
        "remote",
        "full-time",
        "part-time",
        "contract",
        "programming",
        "software development",
        "engineering",
        "fulltime",
    }
)


def _contains_term(text_lower: str, term: str) -> bool:
    pat = r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])"
    return bool(re.search(pat, text_lower))


def extract_job_keywords(job: dict[str, Any]) -> list[str]:
    """Extract canonical skill and domain keywords required/mentioned by a job posting."""
    title = str(job.get("title") or "")
    desc = str(job.get("description") or "")
    combined_lower = f"{title} {desc}".lower()

    found: list[str] = []
    seen: set[str] = set()

    for raw_req in job.get("requirements") or []:
        tok = str(raw_req).strip().lower()
        if not tok or len(tok) > 40 or tok in _NON_SKILL_TAGS or tok in seen:
            continue
        seen.add(tok)
        found.append(tok)

    for kw in _ALL_KEYWORDS:
        if kw in seen:
            continue
        if _contains_term(combined_lower, kw):
            seen.add(kw)
            found.append(kw)

    return found


def find_cv_evidence(
    cv_text: str,
    skills: list[str],
    cv_sections: dict[str, Any] | None = None,
    *,
    max_items: int = 12,
) -> list[dict[str, str]]:
    """Return verbatim CV lines backing matched skills so screening stays strictly grounded."""
    lines: list[str] = []
    if cv_sections:
        for key in ("summary", "experience", "projects", "certifications", "education"):
            val = cv_sections.get(key)
            if isinstance(val, str) and val.strip():
                lines.append(val.strip())
            elif isinstance(val, list):
                lines.extend(str(x).strip() for x in val if str(x).strip())
    if cv_text:
        lines.extend(ln.strip() for ln in cv_text.splitlines() if ln.strip())

    # Deduplicate candidate lines while preserving order
    unique_lines: list[str] = []
    seen_lines: set[str] = set()
    for ln in lines:
        if ln not in seen_lines:
            seen_lines.add(ln)
            unique_lines.append(ln)

    evidence: list[dict[str, str]] = []
    for skill in skills:
        if len(evidence) >= max_items:
            break
        sk_lower = skill.lower()
        for ln in unique_lines:
            if _contains_term(ln.lower(), sk_lower):
                snippet = ln if len(ln) <= 180 else ln[:177] + "..."
                evidence.append({"skill": sk_lower, "snippet": snippet})
                break
    return evidence


def _run_layout_and_section_checks(
    cv_text: str,
    sections: dict[str, Any],
    layout_meta: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    has_text = bool(cv_text.strip()) or any(
        bool(sections.get(k)) for k in ("summary", "experience", "education", "skills")
    )
    checks.append(
        {
            "check": "cv_content_present",
            "passed": has_text,
            "severity": "high",
            "message": (
                "CV content is available for ATS screening."
                if has_text
                else "No CV text or sections found. Upload a PDF/DOCX/TXT CV first."
            ),
        }
    )

    has_experience = bool(sections.get("experience")) or bool(
        re.search(r"(?im)\b(experience|berufserfahrung|employment)\b", cv_text)
    )
    checks.append(
        {
            "check": "standard_experience_section",
            "passed": has_experience,
            "severity": "medium",
            "message": (
                "Standard Experience section detected."
                if has_experience
                else "Add a clear 'Experience' heading so ATS parsers index work history."
            ),
        }
    )

    has_skills = bool(sections.get("skills")) or bool(
        re.search(r"(?im)\b(skills|technologies|kenntnisse)\b", cv_text)
    )
    checks.append(
        {
            "check": "standard_skills_section",
            "passed": has_skills,
            "severity": "medium",
            "message": (
                "Standard Skills section detected."
                if has_skills
                else "Add a dedicated 'Skills' section with plain comma-separated terms."
            ),
        }
    )

    has_education = bool(sections.get("education")) or bool(
        re.search(r"(?im)\b(education|ausbildung|studium|university|degree)\b", cv_text)
    )
    checks.append(
        {
            "check": "standard_education_section",
            "passed": has_education,
            "severity": "low",
            "message": (
                "Education section detected."
                if has_education
                else "Consider adding a standard 'Education' heading if applicable."
            ),
        }
    )

    meta = layout_meta or {}
    tables = int(meta.get("table_count") or 0)
    drawings = int(meta.get("drawing_count") or 0)
    textboxes = int(meta.get("textbox_count") or 0)
    columns = int(meta.get("column_count") or 1)
    box_chars = bool(re.search(r"[│┌┐└┘├┤┬┴┼═║]", cv_text))
    single_col_ok = (
        tables == 0 and drawings == 0 and textboxes == 0 and columns <= 1 and not box_chars
    )
    if single_col_ok:
        layout_msg = (
            "Clean single-column text layout (no tables, text boxes, or embedded graphics)."
        )
    else:
        issues = []
        if tables:
            issues.append(f"{tables} table(s)")
        if columns > 1:
            issues.append(f"{columns} columns")
        if textboxes:
            issues.append(f"{textboxes} text box(es)")
        if drawings:
            issues.append(f"{drawings} graphic(s)")
        if box_chars:
            issues.append("box-drawing characters")
        layout_msg = (
            "Layout risk for older ATS parsers: found "
            + ", ".join(issues)
            + ". Export a clean single-column DOCX."
        )
    checks.append(
        {
            "check": "ats_single_column_layout",
            "passed": single_col_ok,
            "severity": "medium",
            "message": layout_msg,
        }
    )

    word_count = len(cv_text.split()) if cv_text.strip() else 0
    length_ok = 80 <= word_count <= 1800 if word_count > 0 else False
    checks.append(
        {
            "check": "cv_length_bounds",
            "passed": length_ok,
            "severity": "low",
            "message": (
                f"CV length is ATS-friendly ({word_count} words)."
                if length_ok
                else f"CV length is {word_count} words (recommended 150-1200 words)."
            ),
        }
    )
    return checks


def audit_cv_for_job(
    profile: dict[str, Any],
    job: dict[str, Any],
    *,
    cv_text: str | None = None,
    cv_sections: dict[str, Any] | None = None,
    layout_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run a deterministic ATS audit and CV-grounded eligibility check for a single job."""
    effective_text = (
        cv_text if cv_text is not None else str(profile.get("raw_cv_text") or "")
    ).strip()
    if cv_sections is not None:
        sections = cv_sections
    else:
        sections = profile.get("cv_sections") or (
            parse_cv_sections(effective_text) if effective_text else {}
        )
    meta = layout_meta if layout_meta is not None else (profile.get("cv_layout_meta") or {})

    job_keywords = extract_job_keywords(job)
    profile_skills = {
        str(s).strip().lower() for s in (profile.get("skills") or []) if str(s).strip()
    }
    section_skills = {
        str(s).strip().lower() for s in (sections.get("skills") or []) if str(s).strip()
    }
    candidate_skills = profile_skills | section_skills
    text_lower = effective_text.lower()

    matched_skills: list[str] = []
    missing_skills: list[str] = []
    for kw in job_keywords:
        if kw in candidate_skills or (text_lower and _contains_term(text_lower, kw)):
            matched_skills.append(kw)
        else:
            missing_skills.append(kw)

    if job_keywords:
        keyword_match_percent = round((len(matched_skills) / len(job_keywords)) * 100.0, 1)
    else:
        keyword_match_percent = 100.0 if candidate_skills else 0.0

    # Language and location eligibility
    prof_langs = {str(x).lower() for x in (profile.get("languages") or [])}
    job_langs = {str(x).lower() for x in (job.get("languages") or [])}
    language_ok = True if not job_langs else bool(prof_langs & job_langs)

    prof_country = str(profile.get("country") or "").upper()
    job_country = str(job.get("country") or "").upper()
    work_model = str(job.get("work_model") or "unknown")
    remote_rule = str(profile.get("remote_rule") or "remote_only")

    location_ok = (
        not job_country
        or not prof_country
        or job_country in (prof_country, "GLOBAL", "EU")
    )
    if remote_rule == "remote_only":
        work_model_ok = work_model in ("remote", "unknown")
    elif remote_rule == "hybrid_ok":
        work_model_ok = work_model in ("remote", "hybrid", "unknown")
    else:
        work_model_ok = True

    eligibility_notes: list[str] = []
    if not language_ok:
        eligibility_notes.append(
            f"Job requires {sorted(job_langs)}, profile lists {sorted(prof_langs) or ['none']}."
        )
    if not location_ok:
        eligibility_notes.append(
            f"Job location country is {job_country}, profile country is {prof_country}."
        )
    if not work_model_ok:
        eligibility_notes.append(
            f"Job work model is {work_model}, profile preference is {remote_rule}."
        )

    ats_checks = _run_layout_and_section_checks(effective_text, sections, meta)
    passed_checks = sum(1 for c in ats_checks if c["passed"])
    format_score = round((passed_checks / len(ats_checks)) * 100.0, 1) if ats_checks else 100.0

    eligibility_score = 100.0
    if not language_ok:
        eligibility_score -= 40.0
    if not location_ok:
        eligibility_score -= 30.0
    if not work_model_ok:
        eligibility_score -= 30.0
    eligibility_score = max(0.0, eligibility_score)

    ats_score = round(
        0.55 * keyword_match_percent + 0.25 * format_score + 0.20 * eligibility_score, 1
    )
    evidence = find_cv_evidence(effective_text, matched_skills, sections)

    recommendations: list[str] = []
    if matched_skills:
        recommendations.append(
            "Emphasize verified matching skills near the top of your summary: "
            + ", ".join(matched_skills[:6])
            + "."
        )
    if missing_skills:
        recommendations.append(
            "Role mentions skills not found in your CV ("
            + ", ".join(missing_skills[:6])
            + "). Only add those you genuinely have experience with."
        )
    for chk in ats_checks:
        if not chk["passed"]:
            recommendations.append(chk["message"])

    return {
        "ats_score": ats_score,
        "keyword_match_percent": keyword_match_percent,
        "job_keywords": job_keywords,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "ats_checks": ats_checks,
        "eligibility": {
            "language_ok": language_ok,
            "location_ok": location_ok,
            "work_model_ok": work_model_ok,
            "notes": eligibility_notes,
        },
        "screening_evidence": evidence,
        "recommendations": recommendations,
    }
