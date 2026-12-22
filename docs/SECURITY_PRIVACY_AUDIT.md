# Security and privacy audit

Internal checks plus the independent Security & Compliance audit of `51a498b` (findings YC-AUD-001..010, all addressed below).

| Check | Tool | Result |
|---|---|---|
| Dependency CVEs (runtime + dev, lockfile export) | pip-audit | none (pytest bumped to 9.x, fixes CVE-2025-71176) |
| SAST | bandit 1.9 | 0 high; 8 medium B608 f-string SQL = false positives: only server-side literal column names are interpolated, values are bound parameters |
| SAST | semgrep 1.189 `p/python` + `p/security-audit` | 0 findings |
| Secrets, full history | gitleaks 8.30, trufflehog 3.100 (`--no-verification`) | none |
| Telemetry | grep | none |

## Fixes from the independent audit
- 001 `LICENSE` (MIT) now in repo, sdist, wheel and candidate. Owner confirms the licence before publication (reversible until then).
- 002 `AGENTS.md`, `CLAUDE_PROMPT.md`, `PROJECT_STATUS.md` (and `.serena`) are excluded from sdist and the public candidate (`scripts/public-excludes.txt`, hatch sdist excludes, `tests/test_packaging.py`).
- 003 `app.js` escapes every dynamic value in `innerHTML` templates (`esc`, `safeHref`); `/api/queue/enqueue` allowlists `job_type`. Verified with an injection fixture in the Orca browser (`docs/evidence/injection-fixture-*.png`) and `tests/test_security_hardening.py`.
- 004 SSRF: `netguard.py` blocks non-public targets (loopback, private, link-local/metadata, ULA, IPv4-mapped IPv6, localhost names), validates DNS results, re-validates every redirect hop (http/https only, max 3), caps response size at 5 MB. Applied to feed adapters, source validation and the HTTP browser adapter. Residual: DNS is checked before connect, not pinned to the connection (DNS-rebinding race).
- 005 `Host` allowlist (loopback; extend with `YASCAREER_ALLOWED_HOSTS`) and `Origin`/`Sec-Fetch-Site` checks on mutating requests (403).
- 006 CV upload/text capped at 10 MB, PDFs at 100 pages, restore body at 50 MB (413). Residual: chunked bodies without `Content-Length` are not capped for the restore endpoint.
- 007 `Cache-Control: no-store` on `/api/*`.
- 008 New DB directories 0700 and the SQLite file 0600 on POSIX. At rest the database is still plaintext (relies on disk encryption); backups/exports are plaintext too.
- 009 dev dependency bumped.
- 010 Publish only from the squashed public candidate; private history (which contains one local path in an old doc commit) is never published. Trademark search remains an owner item.

## Network inventory
Only Arbeitnow, Remotive and Greenhouse public JSON APIs (user-triggered sync), optional Ollama at `127.0.0.1:11434` (off by default), optional local Obscura binary. Server binds 127.0.0.1. Applications are never sent; the "CONFIRM SEND" gate only records status.
