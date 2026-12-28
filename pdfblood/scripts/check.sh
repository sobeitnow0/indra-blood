#!/usr/bin/env bash
# The whole check: repository addresses in the docs and the package, the README's numbers and examples,
# types, lints, unit tests, the build, the cases, the command line, damaged input and parity with pdfplumber. Run scripts/setup.sh once first.
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$root"
[ -x .venv/bin/python ] && [ -d corpus ] || { echo "run scripts/setup.sh first" >&2; exit 1; }

python3 -I tools/addresses.py
python3 -I benchmark/render.py --check
$CAP blood check
$CAP blood lint
$CAP blood test
$CAP blood build -o pdfblood
$CAP python3 -I tools/cases.py
$CAP python3 -I tools/cli_test.py
$CAP python3 -I tools/read_test.py
$CAP python3 -I tools/marks_test.py
$CAP python3 -I tools/edit_test.py
$CAP python3 -I tools/images_test.py
$CAP python3 -I tools/forms_test.py
$CAP python3 -I tools/readme_test.py
scripts/check_python.sh
$CAP python3 -I tools/hostile.py --mutants 2
$CAP python3 -I tools/fuzz.py --cases 8000
$CAP python3 -I tools/images_forms_fuzz.py --cases 2000
$CAP .venv/bin/python -I tools/oracle.py --jobs 4 | { grep -v ' ok$' || true; }
$CAP .venv/bin/python -I tools/parity.py --expect tools/expected.json > build/parity.log
sed -n '3,12p' build/parity.log
echo "all checks passed"
