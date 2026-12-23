#!/usr/bin/env bash
# Builds the release assets (wheel, sdist, SHA256SUMS) from the current commit. Does NOT tag or publish.
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/build.sh >/dev/null
version="$(python3 -c 'import tomllib;print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')"
cp dist/SHA256SUMS.txt dist/SHA256SUMS
echo "Assets in dist/: $(ls dist | tr '\n' ' ')"
echo "To publish (manual, owner only):"
echo "  git tag -s v${version} && git push origin v${version}"
echo "  gh release create v${version} dist/*.whl dist/*.tar.gz dist/SHA256SUMS --notes-file docs/RELEASE_NOTES_DRAFT.md"
