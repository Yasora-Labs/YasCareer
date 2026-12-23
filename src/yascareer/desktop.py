"""Desktop launcher: the unchanged local web app inside a native window (pywebview).

Single instance: if the app already answers on the port, extra launches (e.g. 'Open with') park
their files in the inbox (see inbox.py) and exit; the running window picks them up.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

from yascareer import __version__, inbox

PREFERRED_PORT = int(os.environ.get("YASCAREER_PORT", "8780"))


def data_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "YasCareer"


def _health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as r:
            return json.load(r).get("bind") == "127.0.0.1"
    except (OSError, ValueError, AttributeError):
        return False


def _free_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # same as uvicorn: ignore TIME_WAIT
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise OSError("No free local port.")


def _offer_all(db_path: Path, files: list[str]) -> list[str]:
    errors = []
    for f in files:
        try:
            inbox.offer(db_path, f)
        except (inbox.InboxError, OSError) as exc:
            errors.append(f"{Path(f).name}: {exc}")
    return errors


def _start_server(port: int):
    import uvicorn

    from yascareer.app import app

    # log_config=None: a windowed app has no stdout/stderr to configure.
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=port, log_config=None, loop="asyncio", http="h11", ws="none"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if _health(port):
            return server
        time.sleep(0.1)
    raise RuntimeError("The local server did not start.")


def _hook_macos_open_files(db_path: Path) -> None:
    """Finder 'Open with' arrives as an Apple event, not argv. Teach pywebview's app delegate."""
    try:
        import objc
        from webview.platforms.cocoa import BrowserView
    except ImportError:
        return

    def open_files(self, app, filenames):
        _offer_all(db_path, [str(f) for f in filenames])

    BrowserView.AppDelegate.application_openFiles_ = objc.selector(
        open_files, selector=b"application:openFiles:", signature=b"v@:@@")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="YasCareer desktop app.")
    ap.add_argument("files", nargs="*", help="Files to open (PDF, TXT, MD, JSON).")
    ap.add_argument("--smoke", action="store_true", help="Start, self-check, exit (for CI).")
    args, _ = ap.parse_known_args(argv)  # macOS may add -psn_* arguments
    files = [f for f in args.files if not f.startswith("-psn_")]

    os.environ.setdefault("YASCAREER_DB_PATH", str(data_dir() / "yascareer.db"))
    db_path = Path(os.environ["YASCAREER_DB_PATH"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None:
        sys.stdout = sys.stderr = open(os.devnull, "w")

    if not args.smoke and _health(PREFERRED_PORT):  # already running: forward and leave
        _offer_all(db_path, files)
        return 0

    port = _free_port(PREFERRED_PORT)
    server = _start_server(port)
    errors = _offer_all(db_path, files)
    for e in errors:
        print("Not opened:", e, file=sys.stderr)

    if args.smoke:
        pending = inbox.list_pending(db_path)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/inbox", timeout=3) as r:
            served = json.load(r)
        ok = served == pending and (not files or (len(served) >= 1 and not errors))
        result = json.dumps({"version": __version__, "port": port, "inbox": served, "ok": ok})
        print(result)
        # A windowed Windows exe has no console: CI reads the result from here.
        (db_path.parent / "smoke.json").write_text(result)
        server.should_exit = True
        return 0 if ok else 1

    url = f"http://127.0.0.1:{port}/"
    try:
        import webview

        webview.settings["ALLOW_DOWNLOADS"] = True  # Backup / export buttons
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True  # GitHub links
        webview.create_window("YasCareer", url, width=1280, height=860, min_size=(900, 600))
        if sys.platform == "darwin":
            _hook_macos_open_files(db_path)
        webview.start()
    except Exception as exc:  # no GUI toolkit (e.g. Linux without Qt/GTK): use the browser
        import webbrowser

        print(f"Native window unavailable ({exc}); opening your browser instead.", file=sys.stderr)
        webbrowser.open(url)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
    server.should_exit = True
    return 0


if __name__ == "__main__":
    sys.exit(main())
