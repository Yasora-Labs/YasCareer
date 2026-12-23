"""Shared offline helpers for the source-pack tests (no network, deterministic)."""

from __future__ import annotations

from pathlib import Path

from yascareer.browser_adapter import BrowserFetchResult

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "sources"


def fx(name: str) -> str:
    return (FIXTURE_DIR / name).read_text(encoding="utf-8")


def fxb(name: str) -> bytes:
    return (FIXTURE_DIR / name).read_bytes()


class FakePageAdapter:
    """Stands in for BrowserAdapter: serves canned pages, records every fetch."""

    engine_name = "fake"

    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.fetched: list[str] = []

    async def fetch_page(self, url: str, *, timeout_s: float = 15.0) -> BrowserFetchResult:
        self.fetched.append(url)
        return BrowserFetchResult(url=url, engine="fake", content=self.pages[url], status_code=200)
