"""Local factual CV parser (PDF and plain text). Never invents claims."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PdfReadError

# Curated technical and domain vocabulary matched strictly against CV text.
KNOWN_SKILLS: tuple[str, ...] = (
    "python",
    "fastapi",
    "django",
    "flask",
    "sql",
    "sqlite",
    "postgresql",
    "postgres",
    "mysql",
    "redis",
    "typescript",
    "javascript",
    "react",
    "next.js",
    "node.js",
    "go",
    "rust",
    "java",
    "kotlin",
    "swift",
    "docker",
    "kubernetes",
    "terraform",
    "aws",
    "gcp",
    "azure",
    "linux",
    "git",
    "ci/cd",
    "github actions",
    "playwright",
    "pytest",
    "ollama",
    "machine learning",
    "nlp",
    "data engineering",
    "graphql",
    "rest api",
    "microservices",
    "html",
    "css",
    "tailwind",
)

LANGUAGE_MARKERS: dict[str, tuple[str, ...]] = {
    "en": ("english", "englisch"),
    "de": ("german", "deutsch"),
    "fr": ("french", "französisch"),
    "es": ("spanish", "spanisch"),
    "fa": ("persian", "farsi"),
    "ar": ("arabic", "arabisch"),
    "nl": ("dutch", "niederländisch"),
}

ROLE_PATTERNS: tuple[str, ...] = (
    "software engineer",
    "backend engineer",
    "frontend engineer",
    "full stack engineer",
    "fullstack engineer",
    "platform engineer",
    "devops engineer",
    "site reliability engineer",
    "data engineer",
    "machine learning engineer",
    "product manager",
    "qa engineer",
    "security engineer",
    "solutions architect",
)


@dataclass(frozen=True)
class ParsedCV:
    raw_text: str
    skills: list[str]
    languages: list[str]
    target_roles: list[str]
    seniority: str
    headline: str


class PdfLimitError(ValueError):
    """Raised when a PDF exceeds page or extracted text limits."""


MAX_PDF_CHARS = 1_000_000


def extract_text_from_pdf(
    data: bytes, max_pages: int = 100, max_chars: int = MAX_PDF_CHARS
) -> str:
    """Extract plain text from a local PDF byte buffer (bounded pages and chars)."""
    try:
        reader = PdfReader(io.BytesIO(data))
    except PdfReadError as exc:
        raise ValueError(f"Invalid PDF file: {exc}") from exc
    if len(reader.pages) > max_pages:
        raise PdfLimitError(f"PDF has more than {max_pages} pages")
    parts: list[str] = []
    total = 0
    for page in reader.pages:
        chunk = page.extract_text() or ""
        total += len(chunk)
        if total > max_chars:
            raise PdfLimitError(f"Extracted PDF text exceeds {max_chars} characters")
        parts.append(chunk)
    return "\n".join(parts).strip()


_ROLE_WORDS = re.compile(
    r"\b(engineer|developer|manager|designer|analyst|architect|scientist|consultant|"
    r"administrator|specialist|lead|director)\b",
    re.I,
)


def _detect_seniority(text_lower: str) -> str:
    if re.search(r"\b(principal|staff|distinguished)\b", text_lower):
        return "staff"
    if re.search(r"\b(lead|senior|sr\.?)\b", text_lower):
        return "senior"
    if re.search(r"\b(junior|jr\.?|intern|working student|werkstudent)\b", text_lower):
        return "junior"
    return "mid"


def parse_cv_text(raw_text: str) -> ParsedCV:
    """Deterministically extract factual skills, languages, roles, and seniority from CV text."""
    cleaned = raw_text.strip()
    lower = cleaned.lower()

    skills: list[str] = []
    for skill in KNOWN_SKILLS:
        pattern = r"(?<![a-z0-9])" + re.escape(skill) + r"(?![a-z0-9])"
        if re.search(pattern, lower):
            skills.append(skill)

    languages: list[str] = []
    for code, markers in LANGUAGE_MARKERS.items():
        if any(re.search(rf"\b{re.escape(m)}\b", lower) for m in markers):
            languages.append(code)
    # Explicit "Languages: en, de" lines may use ISO codes instead of names.
    for line in re.findall(r"(?im)^\s*languages?\s*[:\-]\s*(.+)$", cleaned):
        for token in re.split(r"[,;/|]", line.lower()):
            code = token.strip().split(" ")[0]
            if code in LANGUAGE_MARKERS and code not in languages:
                languages.append(code)
    if not languages and cleaned:
        # Only infer English if the CV text itself contains common English prose words
        if re.search(r"\b(experience|skills|education|work|engineer)\b", lower):
            languages.append("en")

    target_roles: list[str] = []
    for role in ROLE_PATTERNS:
        if re.search(rf"\b{re.escape(role)}\b", lower):
            target_roles.append(role.title())

    seniority = _detect_seniority(lower)
    first_lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    headline = ""
    for line in first_lines[:6]:
        # The first line is usually the person's name: only accept role-like lines, skip PII.
        if "@" in line or re.search(r"\+?\d[\d\s\-()]{6,}", line):
            continue
        if 4 <= len(line) <= 100 and _ROLE_WORDS.search(line) and ":" not in line:
            headline = line
            break

    return ParsedCV(
        raw_text=cleaned,
        skills=skills,
        languages=languages,
        target_roles=target_roles,
        seniority=seniority,
        headline=headline,
    )
