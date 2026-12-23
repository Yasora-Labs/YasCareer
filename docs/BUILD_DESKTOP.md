# Desktop apps (macOS, Windows, Linux)

The desktop app is the unchanged local web app (FastAPI on `127.0.0.1`) inside a native window
([pywebview](https://pywebview.flowrl.com): WKWebView on macOS, WebView2 on Windows, Qt WebEngine on
Linux), frozen with PyInstaller. No rewrite, no Node/Electron. Entry point: `yascareer-desktop`
(`src/yascareer/desktop.py`). Data lives in the OS user-data folder (`~/Library/Application
Support/YasCareer`, `%APPDATA%\YasCareer`, `~/.local/share/YasCareer`), not next to the app.

If no native window toolkit can be loaded, the launcher falls back to opening your default browser.

## Build locally

```sh
uv sync --dev --group desktop            # Linux also: --group desktop-linux
uv run pyinstaller --noconfirm --distpath dist-desktop --workpath build-desktop packaging/yascareer.spec
dist-desktop/YasCareer.app/Contents/MacOS/YasCareer --smoke some.pdf   # CI-style self-check
```

CI (`.github/workflows/desktop.yml`, manual or on packaging PRs) builds on macos-latest (arm64),
macos-15-intel (x64), windows-latest, ubuntu-22.04, smoke-tests each frozen binary, packages and
uploads artifacts plus one merged `SHA256SUMS`. It never tags or publishes. To release, attach
the artifacts **and** `SHA256SUMS` to a GitHub Release by hand (`gh release upload`).

## Asset names (what the in-app updater picks)

| OS | Asset | Picked when |
|---|---|---|
| macOS | `YasCareer-<v>-macos-arm64.dmg` / `-macos-x64.dmg` | Apple silicon / Intel |
| Windows | `YasCareer-<v>-windows-x64-setup.exe` (also `-portable.zip`, not auto-picked) | any |
| Linux | `YasCareer-<v>-linux-x86_64.AppImage` / `YasCareer-<v>-linux-amd64.deb` | running as AppImage / otherwise |

A frozen app verifies the installer against `SHA256SUMS`, saves it to Downloads and tells you to
open it; it never runs it. A pip install still updates from the wheel. The size cap (100 MB) is
unchanged: the Linux Qt build may exceed it, in which case raise `MAX_ASSET_BYTES` or use the
browser fallback build.

## "Open with" integration

Registered types are the app's real importers: PDF, TXT, MD (CV import) and JSON (backup restore).
SQLite backups are export-only, so `.db` is not registered.

- **macOS**: `CFBundleDocumentTypes` + an imported Markdown UTI, rank *Alternate* (never steals defaults).
  Right-click > Open With > YasCareer. No Finder Quick Action (skipped, not trivial to ship unsigned).
- **Windows**: the installer writes `Applications\YasCareer.exe` + `OpenWithList` for the four
  extensions (never the default handler) and a *Send to* shortcut. Per-user install by default.
- **Linux**: `.desktop` with `MimeType=` for the four types. All are in shared-mime-info, so no custom
  mime XML. Note: `.deb` installs update the menu cache automatically; AppImage needs a desktop integrator.

How a file is handled (`src/yascareer/inbox.py`): argv, the macOS open-file event or a second launch
(forwarded through an on-disk inbox next to the database) is validated (extension allow-list, regular
file after resolving symlinks, size limits matching the importers, PDF magic bytes), parked under an
opaque id and offered in a dialog. "Load it" only fills the existing import/restore form; you still
press the button (restore shows its preview first). Paths never reach the browser and are
re-validated at read time. Nothing is executed or auto-imported.

## Signing, notarization, SmartScreen (builds are unsigned)

- **macOS**: ad-hoc signed only. Downloaded copies are quarantined: Gatekeeper says it "cannot be
  verified"; the user must right-click > Open (or System Settings > Privacy & Security > Open Anyway).
  Fixing it needs an Apple Developer ID (99 USD/year) plus notarization.
- **Windows**: unsigned exes trigger SmartScreen ("Windows protected your PC" > More info > Run
  anyway) until reputation builds; an OV/EV code-signing certificate removes it. Antivirus
  false positives on PyInstaller binaries are possible.
- **Linux**: no signing gate. AppImage needs `chmod +x` and libfuse2.
- Checksums only prove the download matches what was uploaded, not who built it.

## Rating

Settings > Rate YasCareer (1-5 stars) plus a once-per-version prompt (20 s after start, "Don't ask
again" is permanent). Stored locally in `app_settings`; no telemetry, no GitHub API calls, no token.
GitHub has no star rating, so after rating the app only offers links that open in your browser: the
repository page ("Star us") and a prefilled new-issue page ("Write a review"; Discussions are
disabled on this repo). You submit it yourself.
