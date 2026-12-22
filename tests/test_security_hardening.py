"""Regression tests for the independent security audit findings (YC-AUD-003..008)."""

from __future__ import annotations

import io
import os
import re
import stat
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from yascareer.adapters import BlockedSourceError, resolve_source_url
from yascareer.app import MAX_CV_BYTES, create_app
from yascareer.netguard import UnsafeTargetError, check_url_literal, guarded_get

STATIC = Path(__file__).parent.parent / "src" / "yascareer" / "static"


@pytest.fixture
def client(tmp_path: Path):
    with TestClient(create_app(tmp_path / "s.db")) as c:
        yield c


def test_api_is_no_store_and_host_allowlist(client: TestClient) -> None:
    assert client.get("/api/health").headers["cache-control"] == "no-store"
    bad = client.get("/api/health", headers={"host": "evil.example"})
    assert bad.status_code == 403


def test_cross_origin_writes_are_rejected(client: TestClient) -> None:
    ok = client.post("/api/demo/load", headers={"origin": "http://testserver"})
    assert ok.status_code == 200
    evil = client.post("/api/demo/load", headers={"origin": "https://evil.example"})
    assert evil.status_code == 403
    cross = client.post("/api/demo/load", headers={"sec-fetch-site": "cross-site"})
    assert cross.status_code == 403


def test_upload_and_restore_caps(client: TestClient) -> None:
    big = b"a" * (MAX_CV_BYTES + 10)
    r = client.post("/api/profile/import-cv", files={"file": ("cv.txt", big)})
    assert r.status_code == 413
    r = client.post(
        "/api/restore/json",
        content=b"{}",
        headers={"content-type": "application/json", "content-length": str(60 * 1024 * 1024)},
    )
    assert r.status_code == 413


def test_pdf_page_cap(client: TestClient) -> None:
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(101):
        w.add_blank_page(72, 72)
    buf = io.BytesIO()
    w.write(buf)
    r = client.post("/api/profile/import-cv", files={"file": ("cv.pdf", buf.getvalue())})
    assert r.status_code == 413


def test_queue_job_type_allowlist(client: TestClient) -> None:
    r = client.post("/api/queue/enqueue", params={"job_type": '"><img src=x onerror=alert(1)>'})
    assert r.status_code == 400
    assert client.post("/api/queue/enqueue", params={"job_type": "score_jobs"}).status_code == 200


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode bits are not enforced on Windows")
def test_db_file_and_new_dir_permissions(tmp_path: Path) -> None:
    db = tmp_path / "newdir" / "x.db"
    with TestClient(create_app(db)):
        pass
    assert stat.S_IMODE(db.stat().st_mode) == 0o600
    assert stat.S_IMODE(db.parent.stat().st_mode) == 0o700


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8780/x",
        "http://localhost/x",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5/x",
        "http://[::1]/x",
        "http://[::ffff:127.0.0.1]/x",
        "http://[64:ff9b::127.0.0.1]/x",
        "http://[64:ff9b::169.254.169.254]/x",
        "http://[64:ff9b:1::1]/x",
        "http://2130706433/x",
        "http://0x7f000001/x",
        "http://0177.0.0.1/x",
        "http://127.1/x",
        "http://0.0.0.0/x",
        "file:///etc/passwd",
    ],
)
def test_ssrf_literal_blocked(url: str) -> None:
    with pytest.raises(UnsafeTargetError):
        check_url_literal(url)


def test_source_config_rejects_internal_urls(client: TestClient) -> None:
    for url in ("http://127.0.0.1:9/jobs", "http://169.254.169.254/latest"):
        with pytest.raises(BlockedSourceError):
            resolve_source_url("arbeitnow", {"url": url})
        r = client.post(
            "/api/sources",
            json={"name": "x", "adapter_type": "remotive", "config": {"url": url}},
        )
        assert r.status_code in (400, 403)


@pytest.mark.asyncio
async def test_redirect_to_internal_address_is_blocked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "jobs.example.com":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})
        raise AssertionError("internal address must never be requested")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(UnsafeTargetError):
            await guarded_get(c, "https://jobs.example.com/api", check_dns=False)


@pytest.mark.asyncio
async def test_response_size_cap_and_redirect_scheme() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 2000)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(UnsafeTargetError):
            await guarded_get(c, "https://jobs.example.com/", check_dns=False, max_bytes=1000)

    def to_file(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "file:///etc/passwd"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(to_file)) as c:
        with pytest.raises(UnsafeTargetError):
            await guarded_get(c, "https://jobs.example.com/", check_dns=False)


def test_frontend_has_no_unescaped_interpolation() -> None:
    js = (STATIC / "app.js").read_text()
    blocks = re.findall(r"innerHTML\s*=\s*`(.*?)`;", js, flags=re.S)
    assert blocks
    raw = re.findall(r"\$\{(?:item|iv|job|app|s)\.[a-z_]+\}", "\n".join(blocks))
    assert raw == [], f"unescaped dynamic values in app.js templates: {raw}"


def test_origin_scheme_hostname_brackets_and_testserver_gate(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from yascareer.app import _allowed_hosts, _hostname

    assert _hostname("[::1") == ""
    assert _hostname("[::1]:8791") == "[::1]"
    assert _hostname("127.0.0.1:8791") == "127.0.0.1"

    bad_origin = client.post("/api/demo/load", headers={"origin": "ftp://testserver"})
    assert bad_origin.status_code == 403
    assert bad_origin.headers["cache-control"] == "no-store"
    assert bad_origin.headers["x-content-type-options"] == "nosniff"

    bad_host = client.get("/api/health", headers={"host": "[::1"})
    assert bad_host.status_code == 403
    assert bad_host.headers["cache-control"] == "no-store"

    monkeypatch.delenv("YASCAREER_TESTING", raising=False)
    assert "testserver" not in _allowed_hosts()
    monkeypatch.setenv("YASCAREER_TESTING", "1")
    assert "testserver" in _allowed_hosts()


def test_early_413_and_streaming_restore_cap(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import yascareer.app as app_mod

    big = client.post(
        "/api/restore/json",
        content=b"{}",
        headers={"content-type": "application/json", "content-length": str(60 * 1024 * 1024)},
    )
    assert big.status_code == 413
    assert big.headers["cache-control"] == "no-store"
    assert big.headers["x-content-type-options"] == "nosniff"

    # Simulate a body exceeding MAX_BODY_BYTES even when Content-Length is small/under-reported.
    monkeypatch.setattr(app_mod, "MAX_BODY_BYTES", 32)
    streamed = client.post(
        "/api/restore/json",
        content=b'{"x": "' + (b"a" * 64) + b'"}',
        headers={"content-type": "application/json"},
    )
    assert streamed.status_code == 413
    assert streamed.headers["cache-control"] == "no-store"


def test_malformed_pdf_returns_400_and_text_cap() -> None:
    from pypdf import PdfWriter

    from yascareer.cv_parser import PdfLimitError, extract_text_from_pdf

    with pytest.raises(ValueError) as exc_info:
        extract_text_from_pdf(b"%PDF-not-a-valid-pdf")
    assert not isinstance(exc_info.value, PdfLimitError)

    w = PdfWriter()
    w.add_blank_page(72, 72)
    buf = io.BytesIO()
    w.write(buf)
    # Valid empty PDF with max_chars=-1 triggers PdfLimitError when checked
    with pytest.raises(PdfLimitError):
        extract_text_from_pdf(buf.getvalue(), max_chars=-1)


def test_malformed_pdf_upload_returns_400(client: TestClient) -> None:
    r = client.post("/api/profile/import-cv", files={"file": ("broken.pdf", b"%PDF-broken")})
    assert r.status_code == 400
