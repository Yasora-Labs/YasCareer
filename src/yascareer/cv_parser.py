"""Local factual CV parser (PDF, DOCX, and plain text). Never invents claims."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from typing import Any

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

_SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "summary": (
        "summary",
        "professional summary",
        "profile",
        "about",
        "about me",
        "profil",
        "kurzprofil",
        "objective",
    ),
    "experience": (
        "experience",
        "work experience",
        "professional experience",
        "employment",
        "career history",
        "berufserfahrung",
        "work history",
    ),
    "education": (
        "education",
        "academic background",
        "ausbildung",
        "studium",
        "bildungsweg",
    ),
    "skills": (
        "skills",
        "technical skills",
        "core competencies",
        "technologies",
        "tech stack",
        "kenntnisse",
        "fähigkeiten",
    ),
    "languages": ("languages", "sprachen"),
    "certifications": (
        "certifications",
        "certificates",
        "licenses",
        "zertifikate",
    ),
    "projects": ("projects", "selected projects", "projekte"),
}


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


class DocxLimitError(ValueError):
    """Raised when a DOCX exceeds uncompressed XML or extracted text limits."""


MAX_PDF_CHARS = 1_000_000
MAX_DOCX_CHARS = 1_000_000
MAX_DOCX_XML_BYTES = 20_000_000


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


def _local_tag(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _read_docx_xml(zf: zipfile.ZipFile, name: str, max_xml_bytes: int) -> ET.Element:
    info = zf.getinfo(name)
    if info.file_size > max_xml_bytes:
        raise DocxLimitError(f"DOCX XML entry {name} exceeds {max_xml_bytes} bytes")
    raw = zf.read(info)
    if len(raw) > max_xml_bytes:
        raise DocxLimitError(f"DOCX XML entry {name} exceeds {max_xml_bytes} bytes")
    head = raw[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in raw.lower():
        raise ValueError("DOCX XML with DOCTYPE or entity declarations is refused")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid DOCX XML in {name}: {exc}") from exc


def _paragraph_text(p_elem: ET.Element) -> str:
    tokens: list[str] = []
    for node in p_elem.iter():
        local = _local_tag(node.tag)
        if local == "t" and node.text:
            tokens.append(node.text)
        elif local == "tab":
            tokens.append("\t")
        elif local in ("br", "cr"):
            tokens.append("\n")
    return "".join(tokens).strip()


def extract_text_from_docx(
    data: bytes,
    max_chars: int = MAX_DOCX_CHARS,
    max_xml_bytes: int = MAX_DOCX_XML_BYTES,
) -> str:
    """Extract plain text from a local DOCX byte buffer using stdlib zipfile + ElementTree."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Invalid DOCX file: {exc}") from exc

    with zf:
        names = set(zf.namelist())
        if "word/document.xml" not in names:
            raise ValueError("Invalid DOCX file: missing word/document.xml")

        xml_parts = ["word/document.xml"]
        xml_parts.extend(
            sorted(
                n
                for n in names
                if re.fullmatch(r"word/(header|footer)\d*\.xml", n)
            )
        )

        lines: list[str] = []
        total = 0
        for part in xml_parts:
            root = _read_docx_xml(zf, part, max_xml_bytes)
            for node in root.iter():
                if _local_tag(node.tag) != "p":
                    continue
                line = _paragraph_text(node)
                if not line:
                    continue
                total += len(line)
                if total > max_chars:
                    raise DocxLimitError(
                        f"Extracted DOCX text exceeds {max_chars} characters"
                    )
                lines.append(line)
    return "\n".join(lines).strip()


def inspect_docx_layout(
    data: bytes, max_xml_bytes: int = MAX_DOCX_XML_BYTES
) -> dict[str, Any]:
    """Inspect DOCX XML for ATS-relevant layout risks (tables, drawings, columns, text boxes)."""
    meta: dict[str, Any] = {
        "source_format": "docx",
        "table_count": 0,
        "drawing_count": 0,
        "textbox_count": 0,
        "column_count": 1,
        "header_footer_parts": 0,
    }
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "word/document.xml" not in names:
                return meta
            meta["header_footer_parts"] = sum(
                1 for n in names if re.fullmatch(r"word/(header|footer)\d*\.xml", n)
            )
            root = _read_docx_xml(zf, "word/document.xml", max_xml_bytes)
            for node in root.iter():
                local = _local_tag(node.tag)
                if local == "tbl":
                    meta["table_count"] += 1
                elif local in ("drawing", "pict"):
                    meta["drawing_count"] += 1
                elif local == "txbxcontent":
                    meta["textbox_count"] += 1
                elif local == "cols":
                    for attr_k, attr_v in node.attrib.items():
                        if _local_tag(attr_k) == "num" and str(attr_v).isdigit():
                            meta["column_count"] = max(meta["column_count"], int(attr_v))
    except (zipfile.BadZipFile, ValueError, DocxLimitError):
        return meta
    return meta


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


def _match_section_heading(line: str) -> tuple[str | None, str]:
    """Return (section_key, trailing_inline_content) if line starts with a standard CV heading."""
    cleaned = re.sub(r"^#+\s*", "", line).strip()
    if not cleaned or len(cleaned) > 120:
        return None, ""
    if ":" in cleaned:
        left, right = cleaned.split(":", 1)
        left_norm = re.sub(r"[^a-zäöüß\s]", "", left.lower()).strip()
        for key, aliases in _SECTION_ALIASES.items():
            if left_norm in aliases:
                return key, right.strip()
    norm = re.sub(r"[^a-zäöüß\s]", "", cleaned.lower()).strip()
    for key, aliases in _SECTION_ALIASES.items():
        if norm in aliases:
            return key, ""
    return None, ""


def parse_cv_sections(raw_text: str) -> dict[str, Any]:
    """Deterministically split CV text into structured editable canonical sections."""
    cleaned = raw_text.strip()
    parsed = parse_cv_text(cleaned)
    buckets: dict[str, list[str]] = {
        "contact": [],
        "summary": [],
        "experience": [],
        "education": [],
        "skills": [],
        "languages": [],
        "certifications": [],
        "projects": [],
    }
    current = "contact"
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        sec, inline = _match_section_heading(line)
        if sec is not None:
            current = sec
            if inline:
                buckets[current].append(inline)
            continue
        buckets[current].append(line)

    def _clean_bullets(items: list[str]) -> list[str]:
        out: list[str] = []
        for item in items:
            stripped = re.sub(r"^[\-\*•·]\s*", "", item).strip()
            if stripped:
                out.append(stripped)
        return out

    return {
        "contact": buckets["contact"][:6],
        "headline": parsed.headline,
        "summary": " ".join(buckets["summary"]).strip(),
        "experience": _clean_bullets(buckets["experience"]),
        "education": _clean_bullets(buckets["education"]),
        "skills": list(parsed.skills),
        "languages": list(parsed.languages),
        "certifications": _clean_bullets(buckets["certifications"]),
        "projects": _clean_bullets(buckets["projects"]),
    }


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
