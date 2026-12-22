# Proposed architecture

## Discovery and evaluation
First evaluate JobSync and ApplyPack in isolated test instances, then select one primary upstream. JobSync documents MIT licensing, local AI, scheduled Greenhouse/Lever/Ashby searches, resume analysis, application tracking and MCP. Do not treat a README as a benchmark. Audit current code, licenses, tests, security and maintenance.

## Component boundaries

1. **Shared responsive frontend:** dashboard, discovery, watchlist, CV, applications, interviews, background tasks, settings. Reuse authorized Yasora design tokens and jasmine logo assets; no coupling to YasNava proprietary backend.
2. **Core application service:** job identity, provenance, match explanations, drafts, applications, auth, per-user permissions.
3. **Discovery adapters:** authorized ATS APIs first (Greenhouse, Lever, Ashby), then permitted corporate career pages. Explicit per-source policies and rate limits. Record canonical URL, source, check time, posting status and confidence.
4. **Browser service:** Obscura stable version via CDP with standard browser fallback for compatibility; isolated user contexts and task queue. No anti-bot bypass. User login only where permitted. Benchmark against existing known Obscura v0.2.8 behavior using authorized fixtures, not production personal accounts.
5. **Matching:** deterministic hard filters and evidence-backed scoring; invoke local Ollama where needed. No invented resume content; unknown values remain unknown.
6. **Persistence:** reuse selected upstream database initially, encrypted credentials, per-user isolation, backup/restore. Do not expose private data to Git.
7. **Platform delivery:** web/PWA first; desktop and Android wrapper/installer after validating the service. iOS PWA connects to a companion service; mobile OS suspension means continuous browser tasks cannot be guaranteed in PWA itself.

## Candidate differentiators
- Faster incremental job discovery with deduplication, canonical URL and stale-listing checks.
- Clear remote/hybrid/on-site, travel, salary and language filters with source evidence.
- Background workers with cancel/resume, retries, bounded concurrency and quotas.
- Email classification and application state reconciliation with consent and minimum read access.
- Form drafting and user-approved submission; audit receipts.
- Local-first AI, demo fixtures, installable clients, accessible Glass UI.
