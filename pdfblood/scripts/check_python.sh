#!/usr/bin/env bash
# Checks the Python package with ./pdfblood: its types, its tests, the examples of docs/python.md, and that it gives what the
# command gives on every file of corpus/ and tests/cases. Run scripts/setup.sh once first.
#
#   scripts/check_python.sh              with the Python of .venv
#   scripts/check_python.sh 3.9 3.14     runs the tests with the built wheel in these versions too; needs uv, and
#                                        scripts/package.sh first
set -euo pipefail
cd "$(dirname "$0")/.."
CAP=${PDFBLOOD_RUN_PREFIX:-}
export PDFBLOOD_BINARY=${PDFBLOOD_BINARY:-$PWD/pdfblood} PYTHONPATH=$PWD/python
python=$PWD/.venv/bin/python
$python -c 'import mypy, pyright' 2>/dev/null || $python -m pip install --quiet --disable-pip-version-check mypy==2.5.0 pyright==1.1.414
work=$(mktemp -d "${TMPDIR:-/tmp}/pdfblood-python.XXXXXX")
trap 'rm -rf "$work"' EXIT

running=()
start() { # NAME COMMAND...
  local name=$1
  shift
  "$@" > "$work/$name.log" 2>&1 &
  running+=("$name:$!")
}
start mypy $python -m mypy --strict --cache-dir "$work/mypy" python/pdfblood
start pyright $python -m pyright --pythonpath $python python/pdfblood
start tests $CAP $python -X dev python/tests/test_pdfblood.py
start edit-tests $CAP $python -X dev python/tests/test_edit.py
start docs $CAP $python python/tests/test_docs.py
for part in 1 2; do start "compare$part" $CAP $python python/tests/compare.py --part $part/2 corpus tests/cases; done

wheel_tests() {
  local version=$1 home=$work/$1
  uv venv --quiet --python "$version" "$home"
  uv pip install --quiet --python "$home/bin/python" --no-index --find-links build/release/pypi pdfblood
  cp python/tests/test_pdfblood.py python/tests/test_edit.py "$home/"
  # what is installed, not what is here
  local cases=$PWD/tests/cases
  (cd "$home" && env -u PDFBLOOD_BINARY -u PYTHONPATH PDFBLOOD_CASES="$cases" bin/python -m unittest -q test_pdfblood test_edit)
}
for version in "$@"; do start "wheel-$version" wheel_tests "$version"; done

failed=0
for one in "${running[@]}"; do
  if wait "${one##*:}"; then echo "ok    ${one%%:*}: $(tail -n 1 "$work/${one%%:*}.log")"; else
    failed=1
    echo "FAIL  ${one%%:*}"
    cat "$work/${one%%:*}.log"
  fi
done
exit $failed
