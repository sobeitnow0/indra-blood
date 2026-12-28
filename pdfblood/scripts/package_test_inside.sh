#!/bin/sh
# The part of scripts/package_test.sh that runs in a clean container: installs what build/release holds in every way that
# this system offers, reads a PDF, uninstalls, and looks at what is left.
#
#   package_test_inside.sh PORT VERSION [sh|pip|uv|npm]...
set -eu
port=$1
version=$2
shift 2
at=http://127.0.0.1:$port
pdf=/test/A3-invoice.pdf
home=$HOME
failures=0

check() { # WHAT COMMAND...
  what=$1
  shift
  if "$@" > /tmp/out 2>&1; then
    echo "ok    $what"
    cp /tmp/out /tmp/last
  else
    echo "FAIL  $what"
    sed 's/^/      /' /tmp/out
    failures=$((failures + 1))
  fi
}

refuses() { # WORDS COMMAND...: it has to fail and to say so
  words=$1
  shift
  if "$@" > /tmp/refused 2>&1; then cat /tmp/refused; echo "(it did not fail)"; return 1; fi
  grep -q -- "$words" /tmp/refused || { cat /tmp/refused; echo "(it does not say '$words')"; return 1; }
}

# every file of the system but what the installers keep to download less the next time
files() {
  find / -xdev \( -path /proc -o -path /sys -o -path /dev -o -path /tmp -o -path /test -o -path "$home/.npm" -o -path "$home/.cache" \
    -o -path /run -o -name __pycache__ \) -prune -o -print | sort
}

same_files() {
  files > /tmp/after
  diff /tmp/before /tmp/after
}

reads() { # COMMAND: gives the table of the test file
  [ "$("$1" --version)" = "pdfblood $version" ]
  "$1" tables --csv "$pdf" > /tmp/table.csv
  cmp /tmp/table.csv /test/expected.csv
}

get() { if command -v curl > /dev/null; then curl -fsSL "$1"; else wget -q -O - "$1"; fi; }
installer() { get "$at/releases/latest/download/install.sh" | PDFBLOOD_RELEASES=$1 sh -s -- ${2:-}; }
gone() { ! command -v pdfblood > /dev/null; }

try_sh() {
  bin=$home/.local/bin/pdfblood
  check "install.sh: a changed archive is refused" refuses "checksum of .* is wrong" installer "$at/bad/releases"
  check "install.sh: an archive that breaks off is refused" refuses "checksum of .* is wrong" installer "$at/cut/releases"
  check "install.sh: a version that does not exist" refuses "cannot download" installer "$at/releases" 9.9.9
  check "install.sh: a server that does not answer" refuses "cannot download" installer http://127.0.0.1:1/releases
  check "install.sh: no version" refuses "not a version" installer "$at/releases" "1;2"
  check "install.sh: nothing is left of those" same_files
  check "install.sh: installs" installer "$at/releases"
  cp /tmp/last /tmp/said
  check "install.sh: says that the folder is not in PATH" grep -q "is not in your PATH" /tmp/said
  check "install.sh: reads a table" reads "$bin"
  check "install.sh: a version by its number, over the first" installer "$at/releases" "v$version"
  cp /tmp/last /tmp/said
  check "install.sh: says so" grep -q "was installed already" /tmp/said
  check "install.sh: a failure leaves the old one" refuses "checksum of .* is wrong" installer "$at/bad/releases"
  check "install.sh: which still reads" reads "$bin"
  rm "$bin"
  ln -s /nowhere "$bin"
  check "install.sh: does not take the link of another installer" refuses "is a link" installer "$at/releases"
  rm "$bin"
  rmdir "$home/.local/bin" "$home/.local"
  check "install.sh: nothing is left" same_files
}

python_reads() { # PYTHON
  "$1" - "$pdf" "$version" << 'PY'
import csv, io, sys
import pdfblood
with pdfblood.open(sys.argv[1]) as pdf:
    out = io.StringIO()
    for table in pdf.pages[0].extract_tables():
        csv.writer(out, lineterminator="\n").writerows([(c or "").replace("\n", " ") for c in row] for row in table)
assert pdfblood.__version__ == sys.argv[2]
assert out.getvalue() == open("/test/expected.csv").read(), out.getvalue()
PY
}

try_pip() {
  index="--index-url $at/simple/ --disable-pip-version-check --root-user-action=ignore --quiet"
  python3 -m venv /opt/v
  files > /tmp/before
  check "pip: installs" /opt/v/bin/pip install $index pdfblood
  check "pip: the command reads a table" reads /opt/v/bin/pdfblood
  check "pip: import reads a table" python_reads /opt/v/bin/python
  check "pip: python -m pdfblood" /opt/v/bin/python -m pdfblood --version
  check "pip: uninstalls" /opt/v/bin/pip uninstall --quiet --yes pdfblood
  check "pip: nothing is left" same_files
  check "pip --target: installs" /opt/v/bin/pip install $index --target /opt/target pdfblood
  check "pip --target: import reads a table" env PYTHONPATH=/opt/target sh -c "$(command -v python3) -c 'import pdfblood; print(pdfblood.open(\"$pdf\").pages[0].extract_table()[0])'"
  rm -r /opt/target
  check "pip --user: installs" python3 -m pip install $index --user --break-system-packages pdfblood
  check "pip --user: import reads a table" python_reads python3
  check "pip --user: uninstalls" python3 -m pip uninstall --quiet --yes --break-system-packages --root-user-action=ignore pdfblood
  rm -rf /opt/v "$home/.local"
}

try_uv() {
  files > /tmp/before
  export UV_CACHE_DIR=/tmp/uv UV_PYTHON_DOWNLOADS=never UV_DEFAULT_INDEX=$at/simple/
  check "uvx: reads a table" sh -c "/opt/uv/bin/uvx pdfblood tables --csv $pdf | cmp - /test/expected.csv"
  check "uv tool: installs" /opt/uv/bin/uv tool install --quiet pdfblood
  check "uv tool: the command reads a table" reads "$home/.local/bin/pdfblood"
  check "uv tool: uninstalls" /opt/uv/bin/uv tool uninstall --quiet pdfblood
  rm -rf "$home/.local"
  check "uv: nothing is left" same_files
}

try_npm() {
  export npm_config_registry=$at/npm/ npm_config_update_notifier=false npm_config_fund=false npm_config_audit=false
  mkdir -p "$(npm root --global)"
  files > /tmp/before
  check "npm: installs" npm install --global --silent pdfblood
  hash -r
  check "npm: the command reads a table" reads pdfblood
  check "npm: only the program of this computer" test "$(find "$(npm root --global)" -type f -name pdfblood | wc -l)" = 1
  check "npm: uninstalls" npm uninstall --global --silent pdfblood
  hash -r
  check "npm: the command is gone" gone
  check "npm: nothing is left" same_files
  check "npx: reads a table" sh -c "cd /tmp && npx -y pdfblood tables --csv $pdf | cmp - /test/expected.csv"
  # in a project; npm does not look at --omit for global packages
  mkdir /tmp/project && cd /tmp/project && echo '{"name":"project","private":true}' > package.json
  check "npm --omit=optional: installs" npm install --silent --omit=optional pdfblood
  check "npm --omit=optional: the message" refuses "is not installed" node_modules/.bin/pdfblood --version
  check "npm --omit=optional: what it says to do" sh -c "$(node_modules/.bin/pdfblood 2>&1 | sed -n 's/^next: //p')"
  check "npm --omit=optional: then reads a table" reads node_modules/.bin/pdfblood
  cd /
}

for way in "$@"; do
  files > /tmp/before
  "try_$way"
done
[ "$failures" = 0 ] || { echo "$failures checks failed"; exit 1; }
echo "all is well"
