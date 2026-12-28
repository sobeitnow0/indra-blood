#!/usr/bin/env bash
# Speed and peak memory against pdfplumber and pdftotext; writes reports/bench.md.
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$root"
"$root/scripts/build.sh"
$CAP .venv/bin/python -I tools/oracle.py | { grep -v ' ok$' || true; }
$CAP .venv/bin/python -I tools/bench.py "$@"
