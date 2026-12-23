"""Desktop 'Open with' inbox, local star rating, per-OS updater asset choice, launcher smoke."""

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from yascareer import desktop, inbox, rating, updater
from yascareer.app import create_app
from yascareer.db import connect, run_migrations, seed_defaults


@pytest.fixture()
def db(tmp_path):
    p = tmp_path / "data" / "y.db"
    conn = connect(p)
    run_migrations(conn)
    seed_defaults(conn)
    return conn, p


# ---- inbox ----
def _pdf(tmp_path, name="cv.pdf", body=b"%PDF-1.4 x"):
    f = tmp_path / name
    f.write_bytes(body)
    return f


def test_validate_accepts_real_importer_types(tmp_path):
    assert inbox.validate_open_path(_pdf(tmp_path))[1] == "cv"
    for name, kind in (("a.TXT", "cv"), ("a.md", "cv"), ("b.json", "backup")):
        f = tmp_path / name
        f.write_text("{}")
        assert inbox.validate_open_path(f)[1] == kind


@pytest.mark.parametrize("name", ["run.exe", "x.sh", "x.db", "noext", "x.pdf.exe", "x.html"])
def test_validate_rejects_other_types(tmp_path, name):
    f = tmp_path / name
    f.write_text("x")
    with pytest.raises(inbox.InboxError):
        inbox.validate_open_path(f)


def test_validate_rejects_dir_missing_fake_pdf_oversize_nul(tmp_path):
    (tmp_path / "d.pdf").mkdir()
    for bad in (tmp_path / "d.pdf", tmp_path / "nope.pdf",
                _pdf(tmp_path, "f.pdf", b"MZ not pdf"), str(tmp_path / "a.pdf") + "\x00.txt"):
        with pytest.raises(inbox.InboxError):
            inbox.validate_open_path(bad)
    big = tmp_path / "big.txt"
    with big.open("wb") as fh:
        fh.truncate(10 * 1024 * 1024 + 1)
    with pytest.raises(inbox.InboxError, match="larger"):
        inbox.validate_open_path(big)


def test_symlink_is_judged_by_its_target(tmp_path):
    secret = tmp_path / "secret.db"
    secret.write_text("x")
    link = tmp_path / "innocent.txt"
    try:
        link.symlink_to(secret)
    except OSError:
        pytest.skip("symlinks unavailable")
    # resolve() follows the link, so the .db target is refused instead of read as a .txt
    with pytest.raises(inbox.InboxError):
        inbox.validate_open_path(link)


def test_inbox_http_flow_never_exposes_paths_or_traversal(db, tmp_path):
    _, dbp = db
    cv = _pdf(tmp_path)
    with TestClient(create_app(dbp)) as c:
        fid = inbox.offer(dbp, cv)
        listed = c.get("/api/inbox").json()
        assert listed == [{"id": fid, "name": "cv.pdf", "kind": "cv", "size": cv.stat().st_size}]
        assert str(tmp_path) not in json.dumps(listed)
        assert c.get(f"/api/inbox/{fid}/content").content == cv.read_bytes()
        for bad in ("..%2f..%2fetc%2fpasswd", "../x", "ZZ", "a" * 31):
            assert c.get(f"/api/inbox/{bad}/content").status_code in (404, 422)
        cv.write_bytes(b"not a pdf anymore")  # re-validated at read time
        assert c.get(f"/api/inbox/{fid}/content").status_code == 404
        fid2 = inbox.offer(dbp, _pdf(tmp_path, "b.pdf"))
        assert c.delete(f"/api/inbox/{fid2}").json() == {"dismissed": True}
        assert c.get("/api/inbox").json() == []  # stale entry pruned too


def test_offer_refuses_bad_file_and_caps_queue(db, tmp_path):
    _, dbp = db
    with pytest.raises(inbox.InboxError):
        inbox.offer(dbp, tmp_path / "x.exe")
    f = _pdf(tmp_path)
    for _ in range(inbox.MAX_PENDING + 5):
        inbox.offer(dbp, f)
    assert len(list((dbp.parent / "inbox").glob("*.json"))) <= inbox.MAX_PENDING


# ---- rating ----
def test_rating_prompt_once_per_version_and_never(db):
    conn, _ = db
    assert rating.get_rating(conn, "1.0.0")["show_prompt"] is True
    rating.mark_prompted(conn, version="1.0.0")
    assert rating.get_rating(conn, "1.0.0")["show_prompt"] is False
    assert rating.get_rating(conn, "1.1.0")["show_prompt"] is True  # next version asks again
    rating.mark_prompted(conn, never=True, version="1.1.0")
    assert rating.get_rating(conn, "1.2.0")["show_prompt"] is False  # dismissed forever


def test_rating_validation_and_urls(db):
    conn, _ = db
    for bad in (0, 6, "3", True, None, 2.5):
        with pytest.raises(ValueError):
            rating.set_rating(conn, bad)
    r = rating.set_rating(conn, 4, "0.1.0")
    assert r["stars"] == 4 and r["show_prompt"] is False
    assert r["star_url"] == f"https://github.com/{updater.UPDATE_REPO}"
    u = urlparse(r["review_url"])
    assert u.path == f"/{updater.UPDATE_REPO}/issues/new" and u.netloc == "github.com"
    q = parse_qs(u.query)
    assert "4/5" in q["title"][0] and "0.1.0" in q["body"][0]


def test_rating_api_and_no_credentials(db):
    _, dbp = db
    with TestClient(create_app(dbp)) as c:
        assert c.put("/api/rating", json={"stars": 9}).status_code == 422
        assert c.put("/api/rating", json={"stars": 5}).json()["stars"] == 5
        assert c.get("/api/rating").json()["stars"] == 5
        assert c.post("/api/rating/prompted", json={"never": True}).json()["prompt_never"] is True
    src = Path(rating.__file__).read_text()
    assert "httpx" not in src and "token" not in src.lower()  # local only, no GitHub calls


def test_ui_has_accessible_rating_and_rtl_safe_css():
    static = Path(__file__).parents[1] / "src" / "yascareer" / "static"
    html = (static / "index.html").read_text()
    assert html.count('role="radiogroup"') == 2 and 'id="openFileDialog"' in html
    assert 'target="_blank" rel="noopener noreferrer"' in html
    css = (static / "styles.css").read_text()
    block = css[css.index("/* Star rating"):]
    assert not re.search(r"\b(margin|padding|border)-(left|right)\b|\b(left|right):", block)


# ---- updater asset choice per OS ----
def _assets(version="0.2.0"):
    names = [
        f"YasCareer-{version}-macos-arm64.dmg", f"YasCareer-{version}-macos-x64.dmg",
        f"YasCareer-{version}-windows-x64-setup.exe",
        f"YasCareer-{version}-windows-x64-portable.zip",
        f"YasCareer-{version}-linux-x86_64.AppImage", f"YasCareer-{version}-linux-amd64.deb",
        f"yascareer-{version}-py3-none-any.whl", "SHA256SUMS",
    ]
    return {"assets": [{"name": n, "browser_download_url": n} for n in names]}


@pytest.mark.parametrize("system,machine,appimage,want", [
    ("Darwin", "arm64", False, "YasCareer-0.2.0-macos-arm64.dmg"),
    ("Darwin", "x86_64", False, "YasCareer-0.2.0-macos-x64.dmg"),
    ("Windows", "AMD64", False, "YasCareer-0.2.0-windows-x64-setup.exe"),
    ("Linux", "x86_64", True, "YasCareer-0.2.0-linux-x86_64.AppImage"),
    ("Linux", "x86_64", False, "YasCareer-0.2.0-linux-amd64.deb"),
])
def test_desktop_asset_per_os(monkeypatch, system, machine, appimage, want):
    monkeypatch.setattr(updater.platform, "system", lambda: system)
    monkeypatch.setattr(updater.platform, "machine", lambda: machine)
    if appimage:
        monkeypatch.setenv("APPIMAGE", "x")
    else:
        monkeypatch.delenv("APPIMAGE", raising=False)
    asset, sums = updater._find_assets(_assets(), desktop=True)
    assert asset["name"] == want and sums["name"] == "SHA256SUMS"


def test_pip_install_still_picks_wheel():
    asset, _ = updater._find_assets(_assets(), desktop=False)
    assert asset["name"].endswith(".whl")


def test_desktop_apply_saves_verified_installer_without_running(db, tmp_path, monkeypatch):
    import httpx

    conn, dbp = db
    monkeypatch.setattr(updater, "_is_desktop", lambda: True)
    monkeypatch.setattr(updater.platform, "system", lambda: "Windows")
    monkeypatch.setattr(updater.Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / "Downloads").mkdir()
    data = b"installer"
    name = "YasCareer-0.2.0-windows-x64-setup.exe"
    base = f"https://github.com/{updater.UPDATE_REPO}/releases/download/v0.2.0"
    release = {"tag_name": "v0.2.0", "draft": False, "prerelease": False, "body": "",
               "assets": [{"name": n, "browser_download_url": f"{base}/{n}", "url": "x"}
                          for n in (name, "SHA256SUMS")]}

    def handler(req):
        u = str(req.url)
        if u.endswith("/releases/latest"):
            return httpx.Response(200, json=release)
        if u.endswith("SHA256SUMS"):
            digest = hashlib.sha256(data).hexdigest()
            return httpx.Response(200, content=f"{digest}  {name}\n".encode())
        return httpx.Response(200, content=data)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    out = updater.apply_update(conn, dbp, client=client, installed="0.1.0")
    assert out["status"] == "downloaded"
    assert (tmp_path / "Downloads" / name).read_bytes() == data


# ---- launcher ----
def test_launcher_smoke_with_open_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("YASCAREER_DB_PATH", str(tmp_path / "d" / "y.db"))
    monkeypatch.setattr(desktop, "PREFERRED_PORT", 0)
    cv = _pdf(tmp_path)
    assert desktop.main(["--smoke", str(cv), "-psn_0_1"]) == 0
    out = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert out["ok"] and out["inbox"][0]["name"] == "cv.pdf"


def test_launcher_smoke_bad_file_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("YASCAREER_DB_PATH", str(tmp_path / "d" / "y.db"))
    monkeypatch.setattr(desktop, "PREFERRED_PORT", 0)
    bad = tmp_path / "evil.exe"
    bad.write_text("x")
    assert desktop.main(["--smoke", str(bad)]) == 1
