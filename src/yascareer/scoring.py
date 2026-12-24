"""Deterministic, explainable job scoring. Distinguishes missing data from rejection."""

from __future__ import annotations

import re
from typing import Any

from yascareer.ats_optimizer import _contains_canonical, audit_cv_for_job
from yascareer.cv_parser import canonicalize_skill
from yascareer.precision import (
    convert_salary,
    detect_job_language,
    extract_language_requirements,
    extract_salary_from_text,
    extract_years_experience,
)

DEFAULT_WEIGHTS: dict[str, float] = {
    "skills": 0.40,
    "role": 0.20,
    "work_model": 0.15,
    "language": 0.10,
    "location": 0.10,
    "salary": 0.05,
}


def normalize_weights(raw: dict[str, float] | None) -> dict[str, float]:
    """Normalize user-supplied weights so positive entries sum to 1.0."""
    merged = {**DEFAULT_WEIGHTS, **(raw or {})}
    cleaned = {k: max(0.0, float(merged.get(k, 0.0))) for k in DEFAULT_WEIGHTS}
    total = sum(cleaned.values())
    if total <= 0:
        return dict(DEFAULT_WEIGHTS)
    return {k: v / total for k, v in cleaned.items()}


def score_job(
    job: dict[str, Any],
    profile: dict[str, Any],
    weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compute an explainable 0-100 match score without protected attributes."""
    w = normalize_weights(weights)
    missing_data: list[str] = []
    reasons: list[str] = []

    title_raw = str(job.get("title") or "")
    desc_raw = str(job.get("description") or "")
    title_lower = title_raw.lower()
    desc_lower = desc_raw.lower()
    combined_text = f"{title_lower} {desc_lower}"
    job_reqs = {canonicalize_skill(str(r)) for r in (job.get("requirements") or [])}

    # 1. Exclusions check
    exclusions = [
        str(e).strip().lower() for e in (profile.get("exclusions") or []) if str(e).strip()
    ]
    exclusion_hits = [ex for ex in exclusions if re.search(rf"\b{re.escape(ex)}\b", combined_text)]

    # 2. Skills match (alias-aware)
    prof_skills = [
        canonicalize_skill(str(s)) for s in (profile.get("skills") or []) if str(s).strip()
    ]
    prof_skills = list(dict.fromkeys(prof_skills))
    matched_skills: list[str] = []
    unmatched_skills: list[str] = []
    for skill in prof_skills:
        if skill in job_reqs or _contains_canonical(combined_text, skill):
            matched_skills.append(skill)
        else:
            unmatched_skills.append(skill)
    if prof_skills:
        skill_ratio = len(matched_skills) / len(prof_skills)
    else:
        skill_ratio = 0.5
        missing_data.append("profile_skills")

    # 3. Role match
    target_roles = [
        str(r).strip().lower() for r in (profile.get("target_roles") or []) if str(r).strip()
    ]
    if target_roles:
        role_ratio = 1.0 if any(role in title_lower for role in target_roles) else 0.25
    else:
        role_ratio = 0.5
        missing_data.append("profile_target_roles")

    # 4. Work model & travel
    remote_rule = str(profile.get("remote_rule") or "remote_only")
    work_model = str(job.get("work_model") or "unknown")
    work_status = "matched"
    if work_model == "unknown":
        work_ratio = 0.5
        work_status = "unknown"
        missing_data.append("job_work_model")
    elif remote_rule == "remote_only":
        if work_model == "remote":
            work_ratio = 1.0
        else:
            work_ratio = 0.0
            work_status = "rejected"
            reasons.append(f"Work model is {work_model}, profile requires remote_only")
    elif remote_rule == "hybrid_ok":
        work_ratio = 1.0 if work_model in ("remote", "hybrid") else 0.2
    else:
        work_ratio = 1.0

    max_travel = int(profile.get("max_travel_percent") or 0)
    travel_req = job.get("travel_required")
    if travel_req is None:
        missing_data.append("job_travel")
    elif max_travel == 0 and travel_req == 1:
        work_ratio = min(work_ratio, 0.2)
        work_status = "rejected"
        reasons.append("Job mentions travel, profile max_travel_percent is 0")

    # 5. Language match + CEFR level extraction
    prof_langs = {str(x).lower() for x in (profile.get("languages") or [])}
    job_langs = {str(x).lower() for x in (job.get("languages") or [])}
    cefr_requirements = extract_language_requirements(f"{title_raw}\n{desc_raw}")
    if not job_langs:
        lang_ratio = 0.5
        missing_data.append("job_languages")
    elif not prof_langs:
        lang_ratio = 0.5
        missing_data.append("profile_languages")
    elif prof_langs & job_langs:
        lang_ratio = 1.0
    else:
        lang_ratio = 0.0
        reasons.append(f"Language mismatch: job={sorted(job_langs)}, profile={sorted(prof_langs)}")

    # 6. Location / country
    prof_country = str(profile.get("country") or "").upper()
    job_country = str(job.get("country") or "").upper()
    if not job_country:
        loc_ratio = 0.5
        missing_data.append("job_country")
    elif job_country in (prof_country, "GLOBAL", "EU"):
        loc_ratio = 1.0
    elif work_model == "remote" and prof_country == "":
        loc_ratio = 1.0
    else:
        loc_ratio = 0.2
        reasons.append(f"Country {job_country} differs from {prof_country}")

    # 7. Salary (missing data != rejection; currency-normalized)
    prof_salary = profile.get("salary_min")
    prof_currency = str(profile.get("salary_currency") or "EUR").upper()
    job_salary_max = job.get("salary_max") or job.get("salary_min")
    job_currency = job.get("salary_currency")
    if job_salary_max is None:
        parsed_min, parsed_max, parsed_cur = extract_salary_from_text(desc_raw)
        if parsed_max is not None:
            job_salary_max = parsed_max
            job_currency = parsed_cur
    normalized_salary = (
        convert_salary(job_salary_max, job_currency or prof_currency, prof_currency)
        if job_salary_max is not None
        else None
    )
    salary_status = "unknown"
    if normalized_salary is None:
        salary_ratio = 0.5
        missing_data.append("job_salary")
    elif prof_salary is None:
        salary_ratio = 1.0
        salary_status = "disclosed"
    elif int(normalized_salary) >= int(prof_salary):
        salary_ratio = 1.0
        salary_status = "meets_minimum"
    else:
        salary_ratio = 0.0
        salary_status = "below_minimum"
        reasons.append(
            f"Disclosed salary ~{normalized_salary} {prof_currency} below minimum {prof_salary}"
        )

    raw_score = (
        w["skills"] * skill_ratio
        + w["role"] * role_ratio
        + w["work_model"] * work_ratio
        + w["language"] * lang_ratio
        + w["location"] * loc_ratio
        + w["salary"] * salary_ratio
    ) * 100.0

    if exclusion_hits:
        raw_score = max(0.0, raw_score - 40.0)
        reasons.append(f"Excluded terms matched: {', '.join(exclusion_hits)}")

    final_score = round(min(100.0, max(0.0, raw_score)), 1)
    if exclusion_hits or work_status == "rejected":
        verdict = "mismatch"
    elif final_score >= 70.0:
        verdict = "strong_match"
    elif final_score >= 45.0:
        verdict = "partial_match"
    else:
        verdict = "weak_match"

    ats = audit_cv_for_job(profile, job)
    profile_coverage_pct = round(skill_ratio * 100.0, 1)
    req_count = int(ats["required_skills_count"])
    exact_skill_match_pct = (
        ats["keyword_match_percent"] if req_count > 0 else profile_coverage_pct
    )

    return {
        "score": final_score,
        "verdict": verdict,
        "breakdown": {
            "skills": round(skill_ratio * 100, 1),
            "role": round(role_ratio * 100, 1),
            "work_model": round(work_ratio * 100, 1),
            "language": round(lang_ratio * 100, 1),
            "location": round(loc_ratio * 100, 1),
            "salary": round(salary_ratio * 100, 1),
        },
        "skill_match_percent": exact_skill_match_pct,
        "profile_skill_coverage_percent": profile_coverage_pct,
        "must_have_match_percent": ats["must_have_match_percent"],
        "matched_skills_count": ats["matched_skills_count"],
        "required_skills_count": req_count,
        "matched_skills": matched_skills,
        "missing_skills": ats["missing_skills"],
        "missing_must_have": ats["missing_must_have"],
        "missing_nice_to_have": ats["missing_nice_to_have"],
        "ats_match_percent": ats["keyword_match_percent"],
        "ats_score": ats["ats_score"],
        "cv_evidence": ats["screening_evidence"],
        "cefr_requirements": cefr_requirements,
        "years_experience": extract_years_experience(desc_raw),
        "job_language": detect_job_language(job),
        "normalized_salary": normalized_salary,
        "normalized_currency": prof_currency if normalized_salary is not None else None,
        "missing_data": missing_data,
        "salary_status": salary_status,
        "work_status": work_status,
        "exclusion_hits": exclusion_hits,
        "reasons": reasons,
    }
