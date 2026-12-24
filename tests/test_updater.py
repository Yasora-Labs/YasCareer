"""In-app updater: HTTP is mocked with httpx.MockTransport, no real network."""

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from yascareer import __version__, updater
from yascareer.db import connect, run_migrations, seed_defaults

REPO = updater.UPDATE_REPO
NEXT_VER = "9.9.0"
BASE = f"https://github.com/{REPO}/releases/download/v{NEXT_VER}"
WHEEL = b"fake-wheel-bytes"
WNAME = f"yascareer-{NEXT_VER}-py3-none-any.whl"


def _sums(data=WHEEL):
    return f"{hashlib.sha256(data).hexdigest()}  {WNAME}\n".encode()


def _release(tag=f"v{NEXT_VER}", **kw):
    return {
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "body": "Notes",
        "assets": [
            {"name": WNAME, "browser_download_url": f"{BASE}/{WNAME}", "url": "x"},
            {"name": "SHA256SUMS", "browser_download_url": f"{BASE}/SHA256SUMS", "url": "x"},
        ],
        **kw,
    }


def _client(routes, seen=None):
    def handler(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(req)
        assert req.url.scheme == "https"
        for suffix, resp in routes.items():
            if str(req.url).endswith(suffix):
                return resp if isinstance(resp, httpx.Response) else httpx.Response(200, json=resp)
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


@pytest.fixture()
def env(tmp_path):
    db = tmp_path / "data" / "y.db"
    conn = connect(db)
    run_migrations(conn)
    seed_defaults(conn)
    return conn, db


def test_semver_compare():
    assert updater.is_newer("v0.10.0", "0.9.9") and not updater.is_newer("0.1.0", "0.1.0")
    assert updater.is_newer("1.0.0", "1.0.0-rc.1") and not updater.is_newer("1.0.0-rc.1", "1.0.0")
    assert updater.is_newer("1.0.0-rc.10", "1.0.0-rc.2") and not updater.is_newer("junk", "1.0.0")


def test_available_and_generic_headers(env):
    conn, db = env
    seen = []
    res = updater.check_for_updates(
        conn, db, client=_client({"/releases/latest": _release()}, seen)
    )
    assert (
        res["status"] == "available"
        and res["latest"] == NEXT_VER
        and res["current"] == __version__
    )
    h = seen[0].headers
    assert h["user-agent"] == "yasora-updater" and "authorization" not in h and not seen[0].content


def test_rate_limit_once_per_24h_but_manual_bypasses(env):
    conn, db = env
    c = _client({"/releases/latest": _release()})
    t0 = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert updater.check_for_updates(conn, db, client=c, now=t0)["status"] == "available"
    assert (
        updater.check_for_updates(conn, db, client=c, now=t0 + timedelta(hours=23))["status"]
        == "throttled"
    )
    assert (
        updater.check_for_updates(conn, db, client=c, now=t0 + timedelta(hours=25))["status"]
        == "available"
    )
    assert (
        updater.check_for_updates(conn, db, client=c, now=t0 + timedelta(hours=26), manual=True)[
            "status"
        ]
        == "available"
    )


def test_auto_check_toggle_off(env):
    conn, db = env
    updater.set_prefs(conn, {"update_auto_check": False})
    assert updater.check_for_updates(conn, db, client=_client({}))["status"] == "disabled"
    assert (
        updater.check_for_updates(
            conn, db, client=_client({"/releases/latest": _release()}), manual=True
        )["status"]
        == "available"
    )


def test_private_repo_message_and_token_header(env):
    conn, db = env
    assert (
        updater.check_for_updates(conn, db, client=_client({}), manual=True)["status"] == "private"
    )
    updater.set_token(db, "ghp_readonlytoken123")
    seen = []
    updater.check_for_updates(
        conn, db, client=_client({"/releases/latest": _release()}, seen), manual=True
    )
    assert seen[0].headers["authorization"] == "Bearer ghp_readonlytoken123"
    if hasattr(db, "stat"):
        assert (updater._token_path(db).stat().st_mode & 0o077) == 0 or __import__(
            "os"
        ).name != "posix"


def test_offline_is_silent(env):
    conn, db = env

    def boom(req):
        raise httpx.ConnectError("down")

    c = httpx.Client(transport=httpx.MockTransport(boom))
    assert updater.check_for_updates(conn, db, client=c, manual=True)["status"] == "offline"


def test_prerelease_ignored_unless_beta(env):
    conn, db = env
    rels = [
        _release("v9.10.0-beta.1", prerelease=True),
        _release(f"v{NEXT_VER}"),
        _release("v9.11.0", draft=True),
    ]
    c = _client(
        {
            "/releases?per_page=10": httpx.Response(200, json=rels),
            "/releases/latest": _release(f"v{NEXT_VER}"),
        }
    )
    assert updater.check_for_updates(conn, db, client=c, manual=True)["latest"] == NEXT_VER
    updater.set_prefs(conn, {"update_beta_channel": True})
    assert updater.check_for_updates(conn, db, client=c, manual=True)["latest"] == "9.10.0-beta.1"


def test_skip_version(env):
    conn, db = env
    c = _client({"/releases/latest": _release()})
    updater.skip_version(conn, NEXT_VER)
    assert (
        updater.check_for_updates(
            conn, db, client=c, manual=False, now=datetime(2030, 1, 1, tzinfo=timezone.utc)
        )["status"]
        == "skipped"
    )
    assert updater.check_for_updates(conn, db, client=c, manual=True)["status"] == "available"


def test_verify_sha256_ok_and_mismatch(tmp_path):
    f = tmp_path / WNAME
    f.write_bytes(WHEEL)
    updater.verify_sha256(f, _sums().decode())
    with pytest.raises(updater.UpdateError, match="mismatch"):
        updater.verify_sha256(f, _sums(b"other").decode())
    with pytest.raises(updater.UpdateError, match="no entry"):
        updater.verify_sha256(f, "abc  something-else.whl\n")


def _apply_routes(wheel=WHEEL):
    return {
        "/releases/latest": _release(),
        "SHA256SUMS": httpx.Response(200, content=_sums()),
        WNAME: httpx.Response(200, content=wheel),
    }


def test_apply_installs_preserves_data_and_keeps_backup(env):
    conn, db = env
    conn.execute("UPDATE profiles SET display_name = 'Keep Me'")
    conn.commit()
    installed = []
    out = updater.apply_update(conn, db, client=_client(_apply_routes()), install=installed.append)
    assert out["to"] == NEXT_VER and out["restart_required"] and installed[0].name == WNAME
    assert conn.execute("SELECT display_name FROM profiles").fetchone()[0] == "Keep Me"
    backup = db.parent / "update-backup" / f"pre-update-{NEXT_VER}.db"
    assert backup.exists()
    # new version failed to start: pending stays, backup kept; successful start removes it
    assert (
        updater.finish_pending_update(conn, installed=__version__)["to"] == NEXT_VER
        and backup.exists()
    )
    assert updater.finish_pending_update(conn, installed=NEXT_VER) is None and not backup.exists()


def test_apply_refuses_checksum_mismatch_and_never_installs(env):
    conn, db = env
    called = []
    with pytest.raises(updater.UpdateError, match="mismatch"):
        updater.apply_update(
            conn, db, client=_client(_apply_routes(b"tampered")), install=called.append
        )
    assert not called and not (db.parent / "update-backup").exists()


def test_apply_refuses_foreign_asset_url(env):
    conn, db = env
    rel = _release()
    rel["assets"][0]["browser_download_url"] = "https://evil.example/x.whl"
    routes = _apply_routes()
    routes["/releases/latest"] = rel
    called = []
    with pytest.raises(updater.UpdateError, match="outside the configured repository"):
        updater.apply_update(conn, db, client=_client(routes), install=called.append)
    assert not called


def test_rollback_restores_data(env):
    conn, db = env
    conn.execute("UPDATE profiles SET display_name = 'Before'")
    conn.commit()
    updater.apply_update(conn, db, client=_client(_apply_routes()), install=lambda p: None)
    conn.execute("UPDATE profiles SET display_name = 'Broken'")
    conn.commit()
    out = updater.rollback_data(conn, db)
    assert conn.execute("SELECT display_name FROM profiles").fetchone()[0] == "Before"
    assert out["reinstall"] == f"pip install yascareer=={__version__}"


def test_api_status_and_private_message(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from yascareer.app import create_app

    class Offline404(httpx.Client):
        def __init__(self, *a, **k):
            super().__init__(
                transport=httpx.MockTransport(lambda r: httpx.Response(404)), follow_redirects=True
            )

    monkeypatch.setattr(updater.httpx, "Client", Offline404)
    with TestClient(create_app(tmp_path / "a.db")) as c:
        st = c.get("/api/update/status").json()
        assert (
            st["current"] == __version__
            and st["has_token"] is False
            and st["update_auto_check"] is True
        )
        assert c.post("/api/update/check?manual=true").json()["status"] == "private"
        assert c.put("/api/update/token", json={"token": "bad token!"}).status_code == 400
        assert c.put("/api/update/prefs", json={"update_beta_channel": True}).json()[
            "update_beta_channel"
        ]


def test_settings_ui_and_dialog_present_and_accessible():

    html = (Path(__file__).parents[1] / "src/yascareer/static/index.html").read_text()
    for needle in (
        'id="updateDialog"',
        "Update now",
        "Later",
        "Skip this version",
        'id="updCheckBtn"',
        'id="updAuto"',
        'id="updBeta"',
        'aria-labelledby="updTitle"',
        'type="password"',
    ):
        assert needle in html
    js = (Path(__file__).parents[1] / "src/yascareer/static/app.js").read_text()
    assert "repository is private, add an access token" in js
    assert "/api/update/check" in js and "api.github.com" not in js  # the page never calls GitHub
