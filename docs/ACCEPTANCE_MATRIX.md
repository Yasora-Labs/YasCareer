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

## Evidence (`docs/audit/`; screenshots are kept outside the repository)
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
- Semgrep 1.189.0 (`p/python` + `p/security-audit`, `--metrics=off`, rules downloaded, no code uploaded): 227 rules, 25 files, 0 findings (`docs/audit/semgrep.txt`).
- Keyboard-only pass (Orca browser, desktop, port 8791, synthetic demo data):
  - Skip link: first `Tab` focuses `Skip to content` (`#main`), `Enter` moves focus to `<main id="main" tabindex="-1">`.
  - Focus rings: caught and fixed missing `a:focus-visible` selector in `src/yascareer/static/styles.css` so links (`Skip to content`, `Open source`, `Export CSV`, `Export JSON`) receive the same `2px solid var(--accent)` ring as buttons and inputs.
  - Per-screen focusable inventory (`missingLabel: 0` on all 6 screens):
    - Discover: 17 focusable stops (Sync, Search, Work model, Country, Shortlisted, Show duplicates, Filter, job card actions). Job detail dialog: `Enter` opens, focus lands on `Close (Esc)`, `Escape` closes and returns focus to `Details & score`.
    - Profile & CV: 13 focusable stops (Sync, CV file/paste inputs, Parse into profile, profile fields).
    - Sources & Queue: 12 focusable stops (Sync, source name/adapter/URL/config, Add source, queue controls).
    - Applications: 14 focusable stops (Sync, Export CSV, Export JSON, stage/date/filter controls).
    - Reminders: 2 focusable stops (Sync, Enable desktop notifications) when empty.
    - Settings & Backup: 15 focusable stops (Sync, theme/dir/LLM/browser selects, backup/restore controls).
  - VoiceOver / screen-reader testing: **owner-only** (NOT TESTED).
- Manual build-matrix workflow (`51127368781` on `fafff71`): `ubuntu-latest` PASS (61 passed, 1 skipped) and `macos-15-intel` PASS (61 passed, 1 skipped) with byte-identical hashes (`whl: 5a027a82027a529e0694f441128de391372a4a904bdff13ed499b6a7c949fb61`, `tar.gz: 269adae8f401da94d73f4165f5f82c084a2d4c8b7d8eeaf71047537d5e9340d2`). `windows-latest` had 2 POSIX mode-bit assertion failures (`test_d7_restore_preview_and_safety_copy` and `test_db_file_and_new_dir_permissions`); guarded with `os.name == "posix"`. Artifact upload is impossible (repository Actions storage quota exhausted), hashes are printed in logs instead.

## Update after the YasMemora UI pass (10c37a7)
- RTL (forced `dir=rtl`, 1280 and 360 px, all six views): PASS, no horizontal overflow, nav pill and cards mirror via logical properties (`tests/test_responsive_nav.py`). No in-app RTL switch exists by design.
- Reduced motion: PASS by construction (`yds/base.css` rule; `styles.css` has no `transition`/`animation`), asserted in `tests/test_responsive_nav.py`.
- Test flake: not reproducible; 25 consecutive full-suite runs and 20 runs of the timing-sensitive files under 8 busy CPU loops, 0 failures.
- Still owner-only: VoiceOver, signing, merge/publish, licence and trademark.

