#!/usr/bin/env bash
# Build a clean single-commit public candidate from the current tree. Does not touch this repo's history.
set -euo pipefail
OUT="${1:-/tmp/yascareer-public-candidate}"
rm -rf "$OUT"; mkdir -p "$OUT"
git archive HEAD | tar -x -C "$OUT"
rm -f "$OUT/CLAUDE_PROMPT.md"
[ -f "$OUT/LICENSE.proposed" ] && echo "NOTE: LICENSE.proposed present; owner must rename to LICENSE"
cd "$OUT" && git init -q -b main && git add -A && git -c user.name="Yasora Labs" -c user.email="noreply@invalid" commit -qm "YasCareer release candidate"
echo "Candidate at $OUT"; gitleaks detect --source . --no-banner --redact >/dev/null 2>&1 && echo "gitleaks: clean" || echo "gitleaks: FINDINGS"
