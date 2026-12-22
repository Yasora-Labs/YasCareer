"""Tests for installable PWA assets, MIME types, Cache-Control, and CSP security headers."""

from __future__ import annotations

import struct
from pathlib import Path

from fastapi.testclient import TestClient

from yascareer.app import create_app


def _png_dimensions(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def test_pwa_manifest_icons_and_html_wiring(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "pwa.db")) as client:
        # Index HTML wiring & security headers
        idx = client.get("/")
        assert idx.status_code == 200
        assert 'rel="manifest" href="/manifest.webmanifest"' in idx.text
        assert 'name="theme-color" content="#070707"' in idx.text
        assert 'rel="apple-touch-icon" href="/static/icons/icon-192.png"' in idx.text
        assert 'id="installAppBtn"' in idx.text
        assert 'id="pwaStatus"' in idx.text

        for header, expected in (
            ("x-content-type-options", "nosniff"),
            ("x-frame-options", "DENY"),
            ("referrer-policy", "no-referrer"),
        ):
            assert idx.headers.get(header) == expected
        csp = idx.headers.get("content-security-policy", "")
        assert "default-src 'self'" in csp
        assert "script-src 'self'" in csp
        assert "frame-ancestors 'none'" in csp

        # Manifest endpoint
        manifest_res = client.get("/manifest.webmanifest")
        assert manifest_res.status_code == 200
        assert manifest_res.headers["content-type"].startswith("application/manifest+json")
        manifest = manifest_res.json()
        assert manifest["short_name"] == "YasCareer"
        assert manifest["start_url"] == "/"
        assert manifest["display"] == "standalone"
        assert manifest["theme_color"] == "#070707"
        assert manifest["background_color"] == "#070707"

        icons_by_sizes = {icon["sizes"]: icon for icon in manifest["icons"]}
        assert "192x192" in icons_by_sizes
        assert "512x512" in icons_by_sizes
        assert "any" in icons_by_sizes

        # Verify all icon assets exist with valid MIME types & dimensions
        svg_res = client.get("/static/icons/icon.svg")
        assert svg_res.status_code == 200
        assert svg_res.headers["content-type"].startswith("image/svg+xml")
        assert "<svg" in svg_res.text

        png192 = client.get("/static/icons/icon-192.png")
        assert png192.status_code == 200
        assert png192.headers["content-type"].startswith("image/png")
        assert _png_dimensions(png192.content) == (192, 192)

        png512 = client.get("/static/icons/icon-512.png")
        assert png512.status_code == 200
        assert png512.headers["content-type"].startswith("image/png")
        assert _png_dimensions(png512.content) == (512, 512)


def test_service_worker_headers_and_api_no_cache(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "sw.db")) as client:
        sw_res = client.get("/sw.js")
        assert sw_res.status_code == 200
        assert sw_res.headers["content-type"].startswith("application/javascript")
        cache_ctrl = sw_res.headers.get("cache-control", "")
        assert "no-cache" in cache_ctrl
        assert "no-store" in cache_ctrl
        assert sw_res.headers.get("service-worker-allowed") == "/"

        # Verify SW script precaches shell and skips caching /api/*
        assert '"/manifest.webmanifest"' in sw_res.text
        assert 'url.pathname.startsWith("/api/")' in sw_res.text
        assert "SKIP_WAITING" in sw_res.text

        # Security headers on API responses too
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.headers.get("x-content-type-options") == "nosniff"
        assert health.headers.get("x-frame-options") == "DENY"
