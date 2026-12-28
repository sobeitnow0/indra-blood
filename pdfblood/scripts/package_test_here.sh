#!/usr/bin/env bash
# Installs what is in build/release on this computer, reads a PDF and uninstalls: install.sh, pip, uv and npm, all in a
# temporary home, so that nothing of yours is touched. For systems without containers, such as macOS.
#
#   scripts/package_test_here.sh [--brew] [RELEASE]
#
# --brew tests the formula too, in your Homebrew: from a tap of its own, `pdfblood/test`, which goes away again with pdfblood.
# Your taps are not touched, and nothing is done when you have a pdfblood from Homebrew already.
set -euo pipefail
cd "$(dirname "$0")/.."
brew=
[ "${1:-}" != --brew ] || { brew=1; shift; }
release=$(cd "${1:-build/release}" && pwd)
version=$(python3 -I scripts/package_files.py versions)
pdf=$PWD/tests/cases/A3-invoice.pdf
# the temporary folder of macOS is a link, and npm writes the real name
work=$(cd "$(mktemp -d "${TMPDIR:-/tmp}/pdfblood-here.XXXXXX")" && pwd -P)
port=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
python3 -I scripts/package_server.py "$release" "$port" &
server=$!
tapped=
cleanup() {
  kill "$server" 2>/dev/null || true
  if [ -n "$tapped" ]; then
    brew uninstall --formula pdfblood/test/pdfblood > /dev/null 2>&1 || true
    brew untap pdfblood/test > /dev/null 2>&1 || true
    rm -f "$(brew --prefix)/var/homebrew/locks/pdfblood.formula.lock"
    # commands for authors of formulae turn on a mode of Homebrew that stays
    [ -n "$author" ] || git config --file "$settings" --unset-all homebrew.devcmdrun || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT
sleep 1
at=http://127.0.0.1:$port
failed=0

check() { # WHAT COMMAND...
  local what=$1
  shift
  if "$@" > "$work/out" 2>&1; then echo "ok    $what"; else
    echo "FAIL  $what"
    sed 's/^/      /' "$work/out"
    failed=1
  fi
}
reads() { # COMMAND
  [ "$("$1" --version)" = "pdfblood $version" ] && [ "$("$1" tables --csv "$pdf" | sed -n 3p)" = "Cable,10,1.50,15.00" ]
}
# macOS asks Gatekeeper about files with this mark, which browsers set, and it stops a program that is not notarized
unmarked() { # FOLDER
  [ "$(uname)" = Darwin ] || return 0
  local program marks=
  program=$(find -L "$1" -name pdfblood -type f -perm -u+x -size +1000k | head -n 1)
  [ -n "$program" ] || return 1
  marks=$(xattr "$program")
  echo "$program: ${marks:-no marks}"
  case $marks in *com.apple.quarantine*) return 1 ;; esac
}
empty() { [ ! -e "$1" ] || [ -z "$(find "$1" -type f)" ]; }
in_home() { env HOME="$work/home" XDG_CACHE_HOME="$work/cache" "$@"; }

mkdir "$work/home"
installer() { curl -fsSL "$at/releases/latest/download/install.sh" | in_home env PDFBLOOD_RELEASES="$1" sh; }
check "install.sh" installer "$at/releases"
check "install.sh: reads a table" reads "$work/home/.local/bin/pdfblood"
check "install.sh: Gatekeeper has nothing to ask" unmarked "$work/home/.local/bin"
if installer "$at/bad/releases" > "$work/refused" 2>&1; then echo "FAIL  install.sh takes a changed archive"; failed=1; fi
check "install.sh: refuses a changed archive" grep -q "checksum of .* is wrong" "$work/refused"
check "install.sh: which leaves the old one" reads "$work/home/.local/bin/pdfblood"
rm "$work/home/.local/bin/pdfblood"
check "install.sh: nothing is left" empty "$work/home"

python3 -m venv "$work/venv"
check "pip" in_home "$work/venv/bin/python" -m pip install --quiet --disable-pip-version-check --index-url "$at/simple/" pdfblood
check "pip: reads a table" reads "$work/venv/bin/pdfblood"
package_tests() { (cd python/tests && env -u PYTHONPATH -u PDFBLOOD_BINARY PDFBLOOD_CASES="$cases" "$work/venv/bin/python" -m unittest -q test_pdfblood test_edit); }
cases=$PWD/tests/cases
check "pip: Gatekeeper has nothing to ask" unmarked "$work/venv/bin"
check "pip: the tests of the package" package_tests
check "pip: uninstalls" "$work/venv/bin/python" -m pip uninstall --quiet --yes pdfblood
check "pip: nothing is left" test -z "$(find "$work/venv" -name '*pdfblood*')"

if command -v uvx > /dev/null; then
  uvx_reads() { [ "$(in_home env UV_CACHE_DIR="$work/uv" uvx --default-index "$at/simple/" pdfblood --version)" = "pdfblood $version" ]; }
  check "uvx" uvx_reads
else echo "--    uvx is not here"; fi

if command -v npm > /dev/null; then
  in_npm() { in_home env npm_config_registry="$at/npm/" npm_config_prefix="$work/npm" npm_config_cache="$work/npm-cache" npm_config_update_notifier=false npm "$@"; }
  mkdir -p "$work/npm/lib"
  check "npm" in_npm install --global --silent pdfblood
  check "npm: reads a table" reads "$work/npm/bin/pdfblood"
  check "npm: Gatekeeper has nothing to ask" unmarked "$work/npm/lib"
  check "npm: uninstalls" in_npm uninstall --global --silent pdfblood
  check "npm: nothing is left" empty "$work/npm"
else echo "--    npm is not here"; fi

if [ -n "$brew" ]; then
  export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ENV_HINTS=1 HOMEBREW_NO_INSTALL_CLEANUP=1 HOMEBREW_NO_ANALYTICS=1
  export HOMEBREW_CACHE=$work/brew-cache HOMEBREW_LOGS=$work/brew-logs
  if [ -e "$(brew --prefix)/Cellar/pdfblood" ] || [ -e "$(brew --prefix)/bin/pdfblood" ]; then
    echo "--    brew: there is a pdfblood in $(brew --prefix) already; not tested"
  else
    settings=$(brew --repository)/.git/config
    author=$(git config --file "$settings" --get homebrew.devcmdrun || true)
    tapped=1
    brew tap-new --no-git pdfblood/test > /dev/null 2>&1
    sed "s|https://github.com/ohernandezdev/pdfblood/releases|$at/releases|" "$release/homebrew/pdfblood.rb" > "$(brew --repository pdfblood/test)/Formula/pdfblood.rb"
    check "brew" brew install pdfblood/test/pdfblood
    check "brew: reads a table" reads "$(brew --prefix)/bin/pdfblood"
    check "brew: Gatekeeper has nothing to ask" unmarked "$(brew --prefix)/opt/pdfblood/bin"
    check "brew: its test" brew test pdfblood/test/pdfblood
    check "brew: uninstalls" brew uninstall pdfblood/test/pdfblood
    left=$(find "$(brew --prefix)/Cellar" "$(brew --prefix)/bin" "$(brew --prefix)/opt" -maxdepth 1 -name "*pdfblood*" 2>/dev/null || true)
    check "brew: nothing is left" test -z "$left"
  fi
fi
exit $failed
