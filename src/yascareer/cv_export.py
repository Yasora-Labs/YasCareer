"""Strictly grounded role-tailored CV generator and single-column ATS DOCX/Markdown exporter."""

from __future__ import annotations

import io
import zipfile
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from yascareer.ats_optimizer import (
    _contains_canonical,
    audit_cv_for_job,
    extract_job_keywords,
)
from yascareer.cv_parser import canonicalize_skill, parse_cv_sections


def _keyword_hits(text: str, keywords: list[str]) -> int:
    lower = text.lower()
    hits = 0
    for kw in keywords:
        if _contains_canonical(lower, kw):
            hits += 1
    return hits


def render_ats_markdown(sections: dict[str, Any], *, title: str = "Curriculum Vitae") -> str:
    """Render clean, single-column ATS-friendly Markdown/plain-text from canonical sections."""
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
        lines.extend(["", "## Summary", summary])

    skills = [str(s).strip() for s in (sections.get("skills") or []) if str(s).strip()]
    if skills:
        lines.extend(["", "## Skills", ", ".join(skills)])

    for heading, key in (
        ("Experience", "experience"),
        ("Projects", "projects"),
        ("Education", "education"),
        ("Certifications", "certifications"),
    ):
        items = [str(x).strip() for x in (sections.get(key) or []) if str(x).strip()]
        if items:
            lines.extend(["", f"## {heading}", *[f"- {item}" for item in items]])

    languages = [str(x).strip() for x in (sections.get("languages") or []) if str(x).strip()]
    if languages:
        lines.extend(["", "## Languages", ", ".join(languages)])

    return "\n".join(lines).strip() + "\n"


def build_tailored_cv(
    profile: dict[str, Any],
    job: dict[str, Any],
    *,
    cv_sections: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate a strictly grounded, role-tailored ATS-friendly CV draft.

    Never fabricates experience, employers, dates, or skills: it only reorders and
    highlights verified profile/CV facts to align with the target job.
    """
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

    # Order verified skills so job-relevant ones appear first.
    kw_set = set(job_keywords)
    matched_first = [s for s in verified_skills if canonicalize_skill(s) in kw_set]
    other_skills = [s for s in verified_skills if canonicalize_skill(s) not in kw_set]
    ordered_skills = matched_first + other_skills

    # Order experience and project bullets by keyword relevance (stable for ties).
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
        lines.extend(["", "SUMMARY", summary])
    if ordered_skills:
        lines.extend(["", "SKILLS", ", ".join(ordered_skills)])
    if ordered_experience:
        lines.extend(["", "EXPERIENCE", *[f"- {item}" for item in ordered_experience]])
    if ordered_projects:
        lines.extend(["", "PROJECTS", *[f"- {item}" for item in ordered_projects]])
    if education:
        lines.extend(["", "EDUCATION", *[f"- {item}" for item in education]])
    if certifications:
        lines.extend(["", "CERTIFICATIONS", *[f"- {item}" for item in certifications]])
    if languages:
        lines.extend(["", "LANGUAGES", ", ".join(languages)])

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
        "grounded": True,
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
        paragraphs.append(_w_paragraph("Summary", style="Heading2"))
        paragraphs.append(_w_paragraph(summary))

    skills = [str(s).strip() for s in (sections.get("skills") or []) if str(s).strip()]
    if skills:
        paragraphs.append(_w_paragraph("Skills", style="Heading2"))
        paragraphs.append(_w_paragraph(", ".join(skills)))

    for heading, key in (
        ("Experience", "experience"),
        ("Projects", "projects"),
        ("Education", "education"),
        ("Certifications", "certifications"),
    ):
        items = [str(x).strip() for x in (sections.get(key) or []) if str(x).strip()]
        if items:
            paragraphs.append(_w_paragraph(heading, style="Heading2"))
            for item in items:
                paragraphs.append(_w_paragraph(f"- {item}"))

    languages = [str(x).strip() for x in (sections.get("languages") or []) if str(x).strip()]
    if languages:
        paragraphs.append(_w_paragraph("Languages", style="Heading2"))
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
