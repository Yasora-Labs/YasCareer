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


def test_small_screen_nav_is_bottom_bar():
    small = _block(CSS, "@media (max-width: 900px)")
    nav = _block(small, ".nav-list {")
    assert "position: fixed" in nav and "bottom: 0" in nav
    assert "inset-inline: 0" in nav
    assert re.search(r"padding: 72px 12px calc\(84px", small)  # room for the bar


def test_layout_uses_logical_properties():
    assert not re.search(r"(?<![\w-])(margin|padding)-(left|right)\s*:|(?<![\w-])(left|right)\s*:", CSS)


def test_ui_never_mentions_text_direction():
    html = (STATIC / "index.html").read_text()
    visible = re.sub(r"<[^>]+>", " ", html)  # attributes such as dir="ltr" are not shown
    js = (STATIC / "app.js").read_text()
    assert not re.search(r"\b(RTL|LTR)\b|text direction", visible, re.I)
    assert not re.search(r"Dir:|dirToggle|setDir|Text direction", html + js)


def test_longest_tab_label_has_short_form_on_narrow_phones():
    html = (STATIC / "index.html").read_text()
    assert 'aria-label="Applications"' in html and 'data-short="Apps"' in html
    narrow = _block(CSS, "@media (max-width: 400px)")
    assert "attr(data-short)" in narrow
