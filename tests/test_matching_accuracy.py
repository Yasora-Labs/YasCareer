"""Labelled synthetic fixtures: scoring ranks good jobs above bad ones."""

from __future__ import annotations

from yascareer.cv_parser import parse_cv_text
from yascareer.scoring import score_job

PROFILE = {
    "skills": ["python", "fastapi", "sqlite"],
    "target_roles": ["backend engineer"],
    "remote_rule": "remote_only",
    "max_travel_percent": 0,
    "languages": ["en"],
    "country": "DE",
    "salary_min": 70000,
    "exclusions": ["crypto"],
}


def _job(title, desc, reqs, model="remote", salary=None, travel=0):
    return {
        "title": title,
        "description": desc,
        "requirements": reqs,
        "work_model": model,
        "travel_required": travel,
        "languages": ["en"],
        "country": "DE",
        "salary_min": salary,
        "salary_max": salary,
    }


# (job, expected_good) labelled by hand
LABELLED = [
    (
        _job(
            "Backend Engineer", "Python FastAPI SQLite remote", ["python", "fastapi"], salary=90000
        ),
        True,
    ),
    (
        _job("Senior Backend Engineer", "Python and SQLite, fully remote", ["python", "sqlite"]),
        True,
    ),
    (
        _job("Crypto Backend Engineer", "Python crypto exchange remote", ["python"], salary=90000),
        False,
    ),
    (
        _job(
            "Backend Engineer",
            "Python FastAPI onsite Berlin",
            ["python", "fastapi"],
            model="onsite",
            salary=90000,
        ),
        False,
    ),
    (_job("Pastry Chef", "Bake bread daily", ["baking"], model="onsite"), False),
    (_job("Backend Engineer", "Python remote", ["python"], salary=30000), False),
]


def test_labelled_precision_and_recall() -> None:
    results = [(score_job(j, PROFILE), good) for j, good in LABELLED]
    tp = sum(
        1
        for r, g in results
        if g and r["verdict"] in ("strong_match", "good_match", "possible_match")
    )
    fp = sum(1 for r, g in results if not g and r["verdict"] in ("strong_match", "good_match"))
    assert tp == 2, [r["verdict"] for r, _ in results]
    assert fp == 0, [r["verdict"] for r, _ in results]


def test_cv_extraction_does_not_fabricate() -> None:
    cv = (
        "Jane Synthetic\nSkills: Python, SQLite\n"
        "Experience: Backend Developer at Example GmbH 2019-2023"
    )
    parsed = parse_cv_text(cv)
    blob = repr(parsed).lower()
    for invented in ("kubernetes", "phd", "aws certified", "rust"):
        assert invented not in blob
    assert "python" in blob
