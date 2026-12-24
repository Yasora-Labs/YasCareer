"""Local factual CV parser (PDF, DOCX, and plain text). Never invents claims."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from typing import Any

from pypdf import PdfReader
from pypdf.errors import PdfReadError

# Curated technical and domain vocabulary matched strictly against CV text.
KNOWN_SKILLS: tuple[str, ...] = (
    # Java / JVM ecosystem
    "java",
    "spring",
    "spring boot",
    "hibernate",
    "jpa",
    "maven",
    "gradle",
    "quarkus",
    "micronaut",
    "junit",
    "mockito",
    "jakarta ee",
    "jvm",
    "kotlin",
    "scala",
    "groovy",
    "tomcat",
    "netty",
    # Python ecosystem
    "python",
    "fastapi",
    "django",
    "flask",
    "pytest",
    "sqlalchemy",
    "pydantic",
    "celery",
    "pandas",
    "numpy",
    # JavaScript / TypeScript / Web
    "typescript",
    "javascript",
    "react",
    "next.js",
    "node.js",
    "angular",
    "vue",
    "svelte",
    "redux",
    "express",
    "nestjs",
    "html",
    "css",
    "tailwind",
    "webpack",
    "vite",
    "playwright",
    "cypress",
    "jest",
    # Systems, .NET, Mobile, Other languages
    "go",
    "rust",
    "c++",
    "c#",
    ".net",
    "asp.net",
    "swift",
    "swiftui",
    "android",
    "ios",
    "flutter",
    "react native",
    "jetpack compose",
    "ruby",
    "rails",
    "php",
    "laravel",
    "elixir",
    # Databases & Messaging
    "sql",
    "sqlite",
    "postgresql",
    "mysql",
    "oracle",
    "mssql",
    "mongodb",
    "redis",
    "cassandra",
    "dynamodb",
    "elasticsearch",
    "clickhouse",
    "neo4j",
    "kafka",
    "rabbitmq",
    "activemq",
    # Cloud, DevOps & Observability
    "docker",
    "kubernetes",
    "helm",
    "terraform",
    "ansible",
    "aws",
    "gcp",
    "azure",
    "linux",
    "git",
    "ci/cd",
    "github actions",
    "gitlab ci",
    "jenkins",
    "argo cd",
    "prometheus",
    "grafana",
    "datadog",
    "opentelemetry",
    "nginx",
    "istio",
    "serverless",
    # Data & ML / AI
    "machine learning",
    "deep learning",
    "nlp",
    "llm",
    "rag",
    "ollama",
    "pytorch",
    "tensorflow",
    "scikit-learn",
    "data engineering",
    "etl",
    "spark",
    "flink",
    "airflow",
    "dbt",
    "snowflake",
    "bigquery",
    "databricks",
    # Architecture, APIs, Security & Process
    "graphql",
    "rest api",
    "grpc",
    "protobuf",
    "openapi",
    "microservices",
    "event-driven",
    "ddd",
    "cqrs",
    "oauth2",
    "oidc",
    "jwt",
    "security",
    "tdd",
    "agile",
    "scrum",
    "kanban",
    "jira",
)

# Synonym / variant aliases mapped to canonical skill names in KNOWN_SKILLS.
SKILL_ALIASES: dict[str, str] = {
    "postgres": "postgresql",
    "psql": "postgresql",
    "springboot": "spring boot",
    "spring-boot": "spring boot",
    "spring framework": "spring",
    "jee": "jakarta ee",
    "java ee": "jakarta ee",
    "k8s": "kubernetes",
    "golang": "go",
    "js": "javascript",
    "ts": "typescript",
    "nodejs": "node.js",
    "node": "node.js",
    "reactjs": "react",
    "nextjs": "next.js",
    "vuejs": "vue",
    "vue.js": "vue",
    "angularjs": "angular",
    "tailwindcss": "tailwind",
    "cicd": "ci/cd",
    "ci-cd": "ci/cd",
    "dotnet": ".net",
    "csharp": "c#",
    "cpp": "c++",
    "restful": "rest api",
    "rest apis": "rest api",
    "restful api": "rest api",
    "apache kafka": "kafka",
    "apache spark": "spark",
    "apache airflow": "airflow",
    "argocd": "argo cd",
    "elastic": "elasticsearch",
    "mongo": "mongodb",
    "ms sql": "mssql",
    "sql server": "mssql",
    "domain-driven design": "ddd",
    "domain driven design": "ddd",
    "test-driven development": "tdd",
    "github-actions": "github actions",
    "gitlab-ci": "gitlab ci",
    "amazon web services": "aws",
    "google cloud": "gcp",
    "google cloud platform": "gcp",
    "microsoft azure": "azure",
    "sklearn": "scikit-learn",
}


def canonicalize_skill(skill: str) -> str:
    """Normalize a skill string using curated aliases."""
    norm = re.sub(r"\s+", " ", str(skill or "").strip().lower())
    return SKILL_ALIASES.get(norm, norm)


# Stack definitions: (stack_label, primary_search_term, anchor_skills)
STACK_DEFINITIONS: tuple[tuple[str, str, frozenset[str]], ...] = (
    (
        "Java / JVM Backend",
        "Java",
        frozenset(
            {
                "java",
                "spring",
                "spring boot",
                "hibernate",
                "jpa",
                "maven",
                "gradle",
                "quarkus",
                "micronaut",
                "jakarta ee",
                "jvm",
                "kotlin",
                "scala",
            }
        ),
    ),
    (
        "Python Backend",
        "Python",
        frozenset({"python", "fastapi", "django", "flask", "sqlalchemy", "pydantic", "celery"}),
    ),
    (
        "TypeScript / Full-Stack",
        "TypeScript",
        frozenset({"typescript", "javascript", "react", "next.js", "node.js", "angular", "vue"}),
    ),
    (
        "Cloud / DevOps / SRE",
        "DevOps",
        frozenset(
            {
                "kubernetes",
                "terraform",
                "ansible",
                "helm",
                "argo cd",
                "prometheus",
                "grafana",
                "aws",
                "gcp",
                "azure",
                "docker",
            }
        ),
    ),
    (
        "Data / ML Engineering",
        "Data Engineer",
        frozenset(
            {
                "machine learning",
                "deep learning",
                "pytorch",
                "tensorflow",
                "spark",
                "airflow",
                "dbt",
                "snowflake",
                "databricks",
                "data engineering",
                "etl",
                "llm",
                "rag",
            }
        ),
    ),
    (
        ".NET / C#",
        "C#",
        frozenset({"c#", ".net", "asp.net", "mssql"}),
    ),
    (
        "Go / Systems",
        "Golang",
        frozenset({"go", "grpc", "protobuf"}),
    ),
    (
        "Rust / Systems",
        "Rust",
        frozenset({"rust", "c++"}),
    ),
    (
        "Mobile Engineering",
        "Mobile",
        frozenset({"android", "ios", "swift", "swiftui", "flutter", "react native"}),
    ),
)


def detect_primary_stacks(skills: list[str], *, max_stacks: int = 3) -> list[dict[str, Any]]:
    """Infer primary tech stacks strictly from verified candidate skills."""
    canon = {canonicalize_skill(s) for s in skills if str(s).strip()}
    if not canon:
        return []
    scored: list[tuple[int, str, str, list[str]]] = []
    for label, search_term, anchors in STACK_DEFINITIONS:
        hits = sorted(canon & anchors)
        if not hits:
            continue
        # Require either the core language/anchor or 2+ ecosystem skills
        if len(hits) >= 2 or hits[0] in ("java", "python", "typescript", "go", "rust", "c#"):
            scored.append((len(hits), label, search_term, hits))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [
        {"stack": label, "search_term": term, "matched_skills": hits, "strength": count}
        for count, label, term, hits in scored[:max_stacks]
    ]


LANGUAGE_MARKERS: dict[str, tuple[str, ...]] = {
    "en": ("english", "englisch"),
    "de": ("german", "deutsch"),
    "fr": ("french", "französisch", "français", "francais"),
    "es": ("spanish", "spanisch", "español", "espanol"),
    "nl": ("dutch", "niederländisch", "nederlands"),
    "it": ("italian", "italienisch", "italiano"),
    "pt": ("portuguese", "portugiesisch", "português"),
    "pl": ("polish", "polnisch", "polski"),
    "sv": ("swedish", "schwedisch", "svenska"),
    "da": ("danish", "dänisch", "dansk"),
    "no": ("norwegian", "norwegisch", "norsk"),
    "tr": ("turkish", "türkisch", "türkçe"),
    "fa": ("persian", "farsi"),
    "ar": ("arabic", "arabisch"),
    "zh": ("chinese", "mandarin", "chinesisch"),
    "ja": ("japanese", "japanisch"),
    "ko": ("korean", "koreanisch"),
    "uk": ("ukrainian", "ukrainisch"),
    "ru": ("russian", "russisch"),
}

ROLE_PATTERNS: tuple[str, ...] = (
    "software engineer",
    "software developer",
    "softwareentwickler",
    "softwarearchitekt",
    "java developer",
    "java engineer",
    "java architect",
    "spring boot developer",
    "backend engineer",
    "backend developer",
    "backend entwickler",
    "frontend engineer",
    "frontend developer",
    "frontend entwickler",
    "full stack engineer",
    "fullstack engineer",
    "full stack developer",
    "fullstack entwickler",
    "platform engineer",
    "devops engineer",
    "cloud engineer",
    "cloud architect",
    "site reliability engineer",
    "data engineer",
    "data scientist",
    "machine learning engineer",
    "mlops engineer",
    "mobile engineer",
    "android developer",
    "ios developer",
    "embedded engineer",
    "product manager",
    "engineering manager",
    "tech lead",
    "qa engineer",
    "security engineer",
    "solutions architect",
    "enterprise architect",
    "scrum master",
)

_SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "summary": (
        "summary",
        "professional summary",
        "executive summary",
        "profile",
        "about",
        "about me",
        "profil",
        "kurzprofil",
        "über mich",
        "objective",
    ),
    "experience": (
        "experience",
        "work experience",
        "professional experience",
        "employment",
        "employment history",
        "career history",
        "berufserfahrung",
        "praxiserfahrung",
        "work history",
    ),
    "education": (
        "education",
        "academic background",
        "ausbildung",
        "studium",
        "bildungsweg",
        "hochschulbildung",
    ),
    "skills": (
        "skills",
        "technical skills",
        "core competencies",
        "technologies",
        "tech stack",
        "kenntnisse",
        "fachkenntnisse",
        "it-kenntnisse",
        "fähigkeiten",
    ),
    "languages": ("languages", "sprachen", "sprachkenntnisse"),
    "certifications": (
        "certifications",
        "certificates",
        "licenses",
        "licenses and certifications",
        "zertifikate",
        "weiterbildung",
    ),
    "projects": ("projects", "selected projects", "key projects", "projekte"),
}


@dataclass(frozen=True)
class ParsedCV:
    raw_text: str
    skills: list[str]
    languages: list[str]
    target_roles: list[str]
    seniority: str
    headline: str
    detected_stacks: list[str] = field(default_factory=list)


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
            sorted(n for n in names if re.fullmatch(r"word/(header|footer)\d*\.xml", n))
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
                    raise DocxLimitError(f"Extracted DOCX text exceeds {max_chars} characters")
                lines.append(line)
    return "\n".join(lines).strip()


def inspect_docx_layout(data: bytes, max_xml_bytes: int = MAX_DOCX_XML_BYTES) -> dict[str, Any]:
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
    r"\b(engineer|developer|entwickler|manager|designer|analyst|architect|architekt|"
    r"scientist|consultant|berater|administrator|specialist|lead|director)\b",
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
        left_norm = re.sub(r"[^a-zäöüß\-\s]", "", left.lower()).strip()
        for key, aliases in _SECTION_ALIASES.items():
            if left_norm in aliases:
                return key, right.strip()
    norm = re.sub(r"[^a-zäöüß\-\s]", "", cleaned.lower()).strip()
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
    """Deterministically extract factual skills, languages, roles, stacks, and seniority."""
    cleaned = raw_text.strip()
    lower = cleaned.lower()

    skills: list[str] = []
    seen_skills: set[str] = set()
    for skill in KNOWN_SKILLS:
        pattern = r"(?<![a-z0-9])" + re.escape(skill) + r"(?![a-z0-9])"
        if re.search(pattern, lower) and skill not in seen_skills:
            seen_skills.add(skill)
            skills.append(skill)

    for alias, canonical in SKILL_ALIASES.items():
        if canonical in seen_skills:
            continue
        pattern = r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])"
        if re.search(pattern, lower):
            seen_skills.add(canonical)
            skills.append(canonical)

    languages: list[str] = []
    for code, markers in LANGUAGE_MARKERS.items():
        if any(re.search(rf"\b{re.escape(m)}\b", lower) for m in markers):
            languages.append(code)
    # Explicit "Languages: en, de" or "Sprachen: de, en" lines may use ISO codes.
    for line in re.findall(r"(?im)^\s*(?:languages?|sprachen)\s*[:\-]\s*(.+)$", cleaned):
        for token in re.split(r"[,;/|]", line.lower()):
            code = token.strip().split(" ")[0]
            if code in LANGUAGE_MARKERS and code not in languages:
                languages.append(code)
    if not languages and cleaned:
        if re.search(r"\b(experience|skills|education|work|engineer)\b", lower):
            languages.append("en")
        elif re.search(r"\b(berufserfahrung|kenntnisse|ausbildung|entwickler)\b", lower):
            languages.append("de")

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

    stacks = [item["stack"] for item in detect_primary_stacks(skills)]

    return ParsedCV(
        raw_text=cleaned,
        skills=skills,
        languages=languages,
        target_roles=target_roles,
        seniority=seniority,
        headline=headline,
        detected_stacks=stacks,
    )
