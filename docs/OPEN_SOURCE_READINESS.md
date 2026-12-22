# Open-source readiness

## Licence proposal
Chosen: **MIT** (`LICENSE`, owner confirms before publication; reversible until then). Reasons: `pyproject.toml` and `THIRD_PARTY_NOTICES.md` already declare MIT; other Yasora Labs tools (YasGuard) are MIT; every runtime dependency is permissive (MIT/BSD/Apache-2.0/PSF) except `certifi` (MPL-2.0, file-level copyleft, unmodified, compatible); no upstream code was copied (jobsync, applypack: MIT, obscura: Apache-2.0 were architecture references only; Obscura is an optional external binary, not bundled). Alternative if the owner wants copyleft: AGPL-3.0 (stops closed SaaS forks). **Owner decides**; no LICENSE has been activated.

## Dependency licences / SBOM
`docs/audit/licenses.md` (pip-licenses) and `docs/audit/sbom.cdx.json` (CycloneDX). No GPL/AGPL dependencies found.

## Name / mark
"YasCareer" and the 5-petal jasmine mark are Yasora Labs originals. No trademark search was possible offline: **owner must run a trademark/name search (EUIPO/USPTO/GitHub) before publishing.** Unslop methodology is CC-BY-4.0 (credited in THIRD_PARTY_NOTICES).

## Hygiene scan (tree + all 13 commits)
- gitleaks full history: no leaks (`docs/audit/gitleaks.json`).
- Regex scan of history: one local path (`/Users/<user>/.local/bin/obscura`) in `docs/BROWSER_BENCHMARK.md`; fixed in the tree. It remains in history (a path only, no secret). No emails, keys, CVs or real documents found. Fixtures are synthetic ("Alex Demo").
- Because history is not rewritten, `scripts/make_public_candidate.sh` builds a clean single-commit candidate from the audited tree.
- Private-repo references: adapter User-Agent and docs mention `github.com/Yasora-Labs/YasCareer` (the intended public URL); no internal URLs.
