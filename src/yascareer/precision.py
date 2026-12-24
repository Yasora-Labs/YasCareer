"""Precision job-description parsers: CEFR levels, years of experience, salary normalization."""

from __future__ import annotations

import re
from typing import Any

_CEFR_RANK: dict[str, int] = {
    "a1": 1,
    "a2": 2,
    "b1": 3,
    "b2": 4,
    "c1": 5,
    "c2": 6,
    "native": 6,
    "muttersprache": 6,
    "fluent": 5,
    "fliessend": 5,
    "fließend": 5,
}

_LANG_CEFR_RE = re.compile(
    r"\b(german|deutsch|english|englisch|french|französisch|francais|swiss german|schweizerdeutsch)"
    r"[^.\n]{0,35}?\b(a1|a2|b1|b2|c1|c2|muttersprache|fluent|fließend|fliessend|native)\b",
    re.IGNORECASE,
)

_CEFR_LANG_RE = re.compile(
    r"\b(a1|a2|b1|b2|c1|c2)\b[^.\n]{0,25}?\b(german|deutsch|english|englisch|french|französisch)\b",
    re.IGNORECASE,
)

_YEARS_EXP_RE = re.compile(
    r"\b(\d{1,2})\s*(?:\+|plus)?\s*(?:years?|jahre?|yrs?)\s+"
    r"(?:of\s+)?(?:experience|berufserfahrung|work|dev|engineering|software)",
    re.IGNORECASE,
)

_FX_TO_EUR: dict[str, float] = {
    "EUR": 1.0,
    "CHF": 1.06,
    "USD": 0.92,
    "GBP": 1.19,
}

_SALARY_RANGE_RE = re.compile(
    r"(?:(CHF|EUR|USD|GBP|€|\$|£)\s*)?"
    r"(\d{2,3}(?:[.,'\s]\d{3})|\d{2,3}\s*[kK])"
    r"(?:\s*(?:-|–|—|to|bis)\s*(?:(CHF|EUR|USD|GBP|€|\$|£)\s*)?"
    r"(\d{2,3}(?:[.,'\s]\d{3})|\d{2,3}\s*[kK]))?"
    r"(?:\s*(CHF|EUR|USD|GBP|€|\$|£))?",
)


def _norm_lang_code(raw: str) -> str:
    low = raw.lower()
    if low.startswith(("deut", "germ", "schweizer")):
        return "de"
    if low.startswith(("engl",)):
        return "en"
    if low.startswith(("fran",)):
        return "fr"
    return low[:2]


def _norm_cefr_level(raw: str) -> str:
    low = raw.lower().replace("ß", "ss")
    if low in ("muttersprache",):
        return "C2"
    if low in ("fluent", "fliessend", "native"):
        return "C1"
    return low.upper()


def extract_language_requirements(text: str) -> dict[str, str]:
    """Extract highest CEFR/proficiency level mentioned per language code (e.g. {'de': 'C1'})."""
    found: dict[str, tuple[int, str]] = {}
    for match in _LANG_CEFR_RE.finditer(text):
        level = _norm_cefr_level(match.group(1))
        code = _norm_lang_code(match.group(2))
        rank = _CEFR_RANK.get(level.lower(), 0)
        if rank > found.get(code, (0, ""))[0]:
            found[code] = (rank, level)
    for match in _LANG_CEFR_RE.finditer(text):
        level = _norm_cefr_level(match.group(1))
        code = _norm_lang_code(match.group(2))
        rank = _CEFR_RANK.get(level.lower(), 0)
        if rank > found.get(code, (0, ""))[0]:
            found[code] = (rank, level)
    # Also check reversed order (language before level)
    for match in _LANG_CEFR_RE.finditer(text):
        code = _norm_lang_code(match.group(1))
        level = _norm_cefr_level(match.group(2))
        rank = _CEFR_RANK.get(level.lower(), 0)
        if rank > found.get(code, (0, ""))[0]:
            found[code] = (rank, level)
    return {code: lvl for code, (_, lvl) in found.items()}


def extract_years_experience(text: str) -> int | None:
    """Extract minimum years of experience mentioned in a job description."""
    years = [int(m.group(1)) for m in _YEARS_EXP_RE.finditer(text)]
    valid = [y for y in years if 1 <= y <= 20]
    return max(valid) if valid else None


def _parse_amount(token: str | None) -> float | None:
    if not token:
        return None
    cleaned = token.strip().lower().replace("'", "").replace(" ", "")
    if cleaned.endswith("k"):
        try:
            return float(cleaned[:-1]) * 1000.0
        except ValueError:
            return None
    # Handle European thousands (85.000) vs US thousands (85,000)
    if re.fullmatch(r"\d{2,3}\.\d{3}", cleaned):
        return float(cleaned.replace(".", ""))
    if re.fullmatch(r"\d{2,3},\d{3}", cleaned):
        return float(cleaned.replace(",", ""))
    try:
        val = float(cleaned)
    except ValueError:
        return None
    return val if 15_000 <= val <= 1_000_000 else None


def _norm_currency(raw: str | None) -> str | None:
    if not raw:
        return None
    tok = raw.strip().upper()
    if tok == "€":
        return "EUR"
    if tok == "$":
        return "USD"
    if tok == "£":
        return "GBP"
    return tok if tok in _FX_TO_EUR else None


def extract_salary_from_text(text: str) -> tuple[int | None, int | None, str | None]:
    """Extract (min, max, currency) from free-text job descriptions."""
    for match in _SALARY_RANGE_RE.finditer(text):
        cur = _norm_currency(match.group(1) or match.group(3) or match.group(5))
        if not cur:
            continue
        low = _parse_amount(match.group(2))
        high = _parse_amount(match.group(4))
        if low is None:
            continue
        low_i = int(low)
        high_i = int(high) if high is not None else low_i
        if high_i < low_i:
            low_i, high_i = high_i, low_i
        return low_i, high_i, cur
    return None, None, None


def convert_salary(
    amount: int | float | None,
    from_currency: str | None,
    to_currency: str | None = "EUR",
) -> int | None:
    """Convert a salary figure between CHF, EUR, USD, and GBP using deterministic rates."""
    if amount is None:
        return None
    src = _norm_currency(from_currency or "EUR") or "EUR"
    dst = _norm_currency(to_currency or "EUR") or "EUR"
    eur_val = float(amount) * _FX_TO_EUR.get(src, 1.0)
    dst_rate = _FX_TO_EUR.get(dst, 1.0)
    return int(round(eur_val / dst_rate))


def detect_job_language(job: dict[str, Any]) -> str:
    """Return 'de' if the job posting is primarily German, otherwise 'en'."""
    langs = [str(x).lower() for x in (job.get("languages") or [])]
    text = f"{job.get('title') or ''} {job.get('description') or ''}".lower()
    de_hits = sum(
        1
        for w in (
            " und ",
            " wir ",
            " mit ",
            " für ",
            " erfahrung ",
            " anforderungen ",
            " entwicklung ",
            " berufserfahrung ",
            " homeoffice ",
            " deutsch ",
        )
        if w in f" {text} "
    )
    if "de" in langs and ("en" not in langs or de_hits >= 2):
        return "de"
    if de_hits >= 3:
        return "de"
    return "en"
