# YasCareer Cross-Platform Strategy

Date: 2026-12-22
Architecture: Single shared codebase (`src/yascareer/` FastAPI + SQLite + zero-build HTML/CSS/JS static UI).

## Guiding Principle

YasCareer uses **one shared architecture** across all platforms: a local-first Python 3.11+ FastAPI service backed by SQLite (`WAL` mode) and a responsive zero-build static frontend (`index.html`, `styles.css`, `app.js`). There are **no duplicate codebases** per OS.

Browser compatibility alone does **not** constitute native installability. A web UI running in a browser tab is not a native desktop/mobile app or an installable PWA until an explicit `manifest.webmanifest`, service worker, and platform packaging exist and are tested on that target.

Earlier browser results below describe the environment tested at the time. Recheck the target build in Paseo before recording a new result.

## Platform Evaluation

### Desktop Platforms (Localhost Service + Browser / Wrapper)

1. **macOS Apple Silicon (arm64)**
   - **Runtime:** Python 3.11+ (`uv` / `.venv`), FastAPI + Uvicorn bound to `127.0.0.1:8780`, SQLite WAL.
   - **Delivery:** Runs natively via `./run.sh` or `uv run yascareer` and opens in a modern browser. Use Paseo’s desktop browser for interactive checks with synthetic data. Keep repeatable browser tests in the project test suite.
   - **Future Native Wrapper (if needed):** Tauri or PyInstaller/Briefcase bundling the Python/SQLite sidecar without rewriting the UI.
   - **Current Status:** `PASS` (verified live on this host).

2. **macOS Intel (x86_64)**
   - **Runtime:** Same pure-Python + `pypdf`/`fastapi`/`uvicorn` stack; no arm64-only native extensions.
   - **Current Status:** `NOT TESTED` (no x86_64 Mac hardware in this QA run).

3. **Linux (x86_64 / arm64)**
   - **Runtime:** Standard Python 3.11+ and SQLite3; `run.sh` and `pyproject.toml` are POSIX-compatible.
   - **Delivery:** Localhost web UI (`127.0.0.1:8780`), optional systemd user service, or AppImage/Flatpak wrapper.
   - **Current Status:** `NOT TESTED` (not executed on a Linux host in this QA run).

4. **Windows x64**
   - **Runtime:** Python 3.11+ and SQLite3 work natively; `run.sh` is POSIX shell, so Windows users launch via `uv run yascareer` or a future `run.ps1` / MSIX / Tauri wrapper.
   - **Caveats:** File path handling uses `pathlib.Path`; `tempfile.mkstemp` cleanup in `BackgroundTask` works on Windows once the file handle is closed (`os.close(fd)`).
   - **Current Status:** `NOT TESTED` (not executed on a Windows host in this QA run).

### Mobile Platforms & PWA Wrapper Strategy

5. **Android**
   - **Constraint:** Running a persistent Python + SQLite background worker directly inside a standard Android APK/WebView is non-trivial without a Python-on-Android runtime (e.g., Chaquopy/Briefcase) and is subject to Android Doze/background execution limits.
   - **Recommended Strategy:** Companion-host mode (mobile browser connecting over private Tailscale/LAN to the user's desktop YasCareer instance) or a future Capacitor/TWA wrapper once a PWA manifest is added.
   - **Current Status:** `NOT APPLICABLE` as a standalone local Python daemon; `NOT TESTED` as a companion web client.

6. **iOS / iPadOS**
   - **Constraint:** iOS prohibits arbitrary background daemon processes in WebKit/PWAs and aggressively suspends background tabs/workers. Python/Uvicorn cannot run natively inside an iOS PWA.
   - **Recommended Strategy:** Companion-host client only (Safari/WebKit connecting to a user-owned desktop/home server over encrypted private network). Continuous background feed syncing and SQLite storage stay on the host.
   - **Current Status:** `NOT APPLICABLE` as a standalone local Python daemon; `NOT TESTED` as a companion web client.

7. **Modern Browser / PWA Wrapper**
   - **Current State:** Responsive CSS grid (`max-width: 900px` and `480px` breakpoints), dark/light themes, RTL/LTR support, offline detection (`navigator.onLine` banner), `manifest.webmanifest`, `sw.js` service worker (shell precache, network-first `/api/*` without caching personal API errors, safe `SKIP_WAITING` lifecycle), geometric jasmine SVG and 192×192 / 512×512 PNG icons, strict CSP/security headers, and an honest `beforeinstallprompt` install readiness control.
   - **Previous validation:** `PASS` locally (manifest, SW registration, cache, dark/light, RTL/LTR, and icons verified in Orca embedded browser and `pytest -v`).

## Platform Acceptance Matrix

Statuses strictly use: `PASS`, `FAIL`, `BLOCKED`, `NOT TESTED`, `NOT APPLICABLE`.

| Platform | Target Mode | Status | Notes / Evidence |
| --- | --- | --- | --- |
| macOS Apple Silicon | Localhost service + browser UI | `PASS` | `ruff check .`, `pytest -v` (22 passed), and live Orca browser QA on `127.0.0.1:8780` |
| macOS Intel (x86_64) | Localhost service + browser UI | `NOT TESTED` | Architecture compatible; no x86_64 Mac available in this run |
| Linux (x86_64 / arm64) | Localhost service + browser UI | `NOT TESTED` | POSIX scripts and Python 3.11+ compatible; not executed on Linux host |
| Windows x64 | Localhost service (`uv run yascareer`) | `NOT TESTED` | `pathlib.Path` compatible; `run.sh` is POSIX-only; not executed on Windows |
| Android | Standalone local Python daemon | `NOT APPLICABLE` | Mobile OS does not natively host Python/Uvicorn background workers |
| Android | Companion web client / PWA | `NOT TESTED` | Manifest & SW ready; not executed on Android hardware |
| iOS / iPadOS | Standalone local Python daemon | `NOT APPLICABLE` | iOS suspends background workers and disallows local Python daemons in WebKit |
| iOS / iPadOS | Companion web client / PWA | `NOT TESTED` | Companion-host only; not executed on iOS hardware |
| Modern Browser (PWA) | Standalone installable PWA | `PASS` | Verified `/manifest.webmanifest`, `/sw.js` (`no-cache, no-store`), 192/512 PNG + SVG icons, CSP headers, and live SW registration in Orca embedded browser |
