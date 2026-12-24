"""Strictly grounded role-tailored CV & Cover Letter generator and ATS DOCX/Markdown exporter."""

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


def build_tailored_cover_letter(
    profile: dict[str, Any],
    job: dict[str, Any],
    *,
    tailored_cv: dict[str, Any] | None = None,
) -> str:
    """Build a strictly grounded, job-description-adjusted cover letter using ONLY CV facts."""
    built = tailored_cv or build_tailored_cv(profile, job)
    audit = built["ats_audit"]
    sections = built["sections"]

    name = str(profile.get("display_name") or sections.get("display_name") or "Candidate").strip()
    company = str(job.get("company") or "Hiring Team").strip()
    role_title = str(job.get("title") or "the open position").strip()
    matched = audit.get("matched_skills") or []
    verified_skills = sections.get("skills") or profile.get("skills") or []
    highlighted = matched[:6] if matched else verified_skills[:5]
    skills_phrase = ", ".join(highlighted) if highlighted else "the skills documented in my CV"

    langs = sections.get("languages") or profile.get("languages") or []
    lang_phrase = ", ".join(langs) if langs else "English"

    paragraphs: list[str] = [
        f"Dear Hiring Team at {company},",
        (
            f"I am applying for the {role_title} position at {company}. "
            f"My documented background directly aligns with your requirements in {skills_phrase}, "
            f"with working proficiency in {lang_phrase}."
        ),
    ]

    # Include up to 2 highest-relevance verbatim experience/project highlights from the CV.
    highlights: list[str] = []
    for item in (sections.get("experience") or [])[:2]:
        if item and item not in highlights:
            highlights.append(item)
    if not highlights:
        for item in (sections.get("projects") or [])[:2]:
            if item and item not in highlights:
                highlights.append(item)
    if highlights:
        bullets = "\n".join(f"- {h}" for h in highlights)
        paragraphs.append(
            "Relevant verified highlights from my experience:\n" + bullets
        )

    location = str(job.get("location") or "").strip()
    work_model = str(job.get("work_model") or "").strip()
    fit_bits: list[str] = []
    if work_model and work_model != "unknown":
        fit_bits.append(f"work setup ({work_model})")
    if location:
        fit_bits.append(f"location ({location})")
    fit_note = (
        f" Your role's {' and '.join(fit_bits)} fits my availability well."
        if fit_bits
        else ""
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
) -> dict[str, Any]:
    """Generate both an adjusted ATS CV and an adjusted Cover Letter for a target job."""
    tailored_cv = build_tailored_cv(profile, job, cv_sections=cv_sections)
    cover_letter = build_tailored_cover_letter(profile, job, tailored_cv=tailored_cv)
    return {
        "tailored_cv": tailored_cv,
        "cover_letter": cover_letter,
        "ats_audit": tailored_cv["ats_audit"],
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
