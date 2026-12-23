"""In-app update from GitHub Releases: check, verify, install. No telemetry, no bundled token.

The browser never talks to GitHub (CSP connect-src 'self'); only this module does.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from yascareer import __version__
from yascareer.backup import create_sqlite_backup_file
from yascareer.db import utc_now

UPDATE_REPO = os.environ.get("YASCAREER_UPDATE_REPO", "Yasora-Labs/YasCareer")  # owner/repo
API_BASE = "https://api.github.com"
USER_AGENT = "yasora-updater"
CHECK_INTERVAL = timedelta(hours=24)
MAX_ASSET_BYTES = 100 * 1024 * 1024
_SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+.*)?$")
_PREFS = {"update_auto_check": True, "update_beta_channel": False}


class UpdateError(Exception):
    """User-presentable update failure."""


def parse_version(text: str) -> tuple[int, int, int, tuple]:
    """Semver key: a prerelease sorts below its release."""
    m = _SEMVER.match(text.strip())
    if not m:
        raise ValueError(f"not a semantic version: {text!r}")
    pre = m.group(4)
    pre_key: tuple = (1,) if pre is None else (
        0,
        *((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")),
    )
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), pre_key


def is_newer(candidate: str, installed: str) -> bool:
    try:
        return parse_version(candidate) > parse_version(installed)
    except ValueError:
        return False


# ---- small key/value state in the existing app_settings table (not exposed by /api/settings) ----
def _get(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value_json FROM app_settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value_json"])
    except ValueError:
        return default


def _set(conn: sqlite3.Connection, key: str, value: Any) -> None:
    now = utc_now()
    with conn:
        conn.execute(
            "INSERT INTO app_settings (key, value_json, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, "
            "updated_at = excluded.updated_at",
            (key, json.dumps(value), now),
        )


def get_prefs(conn: sqlite3.Connection) -> dict[str, bool]:
    return {k: bool(_get(conn, k, d)) for k, d in _PREFS.items()}


def set_prefs(conn: sqlite3.Connection, updates: dict[str, Any]) -> dict[str, bool]:
    for key in _PREFS:
        if updates.get(key) is not None:
            _set(conn, key, bool(updates[key]))
    return get_prefs(conn)


def skip_version(conn: sqlite3.Connection, version: str) -> None:
    parse_version(version)
    _set(conn, "update_skipped_version", version)


# ---- access token: optional, user supplied, read-only. File 0600 next to the DB. ----
# shortcut: plain 0600 file (no keyring dependency); use the OS keychain if keyring is added.
def _token_path(db_path: Path) -> Path:
    return Path(db_path).parent / "update_token"


def get_token(db_path: Path) -> str | None:
    p = _token_path(db_path)
    return p.read_text().strip() or None if p.exists() else None


def set_token(db_path: Path, token: str | None) -> None:
    p = _token_path(db_path)
    if not token:
        p.unlink(missing_ok=True)
        return
    token = token.strip()
    if not re.fullmatch(r"[A-Za-z0-9_\-.]{8,255}", token):
        raise UpdateError("That does not look like a GitHub access token.")
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(token)


# ---- GitHub ----
def _headers(token: str | None, accept: str = "application/vnd.github+json") -> dict[str, str]:
    h = {"User-Agent": USER_AGENT, "Accept": accept}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _pick_release(client: httpx.Client, token: str | None, beta: bool) -> dict | None:
    url = f"{API_BASE}/repos/{UPDATE_REPO}/releases" + ("?per_page=10" if beta else "/latest")
    resp = client.get(url, headers=_headers(token), timeout=10.0)
    if resp.status_code in (401, 403, 404):
        raise PermissionError(resp.status_code)
    resp.raise_for_status()
    data = resp.json()
    releases = data if isinstance(data, list) else [data]
    usable = [
        r for r in releases
        if not r.get("draft") and (beta or not r.get("prerelease"))
        and _valid_tag(r.get("tag_name", ""))
    ]
    return max(usable, key=lambda r: parse_version(r["tag_name"]), default=None)


def _valid_tag(tag: str) -> bool:
    try:
        parse_version(tag)
        return True
    except ValueError:
        return False


def desktop_asset_pattern(system: str, machine: str, appimage: bool = False) -> re.Pattern | None:
    """Release-asset name for this OS (desktop builds, see docs/BUILD_DESKTOP.md)."""
    if system == "Darwin":
        arch = "arm64" if machine.lower() in ("arm64", "aarch64") else "x64"
        return re.compile(rf"^YasCareer-.+-macos-{arch}\.dmg$")
    if system == "Windows":
        return re.compile(r"^YasCareer-.+-windows-x64-setup\.exe$")
    if system == "Linux":
        ext = r"x86_64\.AppImage" if appimage else r"amd64\.deb"
        return re.compile(rf"^YasCareer-.+-linux-{ext}$")
    return None


def _is_desktop() -> bool:
    return bool(getattr(sys, "frozen", False))


def _find_assets(release: dict, desktop: bool | None = None) -> tuple[dict | None, dict | None]:
    """(installable asset, checksum file). A pip install wants the wheel; a packaged desktop app
    wants the installer built for its own OS."""
    desktop = _is_desktop() if desktop is None else desktop
    pattern = (
        desktop_asset_pattern(
            platform.system(), platform.machine(), bool(os.environ.get("APPIMAGE"))
        ) if desktop else None
    )
    wheel = sums = None
    for a in release.get("assets", []):
        name = a.get("name", "")
        if desktop:
            if pattern and pattern.match(name):
                wheel = a
        elif name.endswith(".whl") and name.startswith("yascareer-"):
            wheel = a
        if name in ("SHA256SUMS", "SHA256SUMS.txt"):
            sums = a
    return wheel, sums


def check_for_updates(
    conn: sqlite3.Connection,
    db_path: Path,
    *,
    manual: bool = False,
    client: httpx.Client | None = None,
    now: datetime | None = None,
    installed: str = __version__,
) -> dict[str, Any]:
    """Return {status, current, latest?, notes?}. Statuses: disabled, throttled, up_to_date,
    available, skipped, private, offline. Auto checks run at most once per 24 hours."""
    now = now or datetime.now(timezone.utc)
    prefs = get_prefs(conn)
    base = {"status": "", "current": installed, **prefs}
    if not manual:
        if not prefs["update_auto_check"]:
            return {**base, "status": "disabled"}
        last = _get(conn, "update_last_check")
        if last and now - datetime.fromisoformat(last) < CHECK_INTERVAL:
            return {**base, "status": "throttled"}
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    try:
        _set(conn, "update_last_check", now.isoformat())
        try:
            release = _pick_release(client, get_token(db_path), prefs["update_beta_channel"])
        except PermissionError:
            return {**base, "status": "private"}
        except (httpx.HTTPError, ValueError):
            return {**base, "status": "offline"}
    finally:
        if own:
            client.close()
    if release is None or not is_newer(release["tag_name"], installed):
        return {**base, "status": "up_to_date"}
    latest = release["tag_name"].lstrip("v")
    wheel, sums = _find_assets(release)
    if wheel is None or sums is None:
        return {**base, "status": "up_to_date",
                "note": "Release has no installable asset for this system, or no SHA256SUMS."}
    info = {**base, "latest": latest, "notes": (release.get("body") or "")[:4000],
            "prerelease": bool(release.get("prerelease"))}
    if _get(conn, "update_skipped_version") == latest and not manual:
        return {**info, "status": "skipped"}
    return {**info, "status": "available"}


def _asset_url_ok(url: str) -> bool:
    return url.startswith(f"https://github.com/{UPDATE_REPO}/releases/download/") or url.startswith(
        f"{API_BASE}/repos/{UPDATE_REPO}/releases/assets/"
    )


def _download(client: httpx.Client, asset: dict, token: str | None, dest: Path) -> None:
    url = asset.get("url") if token else asset.get("browser_download_url")
    url = url or asset.get("browser_download_url", "")
    if not _asset_url_ok(url):
        raise UpdateError("Refusing an asset outside the configured repository (HTTPS only).")
    size = 0
    with client.stream("GET", url, headers=_headers(token, "application/octet-stream"),
                       timeout=60.0) as resp:
        resp.raise_for_status()
        if resp.url.scheme != "https":
            raise UpdateError("Refusing a non-HTTPS download.")
        with dest.open("wb") as fh:
            for chunk in resp.iter_bytes():
                size += len(chunk)
                if size > MAX_ASSET_BYTES:
                    raise UpdateError("Download is larger than the 100 MB limit.")
                fh.write(chunk)


def verify_sha256(path: Path, sums_text: str) -> None:
    """Raise unless `path`'s SHA256 matches its line in a `shasum -a 256` style file."""
    want = None
    for line in sums_text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == path.name:
            want = parts[0].lower()
    if want is None:
        raise UpdateError("SHA256SUMS has no entry for the downloaded file.")
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != want:
        raise UpdateError("Checksum mismatch: the download was refused and nothing was installed.")


def pre_update_backup(conn: sqlite3.Connection, db_path: Path, to_version: str) -> Path:
    dest_dir = Path(db_path).parent / "update-backup"
    dest_dir.mkdir(mode=0o700, exist_ok=True)
    dest = dest_dir / f"pre-update-{to_version}.db"
    create_sqlite_backup_file(conn, dest)
    return dest


def _pip_install(wheel: Path) -> None:
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "--no-input", str(wheel)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, shell=False)
    if proc.returncode != 0:
        raise UpdateError("The installer failed: " + (proc.stderr or proc.stdout)[-300:].strip())


def _save_installer(path: Path) -> Path:
    """Desktop builds cannot replace themselves: keep the verified installer in Downloads and let
    the user run it (never executed from here)."""
    dest_dir = Path.home() / "Downloads"
    dest_dir = dest_dir if dest_dir.is_dir() else Path.home()
    dest = dest_dir / path.name
    shutil.copyfile(path, dest)
    return dest


def apply_update(
    conn: sqlite3.Connection,
    db_path: Path,
    *,
    client: httpx.Client | None = None,
    install=None,
    installed: str = __version__,
) -> dict[str, Any]:
    """Download the latest wheel, verify its SHA256, back up data, then pip-install it.
    User data (the database directory) is never modified except for the backup copy."""
    desktop = _is_desktop()
    install = install or (_save_installer if desktop else _pip_install)
    manual_check = check_for_updates(conn, db_path, manual=True, client=client, installed=installed)
    if manual_check["status"] != "available":
        raise UpdateError("No update is available.")
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    token = get_token(db_path)
    try:
        release = _pick_release(client, token, get_prefs(conn)["update_beta_channel"])
        wheel, sums = _find_assets(release, desktop)
        with tempfile.TemporaryDirectory(prefix="yascareer-update-") as tmp:
            wheel_path = Path(tmp) / Path(wheel["name"]).name
            sums_path = Path(tmp) / "SHA256SUMS"
            _download(client, sums, token, sums_path)
            _download(client, wheel, token, wheel_path)
            verify_sha256(wheel_path, sums_path.read_text())
            latest = manual_check["latest"]
            backup = pre_update_backup(conn, db_path, latest)
            _set(conn, "update_pending", {"from": installed, "to": latest, "backup": str(backup)})
            saved = install(wheel_path)
    except (httpx.HTTPError, PermissionError) as exc:
        raise UpdateError("Could not download the update.") from exc
    finally:
        if own:
            client.close()
    if desktop:
        return {"status": "downloaded", "from": installed, "to": latest, "path": str(saved)}
    return {"status": "installed", "from": installed, "to": latest, "restart_required": True}


def finish_pending_update(conn: sqlite3.Connection, installed: str = __version__) -> dict | None:
    """Call on startup. If the pending update took effect, drop its backup; otherwise report it."""
    pending = _get(conn, "update_pending")
    if not pending:
        return None
    if installed == pending["to"]:
        Path(pending["backup"]).unlink(missing_ok=True)
        _set(conn, "update_pending", None)
        return None
    return pending if Path(pending["backup"]).exists() else None


def rollback_data(conn: sqlite3.Connection, db_path: Path) -> dict[str, Any]:
    """Offer to restore the pre-update database copy (the app code is reinstalled with pip)."""
    pending = _get(conn, "update_pending")
    if not pending or not Path(pending["backup"]).exists():
        raise UpdateError("No pre-update backup is available.")
    src = sqlite3.connect(pending["backup"])
    try:
        src.backup(conn)
    finally:
        src.close()
    _set(conn, "update_pending", None)
    return {"status": "restored", "reinstall": f"pip install yascareer=={pending['from']}"}
