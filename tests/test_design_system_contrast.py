"""WCAG AA contrast for vendored Yasora design-system v0.4.0 tokens (dark + light, YasCareer)."""
import re
from pathlib import Path

import pytest

YDS = Path(__file__).parents[1] / "src/yascareer/static/yds"


def _vars(css: str, selector: str) -> dict:
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{6})\b", m.group(1)))


def _lum(h: str) -> float:
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _ratio(a: str, b: str) -> float:
    x, y = sorted((_lum(a), _lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


@pytest.mark.parametrize(
    "theme,sel",
    [("dark", ':root, [data-theme="dark"]'), ("light", '[data-theme="light"]')],
)
def test_tokens_meet_aa(theme, sel):
    t = _vars((YDS / "tokens.css").read_text(), sel)
    if theme == "dark":  # app-level navy-grey override (owner reference)
        t.update(_vars((YDS.parent / "styles.css").read_text(), '[data-theme="dark"]'))
    prod = (YDS / "products.css").read_text()
    pat = (
        r'\[data-product="yascareer"\]'
        if theme == "dark"
        else r'\[data-theme="light"\]\[data-product="yascareer"\]'
    )
    m = re.search(pat + r"[^{]*\{([^}]*)\}", prod)
    t.update(dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{6})", m.group(1))))
    for fg in ("text", "text-secondary", "text-muted", "accent", "ok", "warn", "err"):
        for bg in ("bg", "surface"):
            assert _ratio(t[f"--yas-color-{fg}"], t[f"--yas-color-{bg}"]) >= 4.5, (theme, fg, bg)
    assert _ratio(t["--yas-color-accent-ink"], t["--yas-color-accent"]) >= 4.5
