"""Offline tests for Visual CV Studio (design, photo, icons, A4 CV & Cover Letter HTML, UI)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from yascareer.app import create_app
from yascareer.cv_studio import (
    ALL_SECTIONS,
    ALLOWED_DENSITIES,
    ALLOWED_FONTS,
    DEFAULT_CV_DESIGN,
    ICON_SVGS,
    delete_cv_photo,
    get_cv_design,
    render_visual_cover_letter_html,
    render_visual_cv_html,
    save_cv_photo_bytes,
    update_cv_design,
)

# Valid minimal 1x1 PNG bytes
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_visual_cv_and_cover_letter_html_rendering_and_xss_safety() -> None:
    sections = {
        "display_name": "Elena <script>alert(1)</script> Muster",
        "headline": "Senior Java Engineer",
        "contact": ["elena@example.invalid", "Zurich, Switzerland"],
        "summary": "Backend engineer with 7 years in Java & Spring Boot.",
        "skills": ["Java", "Spring Boot", "PostgreSQL"],
        "experience": ["Led core API platform serving 2M req/day."],
        "education": ["M.Sc. Computer Science, ETH Zurich"],
        "languages": ["en", "de"],
    }
    design = {
        **DEFAULT_CV_DESIGN,
        "layout": "two_column",
        "accent_theme": "emerald",
        "font_family": "serif",
        "density": "compact",
        "language": "de",
        "photo_shape": "rounded",
        "show_photo": True,
        "photo_data_url": "data:image/png;base64," + base64.b64encode(_TINY_PNG).decode("ascii"),
    }
    doc = render_visual_cv_html(sections, design)
    assert "<script>" not in doc
    assert "&lt;script&gt;" in doc
    assert "cv-layout-two_column" in doc
    assert "cv-accent-emerald" in doc
    assert "cv-font-serif" in doc
    assert "cv-density-compact" in doc
    assert "cv-photo-rounded" in doc
    assert "Berufserfahrung" in doc
    assert "Kenntnisse" in doc
    assert "/static/cv-print.css" in doc

    single_doc = render_visual_cv_html(
        sections, {**design, "layout": "one_column", "language": "en"}
    )
    assert "cv-layout-one_column" in single_doc
    assert "Experience" in single_doc
    assert "cv-single" in single_doc

    letter_doc = render_visual_cover_letter_html(
        sections,
        design,
        cover_letter_text=(
            "Sehr geehrtes Recruiting-Team,\n\n"
            "Belegte Schwerpunkte:\n- Java & Spring Boot\n- PostgreSQL <img src=x>\n\n"
            "Mit freundlichen Grüßen\nElena Muster"
        ),
        company="AlpenBank AG",
        role_title="Senior Java Engineer",
        language="de",
    )
    assert "<script>" not in letter_doc
    assert "<img src=x>" not in letter_doc
    assert "cv-letter-sheet" in letter_doc
    assert "cv-accent-emerald" in letter_doc
    assert "cv-font-serif" in letter_doc
    assert "cv-density-compact" in letter_doc
    assert "Bewerbung als Senior Java Engineer" in letter_doc
    assert "<li>Java &amp; Spring Boot</li>" in letter_doc


def test_cv_studio_api_photo_design_exports_and_backup(tmp_path: Path) -> None:
    app = create_app(tmp_path / "studio.db")
    with TestClient(app) as client:
        # UI hooks and print CSS served cleanly
        html_res = client.get("/")
        assert html_res.status_code == 200
        for hook in (
            'id="cvStudioPanel"',
            'id="cvStudioPreview"',
            'id="cvDesignFont"',
            'id="cvDesignDensity"',
            'id="cvPhotoInput"',
            'id="cvWebcamStartBtn"',
            'id="cvSectionsOrderList"',
            'id="cvPrintVisualBtn"',
            "/static/cv-print.css",
        ):
            assert hook in html_res.text

        css_res = client.get("/static/cv-print.css")
        assert css_res.status_code == 200
        assert "@page" in css_res.text
        assert ".cv-letter-sheet" in css_res.text or ".cv-letter-meta" in css_res.text

        # Seed profile & sections
        client.post(
            "/api/profile/import-cv",
            data={
                "text": (
                    "Elena Muster\nSenior Java Engineer\n"
                    "elena@example.invalid | Zurich\n"
                    "Skills: Java, Spring Boot, PostgreSQL\n"
                    "Experience\n- Built Java APIs on PostgreSQL.\n"
                    "Languages: en, de\n"
                )
            },
        )
        client.put("/api/profile", json={"display_name": "Elena Muster", "country": "CH"})

        # Get default design metadata
        meta = client.get("/api/cv-studio/design").json()
        assert meta["design"]["layout"] == "two_column"
        assert meta["font_families"] == list(ALLOWED_FONTS)
        assert meta["densities"] == list(ALLOWED_DENSITIES)
        assert set(meta["icons"]) == set(ICON_SVGS.keys())
        assert meta["all_sections"] == list(ALL_SECTIONS)

        # Update layout, accent, font, density, order, sidebar placement, and icons
        reordered = [
            "experience",
            "summary",
            "skills",
            "projects",
            "education",
            "certifications",
            "languages",
        ]
        upd = client.put(
            "/api/cv-studio/design",
            json={
                "layout": "two_column",
                "accent_theme": "burgundy",
                "font_family": "humanist",
                "density": "spacious",
                "language": "de",
                "photo_shape": "square",
                "section_order": reordered,
                "sidebar_sections": ["skills", "languages"],
                "section_icons": {"experience": "star", "skills": "layers"},
            },
        )
        assert upd.status_code == 200
        d = upd.json()["design"]
        assert d["accent_theme"] == "burgundy"
        assert d["font_family"] == "humanist"
        assert d["density"] == "spacious"
        assert d["section_order"][0] == "experience"
        assert d["section_icons"]["experience"] == "star"

        # Invalid design values are rejected
        assert client.put("/api/cv-studio/design", json={"layout": "three_col"}).status_code == 400
        assert client.put("/api/cv-studio/design", json={"font_family": "comic"}).status_code == 400
        assert client.put("/api/cv-studio/design", json={"density": "huge"}).status_code == 400
        bad_icon = client.put(
            "/api/cv-studio/design", json={"section_icons": {"skills": "evil"}}
        )
        assert bad_icon.status_code == 400

        # Upload valid PNG photo and reject invalid non-image bytes
        bad_photo = client.post(
            "/api/cv-studio/photo",
            files={"file": ("evil.txt", b"not an image", "text/plain")},
        )
        assert bad_photo.status_code == 400

        ok_photo = client.post(
            "/api/cv-studio/photo",
            files={"file": ("avatar.png", _TINY_PNG, "image/png")},
        )
        assert ok_photo.status_code == 200
        assert ok_photo.json()["design"]["photo_data_url"].startswith("data:image/png;base64,")

        # Profile Visual A4 HTML export includes photo, theme, font, density, and German headings
        vis_prof = client.get("/api/profile/export.visual.html")
        assert vis_prof.status_code == 200
        assert 'href="/static/icons/icon.svg"' in vis_prof.text
        assert "Elena Muster" in vis_prof.text
        assert "cv-accent-burgundy" in vis_prof.text
        assert "cv-font-humanist" in vis_prof.text
        assert "cv-density-spacious" in vis_prof.text
        assert "cv-photo-square" in vis_prof.text
        assert "data:image/png;base64," in vis_prof.text
        assert "Berufserfahrung" in vis_prof.text

        # Revision + Application Visual A4 CV & Cover Letter HTML exports
        client.post("/api/demo/load")
        jobs = client.get("/api/jobs").json()
        pack = client.post(f"/api/jobs/{jobs[0]['id']}/prepare-pack", json={}).json()
        app_id = pack["application"]["id"]
        rev_id = pack["cv_revision"]["id"]

        vis_rev = client.get(f"/api/cv/revisions/{rev_id}/export.visual.html")
        assert vis_rev.status_code == 200
        assert "Elena Muster" in vis_rev.text

        vis_app = client.get(f"/api/applications/{app_id}/export.visual.html")
        assert vis_app.status_code == 200
        assert "Elena Muster" in vis_app.text

        vis_letter = client.get(f"/api/applications/{app_id}/cover-letter.visual.html")
        assert vis_letter.status_code == 200
        assert 'href="/static/icons/icon.svg"' in vis_letter.text
        assert "cv-letter-sheet" in vis_letter.text
        assert "cv-accent-burgundy" in vis_letter.text
        assert "Elena Muster" in vis_letter.text

        # Backup & restore preserves cv_design and photo
        backup = client.get("/api/backup/json").json()
        assert client.delete("/api/cv-studio/photo").json()["design"]["photo_data_url"] == ""
        assert client.post("/api/restore/json", json=backup).status_code == 200
        restored_design = get_cv_design(client.app.state.db)
        assert restored_design["photo_data_url"].startswith("data:image/png;base64,")
        assert restored_design["accent_theme"] == "burgundy"
        assert restored_design["font_family"] == "humanist"

        # Direct helper checks
        with pytest.raises(ValueError):
            save_cv_photo_bytes(client.app.state.db, b"")
        assert delete_cv_photo(client.app.state.db)["photo_data_url"] == ""
        upd_one = update_cv_design(client.app.state.db, {"layout": "one_column"})
        assert upd_one["layout"] == "one_column"
