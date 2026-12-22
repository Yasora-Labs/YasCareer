# Acceptance matrix

Updated 2026-12-22. Statuses: PASS, FAIL, BLOCKED, NOT TESTED, NOT APPLICABLE.

| Platform | Implementation | Build | Installation | Launch | Core functionality | UI/responsiveness | Accessibility | Security/privacy | Regression tests | Upgrade compatibility | Backup/recovery | Physical-device | Independent QA | Owner acceptance |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Web / local server (macOS, 127.0.0.1:8780) | PASS | PASS | PASS | PASS | PASS | NOT TESTED | NOT TESTED | PASS | PASS | PASS | PASS | NOT APPLICABLE | NOT TESTED | NOT TESTED |
| Installable PWA (desktop/Android/iOS Safari) | PASS | PASS | NOT TESTED | NOT TESTED | PASS | NOT TESTED | NOT TESTED | PASS | PASS | NOT TESTED | PASS | BLOCKED | NOT TESTED | NOT TESTED |
| macOS Apple Silicon (wheel via uv) | PASS | PASS | NOT TESTED | PASS | PASS | NOT TESTED | NOT TESTED | PASS | PASS | PASS | PASS | NOT TESTED | NOT TESTED | NOT TESTED |
| macOS Intel | PASS | BLOCKED | BLOCKED | BLOCKED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | BLOCKED | NOT TESTED | NOT TESTED |
| Linux | PASS | NOT TESTED | BLOCKED | BLOCKED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | BLOCKED | NOT TESTED | NOT TESTED |
| Windows x64 | PASS | BLOCKED | BLOCKED | BLOCKED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | BLOCKED | NOT TESTED | NOT TESTED |
| Android (PWA only; no native wrapper) | PASS | NOT APPLICABLE | BLOCKED | BLOCKED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | BLOCKED | NOT TESTED | NOT TESTED |
| iPhone/iPad (PWA only) | PASS | NOT APPLICABLE | BLOCKED | BLOCKED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT TESTED | BLOCKED | NOT TESTED | NOT TESTED |

## Evidence and reasons
- Tests: `uv run pytest -q` -> 31 passed (incl. labelled matching accuracy, dedupe, migration idempotency, backup/restore, security headers, PWA). Unit/integration tests only; not user-journey tests.
- Build: `uv build` -> `dist/` wheel + sdist (SHA-256 in `dist/SHA256SUMS.txt` locally; dist is gitignored).
- UI/responsiveness, Accessibility: NOT TESTED in this pass. The Orca embedded browser CLI exposes only `identity`; no navigation/screenshot command was available, and Chrome/Playwright are disallowed for visual QA. 1280x800 and 390x844 screenshots remain outstanding. Dark/light and RTL toggles exist in code (`app.js applyThemeAndDir`) but are unverified visually.
- Windows/Linux/Intel/Android/iOS install+launch: BLOCKED, no such host/device on this Mac; no signing certificates; no native installers built (PWA + Python wheel is the shared-code strategy, see `PLATFORM_STRATEGY.md`).
- Live feed test (`test_live_bounded_arbeitnow_sample`) runs against the authorized Arbeitnow API when the network is available.
- Independent QA and owner acceptance: not yet performed.
