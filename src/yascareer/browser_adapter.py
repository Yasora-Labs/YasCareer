"""Swappable browser/HTTP page fetching adapters for YasCareer.

Defaults to local-first, authorized-sources-only fetching:
- HttpAdapter: zero-overhead async HTTP for JSON feeds and static HTML.
- ObscuraAdapter: isolated headless Obscura subprocess with bounded timeout,
  --obey-robots, zero focus stealing, and clean process-group cleanup.
- PlaywrightAdapter: optional lazy compatibility hook (no runtime dependency).
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import shutil
import signal
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

from yascareer.adapters import canonicalize_url
from yascareer.db import redact_sensitive
from yascareer.netguard import UnsafeTargetError, guarded_get

ALLOWED_BROWSER_ENGINES = frozenset({"auto", "http", "obscura"})
_ALLOWED_OBSCURA_DUMPS = frozenset({"html", "text", "markdown"})
_DEFAULT_USER_AGENT = (
    "YasCareer/0.1 (local-first job assistant; +https://github.com/Yasora-Labs/YasCareer)"
)
_KNOWN_OBSCURA_LOCATIONS = (
    Path.home() / ".local" / "bin" / "obscura",
    Path("/usr/local/bin/obscura"),
    Path("/opt/homebrew/bin/obscura"),
)


class BrowserAdapterError(RuntimeError):
    """Base error for browser adapter failures."""


class BrowserBinaryNotFoundError(BrowserAdapterError):
    """Raised when a requested browser engine binary or package is missing."""


class BrowserTimeoutError(BrowserAdapterError):
    """Raised when a browser fetch exceeds its bounded timeout."""


@dataclass(frozen=True)
class BrowserFetchResult:
    url: str
    engine: str
    content: str
    status_code: int | None = None
    elapsed_ms: float = 0.0


class BrowserAdapter(Protocol):
    """Protocol for swappable page-fetching adapters."""

    engine_name: str

    async def fetch_page(self, url: str, *, timeout_s: float = 15.0) -> BrowserFetchResult:
        """Fetch a single authorized HTTP(S) URL within timeout_s."""
        ...


def find_obscura_binary(explicit_path: str | Path | None = None) -> str | None:
    """Locate an executable obscura binary without modifying system state."""
    candidates: list[str] = []
    if explicit_path is not None:
        candidates.append(str(explicit_path))
    env_bin = os.environ.get("YASCAREER_OBSCURA_BIN")
    if env_bin:
        candidates.append(env_bin)
    which_bin = shutil.which("obscura")
    if which_bin:
        candidates.append(which_bin)
    for path in _KNOWN_OBSCURA_LOCATIONS:
        candidates.append(str(path))

    for candidate in candidates:
        p = Path(candidate).expanduser()
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


class HttpAdapter:
    """Fast async HTTP adapter for JSON feeds and static HTML."""

    engine_name = "http"

    def __init__(
        self, *, user_agent: str = _DEFAULT_USER_AGENT, allow_private_network: bool = False
    ) -> None:
        self.user_agent = user_agent
        self.allow_private_network = allow_private_network  # tests only: local fixtures

    async def fetch_page(self, url: str, *, timeout_s: float = 15.0) -> BrowserFetchResult:
        clean_url = canonicalize_url(url)
        bounded_timeout = max(1.0, min(float(timeout_s), 60.0))
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=bounded_timeout,
                headers={"User-Agent": self.user_agent},
            ) as client:
                resp = await guarded_get(
                    client, clean_url, allow_private=self.allow_private_network
                )
                resp.raise_for_status()
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                return BrowserFetchResult(
                    url=clean_url,
                    engine=self.engine_name,
                    content=resp.text,
                    status_code=resp.status_code,
                    elapsed_ms=round(elapsed_ms, 2),
                )
        except UnsafeTargetError as exc:
            raise BrowserAdapterError(f"Blocked target: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise BrowserTimeoutError(
                f"HTTP fetch timed out after {bounded_timeout:.1f}s for {clean_url}"
            ) from exc
        except httpx.HTTPError as exc:
            raise BrowserAdapterError(
                f"HTTP fetch failed for {clean_url}: {redact_sensitive(str(exc))}"
            ) from exc


class ObscuraAdapter:
    """Headless Obscura subprocess adapter with strict isolation and cleanup."""

    engine_name = "obscura"

    def __init__(
        self,
        *,
        binary_path: str | Path | None = None,
        dump_mode: str = "html",
        allow_private_network: bool = False,
        user_agent: str = _DEFAULT_USER_AGENT,
    ) -> None:
        if dump_mode not in _ALLOWED_OBSCURA_DUMPS:
            raise ValueError(f"Unsupported obscura dump_mode: {dump_mode!r}")
        self.binary_path = binary_path
        self.dump_mode = dump_mode
        self.allow_private_network = allow_private_network
        self.user_agent = user_agent

    def resolve_binary(self) -> str:
        resolved = find_obscura_binary(self.binary_path)
        if not resolved:
            raise BrowserBinaryNotFoundError(
                "Obscura binary not found. Install obscura, set YASCAREER_OBSCURA_BIN, "
                "or switch browser_engine to 'http'."
            )
        return resolved

    async def _terminate_process(self, proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        try:
            if hasattr(os, "killpg"):
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass

    async def fetch_page(self, url: str, *, timeout_s: float = 15.0) -> BrowserFetchResult:
        clean_url = canonicalize_url(url)
        binary = self.resolve_binary()
        bounded_timeout = max(1.0, min(float(timeout_s), 60.0))
        cli_timeout = max(1, int(round(bounded_timeout)))

        cmd = [
            binary,
            "fetch",
            "--obey-robots",
            "--dump",
            self.dump_mode,
            "--quiet",
            "--timeout",
            str(cli_timeout),
            "--user-agent",
            self.user_agent,
        ]
        if self.allow_private_network:
            cmd.append("--allow-private-network")
        cmd.append(clean_url)

        t0 = time.perf_counter()
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(),
                timeout=bounded_timeout + 3.0,
            )
        except asyncio.TimeoutError as exc:
            await self._terminate_process(proc)
            raise BrowserTimeoutError(
                f"Obscura fetch timed out after {bounded_timeout:.1f}s for {clean_url}"
            ) from exc
        except asyncio.CancelledError:
            await self._terminate_process(proc)
            raise

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        stdout_text = stdout_b.decode("utf-8", errors="replace")
        stderr_text = redact_sensitive(stderr_b.decode("utf-8", errors="replace").strip())

        if proc.returncode != 0:
            detail = stderr_text or f"exit code {proc.returncode}"
            raise BrowserAdapterError(f"Obscura fetch failed for {clean_url}: {detail}")

        return BrowserFetchResult(
            url=clean_url,
            engine=self.engine_name,
            content=stdout_text,
            status_code=200,
            elapsed_ms=round(elapsed_ms, 2),
        )


class PlaywrightAdapter:
    """Optional lightweight compatibility hook for Playwright Python (not bundled)."""

    engine_name = "playwright"

    @staticmethod
    def is_available() -> bool:
        return importlib.util.find_spec("playwright") is not None

    async def fetch_page(self, url: str, *, timeout_s: float = 15.0) -> BrowserFetchResult:
        clean_url = canonicalize_url(url)
        if not self.is_available():
            raise BrowserBinaryNotFoundError(
                "Playwright Python package is not installed; use 'obscura' or 'http'."
            )
        bounded_timeout = max(1.0, min(float(timeout_s), 60.0))
        from playwright.async_api import async_playwright  # type: ignore[import-not-found]

        t0 = time.perf_counter()
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.goto(
                    clean_url,
                    wait_until="load",
                    timeout=int(bounded_timeout * 1000),
                )
                content = await page.content()
            finally:
                await browser.close()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return BrowserFetchResult(
            url=clean_url,
            engine=self.engine_name,
            content=content,
            status_code=200,
            elapsed_ms=round(elapsed_ms, 2),
        )


def resolve_browser_adapter(
    engine: str = "auto",
    *,
    obscura_bin: str | Path | None = None,
    allow_private_network: bool = False,
) -> HttpAdapter | ObscuraAdapter:
    """Select an active page-fetching adapter based on policy and availability."""
    normalized = (engine or "auto").strip().lower()
    if normalized not in ALLOWED_BROWSER_ENGINES:
        raise ValueError(
            f"Unsupported browser_engine {engine!r}; expected one of "
            f"{sorted(ALLOWED_BROWSER_ENGINES)}"
        )

    if normalized == "http":
        return HttpAdapter()

    if normalized == "obscura":
        adapter = ObscuraAdapter(
            binary_path=obscura_bin,
            allow_private_network=allow_private_network,
        )
        adapter.resolve_binary()
        return adapter

    # auto: prefer Obscura when binary is installed, otherwise fast HttpAdapter fallback
    if find_obscura_binary(obscura_bin) is not None:
        return ObscuraAdapter(
            binary_path=obscura_bin,
            allow_private_network=allow_private_network,
        )
    return HttpAdapter()


def get_browser_engine_status(
    configured_engine: str = "auto",
    *,
    obscura_bin: str | Path | None = None,
) -> dict[str, Any]:
    """Return inspectable status of configured and active browser engines."""
    normalized = (configured_engine or "auto").strip().lower()
    if normalized not in ALLOWED_BROWSER_ENGINES:
        normalized = "auto"

    found_obscura = find_obscura_binary(obscura_bin)
    obscura_available = found_obscura is not None
    if normalized == "http":
        active_engine = "http"
    elif normalized == "obscura":
        active_engine = "obscura" if obscura_available else "unavailable"
    else:
        active_engine = "obscura" if obscura_available else "http"

    return {
        "configured_engine": normalized,
        "active_engine": active_engine,
        "obscura_available": obscura_available,
        "obscura_binary": Path(found_obscura).name if found_obscura else None,
        "playwright_available": PlaywrightAdapter.is_available(),
    }
