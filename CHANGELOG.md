# Changelog

## 0.1.0 (release candidate, unreleased)
- Local-first job discovery from authorized feeds (Arbeitnow, Remotive, Greenhouse), explainable scoring, dedupe, application workspace, interviews, rejection tracking, backup/restore/export, installable PWA, optional Obscura engine and local Ollama.
- Security: SSRF guard for feeds, Host/Origin checks, upload and restore caps, HTML escaping, no-store API, 0600 database (audit YC-AUD-001..010).
- Application history timeline, Reminders view (overdue/today/upcoming, optional browser notifications), restore preview with automatic safety copy, server-side date validation, offline/unreachable-server banner, demo no longer overwrites a real profile.
- UI fixes: sidebar footer overflow, phone navigation strip, text contrast; service worker now refreshes cached assets.
- UI: adopted Yasora Jasmine Glass design system v0.4.0 (YasMemora Midnight glass, `data-product="yascareer"` gold accent), vendored under `static/yds/`; no remote fetches.
