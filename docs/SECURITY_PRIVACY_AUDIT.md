# Security and privacy audit (internal, pre-independent-review)

| Check | Tool | Result |
|---|---|---|
| Dependency CVEs | pip-audit on `uv export` lock | No known vulnerabilities (`docs/audit/pip-audit.txt`) |
| SAST | bandit 1.9.4 | 0 high; 8 medium B608 (f-string SQL). Triaged false positives: interpolated column names come from server-side literal keys (`app.py`, `applications.py`, `repository.py`), values are bound parameters. `docs/audit/bandit.txt` |
| SAST | semgrep | Not run: `--config auto` needs registry/metrics; offline. NOT DONE |
| Secrets | gitleaks (history) | none |
| Telemetry | grep | none |

## Network inventory
Only: Arbeitnow, Remotive and Greenhouse public JSON APIs (user-triggered sync; blocked-domain list rejects others, tested), optional Ollama at `127.0.0.1:11434` (off unless `YASCAREER_OLLAMA_ENABLED=1`; data stays local), optional local Obscura binary. Server binds 127.0.0.1; CSP/security headers tested; API responses `no-store`.

## Data at rest
SQLite file unencrypted (relies on OS account/disk encryption). Backups/exports are plaintext JSON/CSV/SQLite and contain the user's CV and applications: user must store them safely. Not yet addressed: optional DB encryption (future work).
Applications are never sent; "CONFIRM SEND" gate marks status only.
