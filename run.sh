#!/usr/bin/env bash
set -euo pipefail

# One-command local launcher for YasCareer (binds to 127.0.0.1:8780)
exec uv run yascareer "$@"
