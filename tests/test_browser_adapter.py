"""Unit and integration tests for swappable browser_adapter and engine settings."""

from __future__ import annotations

import asyncio
import http.server
import sys
import threading
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from yascareer.adapters import BlockedSourceError
from yascareer.app import create_app
from yascareer.browser_adapter import (
    BrowserAdapterError,
    BrowserBinaryNotFoundError,
    BrowserTimeoutError,
    HttpAdapter,
    ObscuraAdapter,
    PlaywrightAdapter,
    find_obscura_binary,
    get_browser_engine_status,
    resolve_browser_adapter,
)

_JS_FIXTURE_HTML = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Synthetic Careers</title></head>
<body>
  <ul id="jobs"></ul>
  <script>
    const roles = ["Backend Python", "Platform Engineer", "ML Infra", "Security", "Systems"];
    const ul = document.getElementById("jobs");
    for (const title of roles) {
      const li = document.createElement("li");
      li.className = "job-card";
      li.textContent = title;
      ul.appendChild(li);
    }
  </script>
</body>
</html>
"""


class _FixtureHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/robots.txt":
            body = b"User-agent: *\nAllow: /\n"
            ctype = "text/plain; charset=utf-8"
        else:
            body = _JS_FIXTURE_HTML.encode("utf-8")
            ctype = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture()
def local_fixture_url():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(_FixtureHandler))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}/jobs"
    finally:
        server.shutdown()
        server.server_close()


async def test_http_adapter_fetches_local_fixture(local_fixture_url: str) -> None:
    adapter = HttpAdapter(allow_private_network=True)
    res = await adapter.fetch_page(local_fixture_url, timeout_s=5.0)
    assert res.engine == "http"
    assert res.status_code == 200
    assert "Synthetic Careers" in res.content

    with pytest.raises(BlockedSourceError):
        await adapter.fetch_page("https://www.linkedin.com/jobs/view/123")


async def test_obscura_missing_binary_fallback_and_errors() -> None:
    with patch("yascareer.browser_adapter.find_obscura_binary", return_value=None):
        auto_adapter = resolve_browser_adapter("auto")
        assert isinstance(auto_adapter, HttpAdapter)

        with pytest.raises(BrowserBinaryNotFoundError):
            resolve_browser_adapter("obscura")

        with pytest.raises(BrowserBinaryNotFoundError):
            await ObscuraAdapter().fetch_page("https://example.com/jobs")

        status = get_browser_engine_status("auto")
        assert status["active_engine"] == "http"
        assert status["obscura_available"] is False


@pytest.mark.skipif(sys.platform == "win32", reason="process groups (killpg/SIGKILL) are POSIX-only")
async def test_obscura_timeout_kills_process() -> None:
    fake_proc = AsyncMock()
    fake_proc.pid = 999999
    fake_proc.returncode = None
    fake_proc.communicate = AsyncMock(side_effect=asyncio.TimeoutError)
    fake_proc.wait = AsyncMock(return_value=-9)

    with (
        patch("yascareer.browser_adapter.find_obscura_binary", return_value="/usr/bin/obscura"),
        patch("asyncio.create_subprocess_exec", return_value=fake_proc),
        patch("os.killpg") as mock_killpg,
    ):
        adapter = ObscuraAdapter(allow_private_network=True)
        with pytest.raises(BrowserTimeoutError):
            await adapter.fetch_page("http://127.0.0.1:8000/jobs", timeout_s=1.0)
        mock_killpg.assert_called_once()


async def test_obscura_nonzero_exit_redacts_stderr() -> None:
    fake_proc = AsyncMock()
    fake_proc.pid = 999998
    fake_proc.returncode = 2
    fake_proc.communicate = AsyncMock(return_value=(b"", b"error for user@example.com on fetch"))

    with (
        patch("yascareer.browser_adapter.find_obscura_binary", return_value="/usr/bin/obscura"),
        patch("asyncio.create_subprocess_exec", return_value=fake_proc),
    ):
        adapter = ObscuraAdapter()
        with pytest.raises(BrowserAdapterError) as exc_info:
            await adapter.fetch_page("https://example.com/jobs", timeout_s=5.0)
        assert "user@example.com" not in str(exc_info.value)


async def test_playwright_stub_without_package() -> None:
    with patch.object(PlaywrightAdapter, "is_available", return_value=False):
        with pytest.raises(BrowserBinaryNotFoundError):
            await PlaywrightAdapter().fetch_page("https://example.com/jobs")


def test_browser_engine_settings_and_endpoint(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "test.db")
    with TestClient(app) as client:
        r = client.get("/api/browser-engine")
        assert r.status_code == 200
        body = r.json()
        assert body["configured_engine"] == "auto"
        assert body["active_engine"] in ("http", "obscura")

        r2 = client.put("/api/settings", json={"browser_engine": "http"})
        assert r2.status_code == 200
        assert r2.json()["browser_engine"] == "http"

        r3 = client.get("/api/browser-engine")
        assert r3.status_code == 200
        assert r3.json()["active_engine"] == "http"

        r_bad = client.put("/api/settings", json={"browser_engine": "invalid-engine"})
        assert r_bad.status_code == 400


@pytest.mark.skipif(
    find_obscura_binary() is None,
    reason="obscura binary not installed in this environment",
)
async def test_obscura_real_synthetic_fixture(local_fixture_url: str) -> None:
    adapter = ObscuraAdapter(allow_private_network=True)
    res = await adapter.fetch_page(local_fixture_url, timeout_s=15.0)
    assert res.engine == "obscura"
    assert res.status_code == 200
    assert res.content.count('class="job-card"') == 5
    assert "Backend Python" in res.content
