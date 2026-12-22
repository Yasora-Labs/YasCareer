# YasCareer Threat Model

## Assets
- Candidate profile, local CV text, and draft applications stored in local SQLite (`data/yascareer.db`).
- Authorized source configurations and local event logs.

## Trust Boundaries
1. **Localhost service (`127.0.0.1`):** Bound strictly to loopback by default; never exposed on `0.0.0.0` unless explicitly overridden by the operator.
2. **External job feeds (untrusted input):** HTML tags are stripped from job descriptions; UI renders untrusted job titles/companies via `textContent` (preventing DOM XSS).
3. **External application submission:** Enforced server-side hard gate (`POST /api/applications/{id}/submit`) requiring `confirmed_by_user=true` and `confirmation_phrase="CONFIRM SEND"`. Direct stage transitions to `confirmed_sent` via `PUT` are rejected with HTTP 403.
4. **Authorized sources only:** `BLOCKED_DOMAINS` (`linkedin.com`, `indeed.com`, `glassdoor.com`) are rejected with `BlockedSourceError`. Zero CAPTCHA evasion, anti-bot bypass, or stealth scraping.
5. **Sensitive data redaction:** `redact_sensitive()` scrubs email addresses, Bearer tokens, and key/secret/password assignments from event logs and error messages.
6. **Local AI (Ollama):** Disabled by default (`YASCAREER_OLLAMA_ENABLED=0`). When enabled, connects only to `127.0.0.1:11434` and is prompted to use only provided profile/job facts.
