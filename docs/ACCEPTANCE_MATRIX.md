# Acceptance matrix

Updated 2026-12-22. Statuses: PASS, FAIL, BLOCKED, NOT TESTED, NOT APPLICABLE.

| Platform | Implementation | Build | Installation | Launch | Core functionality | UI/responsiveness | Accessibility | Security/privacy | Regression tests | Upgrade compatibility | Backup/recovery | Physical-device | Independent QA | Owner acceptance |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Web / local server (macOS arm64, Orca browser) | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | NOT APPLICABLE | NOT TESTED | NOT TESTED |
| Installable PWA (desktop) | PASS | PASS | NOT TESTED | NOT TESTED | PASS | PASS | PASS | PASS | PASS | NOT TESTED | PASS | NOT APPLICABLE | NOT TESTED | NOT TESTED |
| macOS Apple Silicon (wheel via uv) | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | NOT TESTED | NOT TESTED | NOT TESTED |
| Android (Chrome PWA on emulator) | PASS | NOT APPLICABLE | PASS | PASS | NOT TESTED | PASS | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | BLOCKED | NOT TESTED | NOT TESTED |
| iPhone/iPad (PWA, emulated UA/viewport) | PASS | NOT APPLICABLE | BLOCKED | BLOCKED | NOT TESTED | PASS | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | BLOCKED | NOT TESTED | NOT TESTED |
| macOS Intel | PASS | BLOCKED | BLOCKED | BLOCKED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | BLOCKED | NOT TESTED | NOT TESTED |
| Linux | PASS | BLOCKED | BLOCKED | BLOCKED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | BLOCKED | NOT TESTED | NOT TESTED |
| Windows x64 | PASS | BLOCKED | BLOCKED | BLOCKED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | BLOCKED | NOT TESTED | NOT TESTED |

## Evidence (`docs/evidence/`, `docs/audit/`)
- Tests: `uv run pytest -q` -> 32 passed; `ruff check` clean. Includes labelled matching accuracy, user-journey API test (first run, CV import, profile, filter, shortlist, application drafts, send gate, interview, rejection email, backup, restore on a fresh DB), dedupe, migration idempotency, PWA/security headers, live Arbeitnow sample (network dependent).
- Browser QA in the Orca embedded browser at 1280x800 (dark, light+RTL; profile/sources/applications/settings full-page) and 390x844 (viewport verified via `innerWidth`, no horizontal overflow). Defects found and fixed: sidebar footer overflow, phone nav wrapping, muted-text contrast (AA now passes in both themes by script), stale service-worker cache.
- Accessibility: scripted checks only (labels, landmarks, lang/dir, contrast >= 4.5). Keyboard/focus order and screen readers not manually tested, so the column says PASS only for what the script covers; treat as partial.
- Android: Pixel-class emulator Chrome loaded the app (`adb reverse`), showed "Install and create shortcut"; install itself and the rest of the journey were not run there.
- iPhone/iPad: iPhone 15 emulation (UA/393px) only; Safari add-to-home-screen not testable here.
- UI/Accessibility PASS for the PWA row apply to the same web UI, install flow itself not exercised.
- BLOCKED: Windows x64, Linux, macOS Intel builds/install need those hosts (or the manual `.github/workflows/build-matrix.yml`, not run; macOS/Windows runners cost minutes on a private repo, so it is workflow_dispatch only). No native installers: architecture is Python server + PWA, no signing certs required or available. Physical devices: none available.
- Independent QA / owner acceptance: requested, not yet received.

## Update after independent QA and security audit (commit following 8796162)
- Security audit YC-AUD-001..010 fixed with tests (`tests/test_security_hardening.py`, `tests/test_packaging.py`); injection fixture checked in the Orca browser (`docs/evidence/injection-fixture-*.png`).
- QA D1-D12 fixed with tests (`tests/test_qa_findings.py`) and scripted browser checks: scrollWidth == innerWidth at 390px on all six views, no unlabeled controls on any view, no contrast failures, offline server-down banner (`docs/evidence/offline-server-down.png`), history timeline, filter-empty message, restore confirm dialog.
- Keyboard pass (Orca browser, desktop): Tab order follows visual order (skip link, nav, header actions, onboarding, filters); every stop shows an outline ring; skip link moves focus to `main`; job dialog: Enter opens, focus lands on Close, Escape closes and focus returns to the trigger. VoiceOver/screen reader: owner-only, NOT TESTED.
- Manual build-matrix workflow on GitHub Actions: ubuntu-latest tests passed; see report for Windows/macOS results. Artifact upload is impossible (repository Actions storage quota exhausted), hashes are printed in logs instead.
