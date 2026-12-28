#!/usr/bin/env bash
# Prepares a clone for scripts/check.sh: the Python packages the tests compare against, and the
# public test PDFs, each pinned by its digest. Nothing else of the project they come from is fetched.
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$root"

[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

# pdfplumber 0.11.11's test files
base=https://raw.githubusercontent.com/jsvine/pdfplumber/9478f2d99d63bf118ff953ee0691a105307e1db7/tests/pdfs
mkdir -p corpus
while read -r digest name; do
  name=${name#./}
  target=corpus/$name
  if [ -f "$target" ] && echo "$digest  $target" | sha256sum --check --status; then
    continue
  fi
  mkdir -p "$(dirname "$target")"
  curl --fail --silent --show-error --location --retry 8 --retry-all-errors --retry-delay 3 --output "$target" "$base/$name"
done < tools/corpus.sha256
(cd corpus && sha256sum --check --quiet ../tools/corpus.sha256)
python3 -I benchmark/files.py  # the public files of the README's examples and of the benchmark
echo "setup done: $(wc -l < tools/corpus.sha256) test files in corpus/"
