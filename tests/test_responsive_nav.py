"""Regression: floating top bar on wide screens, bottom bar on small ones; no text-direction UI."""
import re
from pathlib import Path

STATIC = Path(__file__).parents[1] / "src/yascareer/static"
CSS = (STATIC / "styles.css").read_text()


def _block(css: str, start: str) -> str:
    i = css.index(start)
    depth, j = 0, css.index("{", i)
    for k in range(j, len(css)):
        depth += {"{": 1, "}": -1}.get(css[k], 0)
        if depth == 0:
            return css[j + 1:k]
    raise AssertionError(start)


def test_wide_nav_is_floating_top_bar():
    side = _block(CSS, "\n.sidebar {")
    assert "position: fixed" in side and "top: 12px" in side and "flex-direction" not in side
    assert "border-radius: 999px" in side and "width: fit-content" in side  # centred glass pill


def test_page_matches_yasmemora_scale():
    assert re.search(r"--radius: 28px", CSS)
    assert "font-size: 32px" in _block(CSS, "\nh1 {")
    assert "max-width: 1120px" in _block(CSS, ".app-shell {")
    assert "#0c1424" in CSS  # navy-grey Midnight neutral from the owner reference


def test_reduced_motion_is_honoured_and_app_css_adds_no_motion():
    base = (STATIC / "yds/base.css").read_text()
    assert "prefers-reduced-motion: reduce" in base and "transition-duration: 0.01ms" in base
    assert not re.search(r"\b(animation|transition)\s*:", CSS)


def test_small_screen_nav_is_bottom_bar():
    small = _block(CSS, "@media (max-width: 900px)")
    nav = _block(small, ".nav-list {")
    assert "position: fixed" in nav and "bottom: calc(12px" in nav  # floating, not edge-to-edge
    assert "border-radius: 999px" in nav and "backdrop-filter" in nav
    assert re.search(r"padding: 72px 16px calc\(104px", small)  # room for the pill
    scrim = _block(small, "body::after {")
    assert "position: fixed" in scrim and "bottom: 0" in scrim and "pointer-events: none" in scrim


def test_layout_uses_logical_properties():
    pat = r"(?<![\w-])(margin|padding)-(left|right)\s*:|(?<![\w-])(left|right)\s*:"
    assert not re.search(pat, CSS)


def test_ui_never_mentions_text_direction():
    html = (STATIC / "index.html").read_text()
    visible = re.sub(r"<[^>]+>", " ", html)  # attributes such as dir="ltr" are not shown
    js = (STATIC / "app.js").read_text()
    assert not re.search(r"\b(RTL|LTR)\b|text direction", visible, re.I)
    assert not re.search(r"Dir:|dirToggle|setDir|Text direction", html + js)


def test_longest_tab_label_has_short_form_on_narrow_phones():
    html = (STATIC / "index.html").read_text()
    assert 'aria-label="Applications"' in html and 'data-short="Apps"' in html
    narrow = _block(CSS, "@media (max-width: 430px)")
    assert "attr(data-short)" in narrow
