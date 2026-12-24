# Changelog

## 0.2.0

- **Visual CV Studio & Matching Visual A4 Cover Letters:** Persistent `cv_design` in SQLite (included in JSON backup/restore) with local photo upload and browser webcam capture, 1-column/2-column layouts, 5 accent themes, typography (`sans`, `serif`, `humanist`) and density (`comfortable`, `compact`, `spacious`) presets, section reordering, Main/Sidebar placement, curated SVG section icons, live A4 preview, and standalone print-ready Visual A4 HTML exports for both CVs and Cover Letters alongside single-column ATS PDF/DOCX/Markdown exports.
- **Local Analytics & Conversion Funnel:** New `GET /api/analytics` endpoint and **Applications** dashboard showing pipeline conversion (`Discovered` → `Shortlisted` → `Applied` → `Confirmed Sent` → `Interviewing` → `Offers`), source and country response rates, and top missing skills across active roles.
- **Precision Matching & Feedback Loop:** CEFR language level extraction (A1–C2), years-of-experience parsing, FX-normalized salary comparison (EUR/CHF/USD/GBP), exact skill-match percentages, and Dismiss / Block-company controls with unblock management in Settings.
- **Scheduled Autopilot, `.eml` Watcher & Notification Center:** Configurable background Autopilot cycles that sync enabled sources, ingest `.eml` job alerts from a local folder, score jobs, run Auto-Apply batch preparation, and post local notifications + a Daily Digest.
- **Bilingual EN/DE Tailoring, ATS PDF Export & Interview Prep:** Automatic English/German tailored CV and cover letter packs, pure-Python ATS PDF export, AI grounding diff verification to flag unverified skills, and role+company **Prepare for interview** briefs.
- **Expanded Germany (DE), Switzerland (CH), Austria (AT) & Global Sources:** Added Jobicy, Himalayas, RemoteOK, The Muse, SwissDevJobs/GermanTechJobs RSS packs, exact `opened_at` job timestamps, newest-first sorting, and Assisted **Auto-Apply Mode** with explicit `CONFIRM SEND` batch confirmation.
- **PWA Cache Refresh:** Bumped service worker cache to `yascareer-shell-v20` and added `/static/cv-print.css` to cached shell assets.

## 0.1.2

- New Yasora Labs icon on every platform and installer; larger header mark and a soft background mark.
- The rating thank-you message is laid out on its own line.

## 0.1.1
- Optional AI writing help for the CV and cover letter: a local Ollama model (install and pick it in Settings), Claude Code, Codex, OpenCode or Antigravity. Off by default; command line tools run with their own tools switched off; nothing is saved or sent until you press the button.
- The cover letter and the CV for each application can be edited and saved on the Applications page.
- Desktop apps for macOS, Windows and Linux, and an Android app that connects to YasCareer on your computer.

## 0.1.0 (release candidate, unreleased)
- Local-first job discovery from authorized feeds (Arbeitnow, Remotive, Greenhouse), explainable scoring, dedupe, application workspace, interviews, rejection tracking, backup/restore/export, installable PWA, optional Obscura engine and local Ollama.
- Security: SSRF guard for feeds, Host/Origin checks, upload and restore caps, HTML escaping, no-store API, 0600 database (audit YC-AUD-001..010).
- Application history timeline, Reminders view (overdue/today/upcoming, optional browser notifications), restore preview with automatic safety copy, server-side date validation, offline/unreachable-server banner, demo no longer overwrites a real profile.
- UI fixes: sidebar footer overflow, phone navigation strip, text contrast; service worker now refreshes cached assets.
- UI: adopted Yasora Jasmine Glass design system v0.4.0 (YasMemora Midnight glass, `data-product="yascareer"` gold accent), vendored under `static/yds/`; no remote fetches.
- UI: YasMemora look for the whole app: centred floating glass pill nav (bottom pill on phones), 32px heading, 28px bordered cards, outlined 14px buttons with icons, navy-grey dark neutrals (#101116/#15161c; light theme unchanged), tab labels shortened to one word (page titles keep full names). Verified in-browser at 1280 and 360 px, LTR and RTL (no overflow); reduced-motion is covered by the DS base.css rule and the app CSS defines no motion (regression tests added).
- UI: accent switched from gold to the YasMemora lilac (#bdb4ea dark, #5b4bc4 light) by vendoring the unpushed design-system v0.5.0 tokens (pinned commit 169a708); contrast checked >= 4.5:1 in tests.
- PWA icons (SVG, 192 and 512 PNG) recoloured to the lilac accent #bdb4ea on #101116; mark shape unchanged.
- In-app updates from GitHub Releases: daily or manual check, glass dialog (Update now / Later / Skip this version), SHA256-verified install via pip with a pre-update data backup, optional read-only token for private repos, beta toggle; see docs/RELEASING.md.

## Unreleased
- Desktop apps (pywebview + PyInstaller) for macOS, Windows, Linux with a CI build matrix; "Open with" file associations; per-OS update assets; local 1-5 star rating. See docs/BUILD_DESKTOP.md.
