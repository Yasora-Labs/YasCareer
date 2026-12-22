#!/usr/bin/env bash
# Deterministic build: timestamps pinned to the HEAD commit date; writes dist/ + SHA256SUMS.txt
set -euo pipefail
cd "$(dirname "$0")/.."
export SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)"
rm -rf dist; uv build >/dev/null
(cd dist && shasum -a 256 *.whl *.tar.gz | tee SHA256SUMS.txt)
