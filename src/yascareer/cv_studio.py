"""Visual CV Studio: design config, photo handling, SVG icons, and A4 CV/Letter HTML render."""

from __future__ import annotations

import base64
import html
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from yascareer.db import utc_now
from yascareer.repository import record_event

CV_DESIGN_SETTINGS_KEY = "cv_design"
MAX_PHOTO_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_PHOTO_DATA_URL_CHARS = 3 * 1024 * 1024

ALLOWED_LAYOUTS = ("two_column", "one_column")
ALLOWED_ACCENTS = ("navy", "emerald", "burgundy", "slate", "lilac")
ALLOWED_LANGUAGES = ("auto", "en", "de")
ALLOWED_PHOTO_SHAPES = ("circle", "rounded", "square")
ALLOWED_FONTS = ("sans", "serif", "humanist")
ALLOWED_DENSITIES = ("comfortable", "compact", "spacious")
ALL_SECTIONS = (
    "summary",
    "experience",
    "projects",
    "skills",
    "education",
    "certifications",
    "languages",
)

ICON_SVGS: dict[str, str] = {
    "user": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="8" r="4"/>'
        '<path d="M4 20c1.6-3.5 4.4-5 8-5s6.4 1.5 8 5"/></svg>'
    ),
    "mail": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/>'
        '<path d="m3 7 9 6 9-6"/></svg>'
    ),
    "briefcase": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true"><rect x="3" y="7" width="18" height="13" rx="2"/>'
        '<path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>'
    ),
    "sparkles": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true">'
        '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8Z"/></svg>'
    ),
    "code": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true"><path d="m8 9-4 3 4 3"/>'
        '<path d="m16 9 4 3-4 3"/><path d="m14 6-4 12"/></svg>'
    ),
    "graduation": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true"><path d="m2 9 10-5 10 5-10 5-10-5Z"/>'
        '<path d="M6 11.5V16c0 1.5 2.7 3 6 3s6-1.5 6-3v-4.5"/></svg>'
    ),
    "award": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="9" r="5"/>'
        '<path d="M8.5 13.5 7 21l5-2.5L17 21l-1.5-7.5"/></svg>'
    ),
    "globe": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="12" r="9"/>'
        '<path d="M3 12h18"/><path d="M12 3a13 13 0 0 1 0 18"/>'
        '<path d="M12 3a13 13 0 0 0 0 18"/></svg>'
    ),
    "star": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true">'
        '<path d="m12 3 2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.8 6.1 21l1.2-6.5L2.5 9.9 9.1 9Z"/>'
        "</svg>"
    ),
    "layers": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true"><path d="m12 3 9 5-9 5-9-5 9-5Z"/>'
        '<path d="m3 13 9 5 9-5"/><path d="m3 17 9 5 9-5"/></svg>'
    ),
    "check": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="12" r="9"/>'
        '<path d="m8.5 12.5 2.5 2.5 4.5-5"/></svg>'
    ),
    "compass": (
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="12" r="9"/>'
        '<polygon points="16 8 14 14 8 16 10 10 16 8"/></svg>'
    ),
    "none": "",
}

DEFAULT_CV_DESIGN: dict[str, Any] = {
    "layout": "two_column",
    "accent_theme": "navy",
    "font_family": "sans",
    "density": "comfortable",
    "language": "auto",
    "show_photo": True,
    "photo_shape": "circle",
    "photo_data_url": "",
    "section_order": list(ALL_SECTIONS),
    "sidebar_sections": ["skills", "education", "certifications", "languages"],
    "section_icons": {
        "contact": "mail",
        "summary": "user",
        "skills": "sparkles",
        "experience": "briefcase",
        "projects": "code",
        "education": "graduation",
        "certifications": "award",
        "languages": "globe",
    },
}

_LABELS_BY_LANG: dict[str, dict[str, str]] = {
    "en": {
        "contact": "Contact",
        "summary": "Summary",
        "skills": "Skills",
        "experience": "Experience",
        "projects": "Projects",
        "education": "Education",
        "certifications": "Certifications",
        "languages": "Languages",
        "cover_letter": "Cover Letter",
        "subject_prefix": "Application for",
    },
    "de": {
        "contact": "Kontakt",
        "summary": "Kurzprofil",
        "skills": "Kenntnisse",
        "experience": "Berufserfahrung",
        "projects": "Projekte",
        "education": "Ausbildung",
        "certifications": "Zertifikate",
        "languages": "Sprachen",
        "cover_letter": "Anschreiben",
        "subject_prefix": "Bewerbung als",
    },
}


def _validate_photo_data_url(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        return ""
    if len(cleaned) > MAX_PHOTO_DATA_URL_CHARS:
        raise ValueError("Photo data URL exceeds 2 MB limit.")
    prefixes = (
        "data:image/png;base64,",
        "data:image/jpeg;base64,",
        "data:image/webp;base64,",
    )
    if not cleaned.startswith(prefixes):
        raise ValueError("Photo must be a PNG, JPEG, or WebP image.")
    return cleaned


def _detect_image_mime(raw: bytes) -> str:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("Unsupported image format. Upload PNG, JPEG, or WebP.")


def get_cv_design(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return persistent CV Studio design config merged with defaults."""
    cfg = {
        **DEFAULT_CV_DESIGN,
        "section_order": list(DEFAULT_CV_DESIGN["section_order"]),
        "sidebar_sections": list(DEFAULT_CV_DESIGN["sidebar_sections"]),
        "section_icons": dict(DEFAULT_CV_DESIGN["section_icons"]),
    }
    row = conn.execute(
        "SELECT value_json FROM app_settings WHERE key = ?",
        (CV_DESIGN_SETTINGS_KEY,),
    ).fetchone()
    if row is not None:
        try:
            stored = json.loads(row["value_json"])
            if isinstance(stored, dict):
                for key in (
                    "layout",
                    "accent_theme",
                    "font_family",
                    "density",
                    "language",
                    "show_photo",
                    "photo_shape",
                    "photo_data_url",
                ):
                    if key in stored:
                        cfg[key] = stored[key]
                if isinstance(stored.get("section_order"), list):
                    valid_order = [s for s in stored["section_order"] if s in ALL_SECTIONS]
                    for s in ALL_SECTIONS:
                        if s not in valid_order:
                            valid_order.append(s)
                    cfg["section_order"] = valid_order
                if isinstance(stored.get("sidebar_sections"), list):
                    cfg["sidebar_sections"] = [
                        s for s in stored["sidebar_sections"] if s in ALL_SECTIONS
                    ]
                if isinstance(stored.get("section_icons"), dict):
                    merged_icons = dict(DEFAULT_CV_DESIGN["section_icons"])
                    for k, v in stored["section_icons"].items():
                        if k in merged_icons and v in ICON_SVGS:
                            merged_icons[k] = v
                    cfg["section_icons"] = merged_icons
        except ValueError:
            pass
    return cfg


def update_cv_design(conn: sqlite3.Connection, updates: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist CV Studio design preferences."""
    cfg = get_cv_design(conn)
    if "layout" in updates and updates["layout"] is not None:
        val = str(updates["layout"]).strip()
        if val not in ALLOWED_LAYOUTS:
            raise ValueError(f"layout must be one of {ALLOWED_LAYOUTS}")
        cfg["layout"] = val
    if "accent_theme" in updates and updates["accent_theme"] is not None:
        val = str(updates["accent_theme"]).strip()
        if val not in ALLOWED_ACCENTS:
            raise ValueError(f"accent_theme must be one of {ALLOWED_ACCENTS}")
        cfg["accent_theme"] = val
    if "font_family" in updates and updates["font_family"] is not None:
        val = str(updates["font_family"]).strip()
        if val not in ALLOWED_FONTS:
            raise ValueError(f"font_family must be one of {ALLOWED_FONTS}")
        cfg["font_family"] = val
    if "density" in updates and updates["density"] is not None:
        val = str(updates["density"]).strip()
        if val not in ALLOWED_DENSITIES:
            raise ValueError(f"density must be one of {ALLOWED_DENSITIES}")
        cfg["density"] = val
    if "language" in updates and updates["language"] is not None:
        val = str(updates["language"]).strip().lower()
        if val not in ALLOWED_LANGUAGES:
            raise ValueError(f"language must be one of {ALLOWED_LANGUAGES}")
        cfg["language"] = val
    if "show_photo" in updates and updates["show_photo"] is not None:
        cfg["show_photo"] = bool(updates["show_photo"])
    if "photo_shape" in updates and updates["photo_shape"] is not None:
        val = str(updates["photo_shape"]).strip()
        if val not in ALLOWED_PHOTO_SHAPES:
            raise ValueError(f"photo_shape must be one of {ALLOWED_PHOTO_SHAPES}")
        cfg["photo_shape"] = val
    if "photo_data_url" in updates and updates["photo_data_url"] is not None:
        cfg["photo_data_url"] = _validate_photo_data_url(str(updates["photo_data_url"]))
    if "section_order" in updates and updates["section_order"] is not None:
        raw_order = [str(s) for s in updates["section_order"] if str(s) in ALL_SECTIONS]
        deduped = list(dict.fromkeys(raw_order))
        for s in ALL_SECTIONS:
            if s not in deduped:
                deduped.append(s)
        cfg["section_order"] = deduped
    if "sidebar_sections" in updates and updates["sidebar_sections"] is not None:
        raw_side = [str(s) for s in updates["sidebar_sections"] if str(s) in ALL_SECTIONS]
        cfg["sidebar_sections"] = list(dict.fromkeys(raw_side))
    if "section_icons" in updates and updates["section_icons"] is not None:
        icons = dict(cfg["section_icons"])
        for k, v in dict(updates["section_icons"]).items():
            if k in DEFAULT_CV_DESIGN["section_icons"]:
                if v not in ICON_SVGS:
                    raise ValueError(f"Unknown icon '{v}'")
                icons[k] = v
        cfg["section_icons"] = icons

    now = utc_now()
    with conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = excluded.updated_at
            """,
            (CV_DESIGN_SETTINGS_KEY, json.dumps(cfg), now),
        )
        record_event(conn, "profile", 1, "cv_design_updated", "Updated Visual CV Studio design")
    return cfg


def save_cv_photo_bytes(conn: sqlite3.Connection, raw: bytes) -> dict[str, Any]:
    """Validate raw image bytes (PNG/JPEG/WebP, <= 2MB) and store as a local data URL."""
    if not raw:
        raise ValueError("Photo file is empty.")
    if len(raw) > MAX_PHOTO_BYTES:
        raise ValueError("Photo file too large (max 2 MB).")
    mime = _detect_image_mime(raw)
    encoded = base64.b64encode(raw).decode("ascii")
    data_url = f"data:{mime};base64,{encoded}"
    return update_cv_design(conn, {"photo_data_url": data_url, "show_photo": True})


def delete_cv_photo(conn: sqlite3.Connection) -> dict[str, Any]:
    """Remove stored CV photo while keeping other design settings."""
    return update_cv_design(conn, {"photo_data_url": ""})


def get_cv_studio_metadata(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return current CV design plus allowed choices and SVG icon catalog."""
    return {
        "design": get_cv_design(conn),
        "layouts": list(ALLOWED_LAYOUTS),
        "accent_themes": list(ALLOWED_ACCENTS),
        "font_families": list(ALLOWED_FONTS),
        "densities": list(ALLOWED_DENSITIES),
        "languages": list(ALLOWED_LANGUAGES),
        "photo_shapes": list(ALLOWED_PHOTO_SHAPES),
        "all_sections": list(ALL_SECTIONS),
        "icons": list(ICON_SVGS.keys()),
        "icon_svgs": dict(ICON_SVGS),
    }


def _render_section_block(
    key: str,
    sections: dict[str, Any],
    labels: dict[str, str],
    icons: dict[str, str],
) -> str:
    icon_svg = ICON_SVGS.get(icons.get(key, "none"), "")
    label = html.escape(labels.get(key, key.title()))
    icon_span = f'<span class="cv-icon">{icon_svg}</span>' if icon_svg else ""

    if key == "summary":
        summary = str(sections.get("summary") or "").strip()
        if not summary:
            return ""
        return (
            f'<section class="cv-block" data-section="summary">'
            f"<h2>{icon_span}{label}</h2>"
            f"<p>{html.escape(summary)}</p></section>"
        )

    if key in ("skills", "languages"):
        items = [str(x).strip() for x in (sections.get(key) or []) if str(x).strip()]
        if not items:
            return ""
        chips = "".join(f'<span class="cv-tag">{html.escape(it)}</span>' for it in items)
        return (
            f'<section class="cv-block" data-section="{html.escape(key)}">'
            f"<h2>{icon_span}{label}</h2>"
            f'<div class="cv-tags">{chips}</div></section>'
        )

    items = [str(x).strip() for x in (sections.get(key) or []) if str(x).strip()]
    if not items:
        return ""
    lis = "".join(f"<li>{html.escape(it)}</li>" for it in items)
    return (
        f'<section class="cv-block" data-section="{html.escape(key)}">'
        f"<h2>{icon_span}{label}</h2>"
        f'<ul class="cv-list">{lis}</ul></section>'
    )


def _resolve_style_classes(design: dict[str, Any]) -> tuple[str, str, str, str]:
    layout = design.get("layout") if design.get("layout") in ALLOWED_LAYOUTS else "two_column"
    accent = (
        design.get("accent_theme") if design.get("accent_theme") in ALLOWED_ACCENTS else "navy"
    )
    font = design.get("font_family") if design.get("font_family") in ALLOWED_FONTS else "sans"
    density = (
        design.get("density") if design.get("density") in ALLOWED_DENSITIES else "comfortable"
    )
    return layout, accent, font, density


def render_visual_cv_html(
    sections: dict[str, Any],
    design: dict[str, Any],
    *,
    title: str = "Curriculum Vitae",
) -> str:
    """Render a standalone, CSP-compliant, print-ready A4 Visual CV HTML page."""
    layout, accent, font, density = _resolve_style_classes(design)
    pref_lang = str(design.get("language") or "auto").lower()
    doc_lang = (
        pref_lang
        if pref_lang in ("en", "de")
        else str(sections.get("document_language") or "en").lower()
    )
    labels = _LABELS_BY_LANG.get(doc_lang, _LABELS_BY_LANG["en"])
    icons = dict(DEFAULT_CV_DESIGN["section_icons"])
    icons.update(design.get("section_icons") or {})

    name = str(sections.get("display_name") or title or "Curriculum Vitae").strip()
    headline = str(sections.get("headline") or "").strip()
    contact = [
        str(c).strip()
        for c in (sections.get("contact") or [])
        if str(c).strip() and str(c).strip() not in (name, headline)
    ]

    photo_url = str(design.get("photo_data_url") or "").strip()
    show_photo = bool(design.get("show_photo")) and bool(photo_url)
    shape = (
        design.get("photo_shape")
        if design.get("photo_shape") in ALLOWED_PHOTO_SHAPES
        else "circle"
    )
    photo_html = ""
    if show_photo:
        photo_html = (
            f'<div class="cv-photo-wrap">'
            f'<img class="cv-photo cv-photo-{html.escape(shape)}" '
            f'src="{html.escape(photo_url, quote=True)}" alt="{html.escape(name)}" />'
            f"</div>"
        )

    contact_icon = ICON_SVGS.get(icons.get("contact", "mail"), "")
    contact_icon_span = f'<span class="cv-icon">{contact_icon}</span>' if contact_icon else ""
    contact_html = ""
    if contact:
        c_items = "".join(f"<li>{html.escape(c)}</li>" for c in contact)
        contact_html = (
            f'<section class="cv-block" data-section="contact">'
            f"<h2>{contact_icon_span}{html.escape(labels['contact'])}</h2>"
            f'<ul class="cv-contact-list">{c_items}</ul></section>'
        )

    order = [s for s in (design.get("section_order") or ALL_SECTIONS) if s in ALL_SECTIONS]
    sidebar_set = set(design.get("sidebar_sections") or [])

    if layout == "two_column":
        side_parts = [contact_html] if contact_html else []
        main_parts: list[str] = []
        for sec_key in order:
            block = _render_section_block(sec_key, sections, labels, icons)
            if not block:
                continue
            if sec_key in sidebar_set:
                side_parts.append(block)
            else:
                main_parts.append(block)
        body_html = (
            '<div class="cv-columns">'
            f'<aside class="cv-sidebar">{"".join(side_parts)}</aside>'
            f'<div class="cv-main">{"".join(main_parts)}</div>'
            "</div>"
        )
    else:
        single_parts = [contact_html] if contact_html else []
        for sec_key in order:
            block = _render_section_block(sec_key, sections, labels, icons)
            if block:
                single_parts.append(block)
        body_html = f'<div class="cv-single">{"".join(single_parts)}</div>'

    sheet_classes = (
        f"cv-sheet cv-layout-{html.escape(layout)} cv-accent-{html.escape(accent)} "
        f"cv-font-{html.escape(font)} cv-density-{html.escape(density)}"
    )
    return (
        "<!doctype html>\n"
        f'<html lang="{html.escape(doc_lang)}">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        '  <meta name="viewport"\n'
        '    content="width=device-width, initial-scale=1, viewport-fit=cover" />\n'
        f"  <title>{html.escape(name)} — Visual CV</title>\n"
        '  <link rel="icon" type="image/svg+xml" href="/static/icons/icon.svg" />\n'
        '  <link rel="stylesheet" href="/static/cv-print.css" />\n'
        "</head>\n"
        '<body class="cv-print-body">\n'
        '  <nav class="cv-back-bar no-print">'
        '<a class="cv-back-link" href="/">← Back to YasCareer</a></nav>\n'
        f'  <article class="{sheet_classes}">\n'
        '    <header class="cv-header">\n'
        f"      {photo_html}\n"
        '      <div class="cv-identity">\n'
        f"        <h1>{html.escape(name)}</h1>\n"
        + (f'        <p class="cv-headline">{html.escape(headline)}</p>\n' if headline else "")
        + "      </div>\n"
        "    </header>\n"
        f"    {body_html}\n"
        "  </article>\n"
        "</body>\n"
        "</html>\n"
    )


def _format_letter_body_html(text: str) -> str:
    """Convert plain-text cover letter paragraphs and '- ' bullets into safe HTML."""
    blocks = [b.strip() for b in text.replace("\r\n", "\n").split("\n\n") if b.strip()]
    parts: list[str] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        bullets = [ln[2:].strip() for ln in lines if ln.startswith(("- ", "• "))]
        if bullets and len(bullets) == len(lines):
            lis = "".join(f"<li>{html.escape(b)}</li>" for b in bullets)
            parts.append(f'<ul class="cv-list">{lis}</ul>')
        elif bullets:
            lead = [ln for ln in lines if not ln.startswith(("- ", "• "))]
            if lead:
                parts.append(f"<p>{'<br />'.join(html.escape(ln) for ln in lead)}</p>")
            lis = "".join(f"<li>{html.escape(b)}</li>" for b in bullets)
            parts.append(f'<ul class="cv-list">{lis}</ul>')
        else:
            parts.append(f"<p>{'<br />'.join(html.escape(ln) for ln in lines)}</p>")
    return "\n".join(parts)


def render_visual_cover_letter_html(
    sections: dict[str, Any],
    design: dict[str, Any],
    *,
    cover_letter_text: str,
    company: str = "",
    role_title: str = "",
    language: str | None = None,
) -> str:
    """Render a matching A4 Visual Cover Letter sharing the CV Studio header & theme."""
    _, accent, font, density = _resolve_style_classes(design)
    pref_lang = str(design.get("language") or "auto").lower()
    if language and language.lower() in ("en", "de"):
        doc_lang = language.lower()
    elif pref_lang in ("en", "de"):
        doc_lang = pref_lang
    else:
        low = cover_letter_text.lower()
        doc_lang = "de" if ("sehr geehrte" in low or "mit freundlichen" in low) else "en"
    labels = _LABELS_BY_LANG.get(doc_lang, _LABELS_BY_LANG["en"])

    name = str(sections.get("display_name") or "Candidate").strip()
    headline = str(sections.get("headline") or "").strip()
    contact = [
        str(c).strip()
        for c in (sections.get("contact") or [])
        if str(c).strip() and str(c).strip() not in (name, headline)
    ]

    photo_url = str(design.get("photo_data_url") or "").strip()
    show_photo = bool(design.get("show_photo")) and bool(photo_url)
    shape = (
        design.get("photo_shape")
        if design.get("photo_shape") in ALLOWED_PHOTO_SHAPES
        else "circle"
    )
    photo_html = ""
    if show_photo:
        photo_html = (
            f'<div class="cv-photo-wrap">'
            f'<img class="cv-photo cv-photo-{html.escape(shape)}" '
            f'src="{html.escape(photo_url, quote=True)}" alt="{html.escape(name)}" />'
            f"</div>"
        )

    contact_bar = ""
    if contact:
        joined = " · ".join(html.escape(c) for c in contact)
        contact_bar = f'<p class="cv-letter-contact-bar">{joined}</p>'

    today = datetime.now(timezone.utc).strftime("%d.%m.%Y" if doc_lang == "de" else "%Y-%m-%d")
    subject = ""
    if role_title:
        subject = f"{labels['subject_prefix']} {role_title}"
        if company:
            subject += f" — {company}"
    elif company:
        subject = f"{labels['cover_letter']} — {company}"

    body_html = _format_letter_body_html(cover_letter_text or "")
    sheet_classes = (
        f"cv-sheet cv-letter-sheet cv-accent-{html.escape(accent)} "
        f"cv-font-{html.escape(font)} cv-density-{html.escape(density)}"
    )
    return (
        "<!doctype html>\n"
        f'<html lang="{html.escape(doc_lang)}">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        '  <meta name="viewport"\n'
        '    content="width=device-width, initial-scale=1, viewport-fit=cover" />\n'
        f"  <title>{html.escape(name)} — {html.escape(labels['cover_letter'])}</title>\n"
        '  <link rel="icon" type="image/svg+xml" href="/static/icons/icon.svg" />\n'
        '  <link rel="stylesheet" href="/static/cv-print.css" />\n'
        "</head>\n"
        '<body class="cv-print-body">\n'
        '  <nav class="cv-back-bar no-print">'
        '<a class="cv-back-link" href="/">← Back to YasCareer</a></nav>\n'
        f'  <article class="{sheet_classes}">\n'
        '    <header class="cv-header">\n'
        f"      {photo_html}\n"
        '      <div class="cv-identity">\n'
        f"        <h1>{html.escape(name)}</h1>\n"
        + (f'        <p class="cv-headline">{html.escape(headline)}</p>\n' if headline else "")
        + (f"        {contact_bar}\n" if contact_bar else "")
        + "      </div>\n"
        "    </header>\n"
        '    <div class="cv-letter-meta">\n'
        f'      <div class="cv-letter-recipient">{html.escape(company)}</div>\n'
        f'      <div class="cv-letter-date">{html.escape(today)}</div>\n'
        "    </div>\n"
        + (f'    <h2 class="cv-letter-subject">{html.escape(subject)}</h2>\n' if subject else "")
        + f'    <div class="cv-letter-body">\n{body_html}\n    </div>\n'
        "  </article>\n"
        "</body>\n"
        "</html>\n"
    )
