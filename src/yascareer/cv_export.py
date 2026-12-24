"""Strictly grounded role-tailored CV & Cover Letter generator and ATS DOCX/PDF/MD exporter."""

from __future__ import annotations

import io
import textwrap
import zipfile
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from yascareer.ats_optimizer import (
    _contains_canonical,
    audit_cv_for_job,
    extract_job_keywords,
)
from yascareer.cv_parser import canonicalize_skill, parse_cv_sections
from yascareer.precision import detect_job_language

_HEADINGS_BY_LANG: dict[str, dict[str, str]] = {
    "en": {
        "summary": "Summary",
        "skills": "Skills",
        "experience": "Experience",
        "projects": "Projects",
        "education": "Education",
        "certifications": "Certifications",
        "languages": "Languages",
    },
    "de": {
        "summary": "Kurzprofil",
        "skills": "Kenntnisse",
        "experience": "Berufserfahrung",
        "projects": "Projekte",
        "education": "Ausbildung",
        "certifications": "Zertifikate",
        "languages": "Sprachen",
    },
}


def _headings(lang: str | None) -> dict[str, str]:
    return _HEADINGS_BY_LANG.get((lang or "en").lower(), _HEADINGS_BY_LANG["en"])


def _keyword_hits(text: str, keywords: list[str]) -> int:
    lower = text.lower()
    hits = 0
    for kw in keywords:
        if _contains_canonical(lower, kw):
            hits += 1
    return hits


def render_ats_markdown(sections: dict[str, Any], *, title: str = "Curriculum Vitae") -> str:
    """Render clean, single-column ATS-friendly Markdown/plain-text from canonical sections."""
    h = _headings(str(sections.get("document_language") or "en"))
    name = str(sections.get("display_name") or title or "Curriculum Vitae").strip()
    headline = str(sections.get("headline") or "").strip()
    contact = [
        str(c).strip()
        for c in (sections.get("contact") or [])
        if str(c).strip() and str(c).strip() not in (name, headline)
    ]

    lines: list[str] = [f"# {name}"]
    if headline:
        lines.append(headline)
    if contact:
        lines.append(" | ".join(contact))

    summary = str(sections.get("summary") or "").strip()
    if summary:
        lines.extend(["", f"## {h['summary']}", summary])

    skills = [str(s).strip() for s in (sections.get("skills") or []) if str(s).strip()]
    if skills:
        lines.extend(["", f"## {h['skills']}", ", ".join(skills)])

    for key in ("experience", "projects", "education", "certifications"):
        items = [str(x).strip() for x in (sections.get(key) or []) if str(x).strip()]
        if items:
            lines.extend(["", f"## {h[key]}", *[f"- {item}" for item in items]])

    languages = [str(x).strip() for x in (sections.get("languages") or []) if str(x).strip()]
    if languages:
        lines.extend(["", f"## {h['languages']}", ", ".join(languages)])

    return "\n".join(lines).strip() + "\n"


def _pdf_escape(text: str) -> str:
    latin = text.encode("latin-1", errors="replace").decode("latin-1")
    return latin.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_ats_pdf(sections: dict[str, Any], *, title: str = "Curriculum Vitae") -> bytes:
    """Render a clean, single-column ATS-friendly PDF with pure stdlib (zero external deps)."""
    h = _headings(str(sections.get("document_language") or "en"))
    name = str(sections.get("display_name") or title or "Curriculum Vitae").strip()
    headline = str(sections.get("headline") or "").strip()
    contact = [
        str(c).strip()
        for c in (sections.get("contact") or [])
        if str(c).strip() and str(c).strip() not in (name, headline)
    ]

    rows: list[tuple[str, str]] = [("h1", name)]
    if headline:
        rows.append(("body", headline))
    if contact:
        rows.append(("body", " | ".join(contact)))

    summary = str(sections.get("summary") or "").strip()
    if summary:
        rows.append(("h2", h["summary"]))
        for ln in textwrap.wrap(summary, width=88):
            rows.append(("body", ln))

    skills = [str(s).strip() for s in (sections.get("skills") or []) if str(s).strip()]
    if skills:
        rows.append(("h2", h["skills"]))
        for ln in textwrap.wrap(", ".join(skills), width=88):
            rows.append(("body", ln))

    for key in ("experience", "projects", "education", "certifications"):
        items = [str(x).strip() for x in (sections.get(key) or []) if str(x).strip()]
        if items:
            rows.append(("h2", h[key]))
            for item in items:
                wrapped = textwrap.wrap(item, width=84) or [item]
                rows.append(("body", f"- {wrapped[0]}"))
                for cont in wrapped[1:]:
                    rows.append(("body", f"  {cont}"))

    languages = [str(x).strip() for x in (sections.get("languages") or []) if str(x).strip()]
    if languages:
        rows.append(("h2", h["languages"]))
        rows.append(("body", ", ".join(languages)))

    # Paginate A4 (595 x 842 pt)
    pages_ops: list[list[str]] = [[]]
    y = 790
    for kind, text in rows:
        step = 22 if kind == "h1" else (18 if kind == "h2" else 14)
        if kind == "h2":
            y -= 6
        if y - step < 54:
            pages_ops.append([])
            y = 790
        font = "/F2" if kind in ("h1", "h2") else "/F1"
        size = 16 if kind == "h1" else (12 if kind == "h2" else 10)
        pages_ops[-1].append(f"BT {font} {size} Tf 50 {y} Td ({_pdf_escape(text)}) Tj ET")
        y -= step

    # Assemble minimal valid PDF 1.4
    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: F1 Helvetica, 4: F2 Helvetica-Bold
    page_ids: list[int] = []
    content_ids: list[int] = []
    next_id = 5
    for _ in pages_ops:
        page_ids.append(next_id)
        content_ids.append(next_id + 1)
        next_id += 2

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>\nendobj\n".encode()
    )
    objects.append(
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>\nendobj\n"
    )
    objects.append(
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold "
        b"/Encoding /WinAnsiEncoding >>\nendobj\n"
    )
    for pid, cid, ops in zip(page_ids, content_ids, pages_ops):
        stream = "\n".join(ops).encode("latin-1", errors="replace")
        objects.append(
            (
                f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {cid} 0 R >>\nendobj\n"
            ).encode()
        )
        objects.append(
            f"{cid} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode()
            + stream
            + b"\nendstream\nendobj\n"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return bytes(out)


def build_tailored_cv(
    profile: dict[str, Any],
    job: dict[str, Any],
    *,
    cv_sections: dict[str, Any] | None = None,
    language: str | None = None,
) -> dict[str, Any]:
    """Generate a strictly grounded, bilingual-aware ATS-friendly CV draft."""
    doc_lang = (language or detect_job_language(job)).lower()
    h = _headings(doc_lang)
    raw_cv = str(profile.get("raw_cv_text") or "").strip()
    base_sections = dict(
        cv_sections
        or profile.get("cv_sections")
        or (parse_cv_sections(raw_cv) if raw_cv else {})
    )

    job_keywords = extract_job_keywords(job)
    verified_skills: list[str] = []
    seen_skills: set[str] = set()
    for sk in [*(profile.get("skills") or []), *(base_sections.get("skills") or [])]:
        clean = str(sk).strip()
        canon = canonicalize_skill(clean)
        if clean and canon not in seen_skills:
            seen_skills.add(canon)
            verified_skills.append(clean)

    kw_set = set(job_keywords)
    matched_first = [s for s in verified_skills if canonicalize_skill(s) in kw_set]
    other_skills = [s for s in verified_skills if canonicalize_skill(s) not in kw_set]
    ordered_skills = matched_first + other_skills

    experience = [
        str(x).strip() for x in (base_sections.get("experience") or []) if str(x).strip()
    ]
    ordered_experience = sorted(
        experience,
        key=lambda line: _keyword_hits(line, job_keywords),
        reverse=True,
    )
    projects = [str(x).strip() for x in (base_sections.get("projects") or []) if str(x).strip()]
    ordered_projects = sorted(
        projects,
        key=lambda line: _keyword_hits(line, job_keywords),
        reverse=True,
    )
    education = [str(x).strip() for x in (base_sections.get("education") or []) if str(x).strip()]
    certifications = [
        str(x).strip() for x in (base_sections.get("certifications") or []) if str(x).strip()
    ]
    raw_langs = profile.get("languages") or base_sections.get("languages") or []
    languages = [str(x).strip() for x in raw_langs if str(x).strip()]

    name = str(profile.get("display_name") or "Candidate").strip() or "Candidate"
    headline = str(profile.get("headline") or base_sections.get("headline") or "").strip()
    base_summary = str(base_sections.get("summary") or profile.get("summary") or "").strip()

    if base_summary:
        summary = base_summary
    elif matched_first:
        if doc_lang == "de":
            summary = (
                f"{headline or 'Kandidat'} mit belegter Erfahrung in "
                f"{', '.join(matched_first[:6])}."
            )
        else:
            summary = (
                f"{headline or 'Candidate'} with documented experience in "
                f"{', '.join(matched_first[:6])}."
            )
    elif ordered_skills:
        summary = (
            f"{headline or 'Candidate'} with documented skills in "
            f"{', '.join(ordered_skills[:6])}."
        )
    else:
        summary = headline

    tailored_sections: dict[str, Any] = {
        "display_name": name,
        "headline": headline,
        "document_language": doc_lang,
        "target_role": f"{job.get('title') or ''} at {job.get('company') or ''}".strip(),
        "contact": [str(x).strip() for x in (base_sections.get("contact") or []) if str(x).strip()],
        "summary": summary,
        "skills": ordered_skills,
        "experience": ordered_experience,
        "projects": ordered_projects,
        "education": education,
        "certifications": certifications,
        "languages": languages,
    }

    lines: list[str] = [name]
    if headline:
        lines.append(headline)
    if tailored_sections["contact"]:
        contact_line = " | ".join(
            c for c in tailored_sections["contact"] if c != name and c != headline
        )
        if contact_line:
            lines.append(contact_line)

    if summary:
        lines.extend(["", h["summary"].upper(), summary])
    if ordered_skills:
        lines.extend(["", h["skills"].upper(), ", ".join(ordered_skills)])
    if ordered_experience:
        lines.extend(["", h["experience"].upper(), *[f"- {item}" for item in ordered_experience]])
    if ordered_projects:
        lines.extend(["", h["projects"].upper(), *[f"- {item}" for item in ordered_projects]])
    if education:
        lines.extend(["", h["education"].upper(), *[f"- {item}" for item in education]])
    if certifications:
        lines.extend(["", h["certifications"].upper(), *[f"- {item}" for item in certifications]])
    if languages:
        lines.extend(["", h["languages"].upper(), ", ".join(languages)])

    tailored_text = "\n".join(lines).strip()
    audit = audit_cv_for_job(
        profile,
        job,
        cv_text=tailored_text,
        cv_sections=tailored_sections,
        layout_meta={
            "source_format": "docx",
            "table_count": 0,
            "drawing_count": 0,
            "textbox_count": 0,
            "column_count": 1,
        },
    )
    return {
        "tailored_text": tailored_text,
        "sections": tailored_sections,
        "ats_audit": audit,
        "language": doc_lang,
        "grounded": True,
    }


def build_tailored_cover_letter(
    profile: dict[str, Any],
    job: dict[str, Any],
    *,
    tailored_cv: dict[str, Any] | None = None,
    language: str | None = None,
) -> str:
    """Build a strictly grounded, bilingual (DE/EN) job-adjusted cover letter using CV facts."""
    lang = (language or detect_job_language(job)).lower()
    built = tailored_cv or build_tailored_cv(profile, job, language=lang)
    audit = built["ats_audit"]
    sections = built["sections"]

    name = str(profile.get("display_name") or sections.get("display_name") or "Candidate").strip()
    company = str(job.get("company") or "Hiring Team").strip()
    role_title = str(job.get("title") or "the open position").strip()
    matched = audit.get("matched_skills") or []
    verified_skills = sections.get("skills") or profile.get("skills") or []
    highlighted = matched[:6] if matched else verified_skills[:5]
    langs = sections.get("languages") or profile.get("languages") or []
    lang_phrase = ", ".join(langs) if langs else "English"

    highlights: list[str] = []
    for item in (sections.get("experience") or [])[:2]:
        if item and item not in highlights:
            highlights.append(item)
    if not highlights:
        for item in (sections.get("projects") or [])[:2]:
            if item and item not in highlights:
                highlights.append(item)

    if lang == "de":
        skills_phrase = (
            ", ".join(highlighted) if highlighted else "meinen dokumentierten Kenntnissen"
        )
        paragraphs: list[str] = [
            f"Sehr geehrtes Recruiting-Team bei {company},",
            (
                f"hiermit bewerbe ich mich auf die Position als {role_title} bei {company}. "
                f"Mein dokumentierter Hintergrund deckt relevante Schwerpunkte in {skills_phrase} "
                f"ab (Arbeitssprachen: {lang_phrase})."
            ),
        ]
        if highlights:
            bullets = "\n".join(f"- {h}" for h in highlights)
            paragraphs.append("Ausgewählte, belegte Erfahrungen aus meinem Lebenslauf:\n" + bullets)
        paragraphs.append(
            "Über ein persönliches Gespräch freue ich mich, um zu zeigen, wie meine "
            "belegte Erfahrung Ihr Team unterstützen kann."
        )
        paragraphs.append(f"Mit freundlichen Grüßen\n{name}")
        return "\n\n".join(paragraphs)

    skills_phrase = ", ".join(highlighted) if highlighted else "the skills documented in my CV"
    paragraphs = [
        f"Dear Hiring Team at {company},",
        (
            f"I am applying for the {role_title} position at {company}. "
            f"My documented background directly aligns with your requirements in {skills_phrase}, "
            f"with working proficiency in {lang_phrase}."
        ),
    ]
    if highlights:
        bullets = "\n".join(f"- {h}" for h in highlights)
        paragraphs.append("Relevant verified highlights from my experience:\n" + bullets)

    location = str(job.get("location") or "").strip()
    work_model = str(job.get("work_model") or "").strip()
    fit_bits: list[str] = []
    if work_model and work_model != "unknown":
        fit_bits.append(f"work setup ({work_model})")
    if location:
        fit_bits.append(f"location ({location})")
    fit_note = (
        f" Your role's {' and '.join(fit_bits)} fits my availability well." if fit_bits else ""
    )

    paragraphs.append(
        "I would welcome the opportunity to discuss how my factual experience can contribute to "
        f"your team.{fit_note}"
    )
    paragraphs.append(f"Sincerely,\n{name}")
    return "\n\n".join(paragraphs)


def build_tailored_application_pack(
    profile: dict[str, Any],
    job: dict[str, Any],
    *,
    cv_sections: dict[str, Any] | None = None,
    language: str | None = None,
) -> dict[str, Any]:
    """Generate both an adjusted ATS CV and an adjusted Cover Letter for a target job."""
    lang = (language or detect_job_language(job)).lower()
    tailored_cv = build_tailored_cv(profile, job, cv_sections=cv_sections, language=lang)
    cover_letter = build_tailored_cover_letter(
        profile, job, tailored_cv=tailored_cv, language=lang
    )
    return {
        "tailored_cv": tailored_cv,
        "cover_letter": cover_letter,
        "ats_audit": tailored_cv["ats_audit"],
        "language": lang,
    }


_CONTENT_TYPES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels"
    ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml"
    ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml"
    ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>
"""

_RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
    Target="word/document.xml"/>
</Relationships>
"""

_DOC_RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"
    Target="styles.xml"/>
</Relationships>
"""

_STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:rPr>
      <w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>
      <w:sz w:val="22"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/>
    <w:rPr>
      <w:b/>
      <w:sz w:val="32"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading2">
    <w:name w:val="heading 2"/>
    <w:basedOn w:val="Normal"/>
    <w:rPr>
      <w:b/>
      <w:sz w:val="24"/>
    </w:rPr>
  </w:style>
</w:styles>
"""


def _w_paragraph(text: str, *, style: str | None = None) -> str:
    safe = xml_escape(text)
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{safe}</w:t></w:r></w:p>'


def render_ats_docx(sections: dict[str, Any], *, title: str = "Curriculum Vitae") -> bytes:
    """Render a clean, single-column ATS-friendly DOCX file using stdlib zipfile + XML."""
    h = _headings(str(sections.get("document_language") or "en"))
    paragraphs: list[str] = []
    name = str(sections.get("display_name") or title or "Curriculum Vitae").strip()
    paragraphs.append(_w_paragraph(name, style="Heading1"))

    headline = str(sections.get("headline") or "").strip()
    if headline:
        paragraphs.append(_w_paragraph(headline))

    contact = [
        str(c).strip()
        for c in (sections.get("contact") or [])
        if str(c).strip() and str(c).strip() not in (name, headline)
    ]
    if contact:
        paragraphs.append(_w_paragraph(" | ".join(contact)))

    summary = str(sections.get("summary") or "").strip()
    if summary:
        paragraphs.append(_w_paragraph(h["summary"], style="Heading2"))
        paragraphs.append(_w_paragraph(summary))

    skills = [str(s).strip() for s in (sections.get("skills") or []) if str(s).strip()]
    if skills:
        paragraphs.append(_w_paragraph(h["skills"], style="Heading2"))
        paragraphs.append(_w_paragraph(", ".join(skills)))

    for key in ("experience", "projects", "education", "certifications"):
        items = [str(x).strip() for x in (sections.get(key) or []) if str(x).strip()]
        if items:
            paragraphs.append(_w_paragraph(h[key], style="Heading2"))
            for item in items:
                paragraphs.append(_w_paragraph(f"- {item}"))

    languages = [str(x).strip() for x in (sections.get("languages") or []) if str(x).strip()]
    if languages:
        paragraphs.append(_w_paragraph(h["languages"], style="Heading2"))
        paragraphs.append(_w_paragraph(", ".join(languages)))

    body_xml = "".join(paragraphs)
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body_xml}"
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1080" w:right="1080" w:bottom="1080" w:left="1080"/>'
        '<w:cols w:num="1"/></w:sectPr>'
        "</w:body></w:document>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES_XML)
        zf.writestr("_rels/.rels", _RELS_XML)
        zf.writestr("word/_rels/document.xml.rels", _DOC_RELS_XML)
        zf.writestr("word/styles.xml", _STYLES_XML)
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()
