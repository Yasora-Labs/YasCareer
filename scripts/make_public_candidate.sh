#!/usr/bin/env bash
# Build a clean single-commit public candidate from the committed tree (HEAD).
# The private history is never published: only this squashed export is pushed after owner approval.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="${1:-/tmp/yascareer-public-candidate}"
rm -rf "$OUT"; mkdir -p "$OUT"
git archive HEAD | tar -x -C "$OUT"
while IFS= read -r f; do [ -n "$f" ] && rm -rf "$OUT/$f"; done < scripts/public-excludes.txt
[ -f "$OUT/LICENSE" ] || { echo "ERROR: LICENSE missing"; exit 1; }
cd "$OUT" && git init -q -b main && git add -A \
  && git -c user.name="YasoraLabs" -c user.email="noreply@invalid" commit -qm "YasCareer release candidate"
echo "Candidate at $OUT"
gitleaks detect --source . --no-banner --redact >/dev/null 2>&1 && echo "gitleaks: clean" || echo "gitleaks: not clean or not installed"
