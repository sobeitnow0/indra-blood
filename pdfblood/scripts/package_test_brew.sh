#!/usr/bin/env bash
# Installs the Homebrew formula of build/release in Homebrew's own container: style, install, test, uninstall. Needs Docker.
# The archives come from build/release through scripts/package_server.py; only their address in the formula is changed.
set -euo pipefail
cd "$(dirname "$0")/.."
image=homebrew/brew:latest
port=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
work=$(mktemp -d "${TMPDIR:-/tmp}/pdfblood-brew.XXXXXX")
python3 -I scripts/package_server.py build/release "$port" &
server=$!
trap 'kill $server; rm -rf "$work"' EXIT
cp build/release/homebrew/pdfblood.rb "$work/published.rb"
sed "s|https://github.com/ohernandezdev/pdfblood/releases|http://127.0.0.1:$port/releases|" "$work/published.rb" > "$work/pdfblood.rb"
cp tests/cases/A3-invoice.pdf "$work/"
chmod -R a+rX "$work"
docker run --rm --memory 3g --cpus 4 --network host -v "$work:/test:ro" "$image" bash -ec '
  export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ANALYTICS=1 HOMEBREW_NO_ENV_HINTS=1 HOMEBREW_NO_INSTALL_CLEANUP=1
  brew tap-new --no-git ohernandezdev/tap > /dev/null
  folder=$(brew --repository ohernandezdev/tap)/Formula
  cp /test/published.rb "$folder/pdfblood.rb"
  brew style ohernandezdev/tap/pdfblood
  cp /test/pdfblood.rb "$folder/pdfblood.rb"
  brew install ohernandezdev/tap/pdfblood
  pdfblood tables --csv /test/A3-invoice.pdf | head -3
  brew test ohernandezdev/tap/pdfblood
  brew uninstall pdfblood
  # the lock is Homebrew'"'"'s own, for any formula
  left=$(find "$(brew --prefix)" -name "*pdfblood*" -not -path "*/Homebrew/Library/Taps/*" -not -name "*.formula.lock")
  [ -z "$left" ] && echo "nothing is left" || { echo "left: $left"; exit 1; }
'
