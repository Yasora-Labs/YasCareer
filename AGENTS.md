# YasCareer development instructions

- Project owner: Yasora Labs. Maintain truthful contributions and upstream attribution.
- Implementation is authorized (owner order 2026-12-22). The repo stays private and nothing is published until the owner approves release.
- Use one selected upstream foundation; preserve upstream Git history and notices.
- Separate project workspace, credentials, data, worker processes and test fixtures from all other products.
- Use Paseo for cross-project coordination. Route dependencies and ambiguous decisions to Reza. Keep a dedicated worker and worktree for this project. Never activate unrelated worktrees or hijack user focus.
- Reuse the verified session ID for follow-ups. Queue messages to busy agents. After a disconnect, check task ownership and pending effects before any retry or handoff. Keep only one writer on this project. A provider switch must preserve the workspace, scope and evidence without transferring credentials.
- Use RTK and targeted context, Context7 for documentation, Unslop for UI review, and tools only when relevant.
- Never commit secrets, resumes, email, cookies, tokens, private job history or real personal data.
- Search only authorized sources; honor site restrictions, rate limits and access controls. No CAPTCHA evasion, bot-detection bypass or unattended mass applications.
- Ask user approval for actual application submission or recruiter contact. No invented CV claims.
- Verify evidence before claims; no fake tests, no force push, no destructive history changes. Commit small tested changes; report SHA, actual results and blockers.
- No paid APIs required; no changes to Mahdieh's projects or production systems.
