#!/usr/bin/env bash
# The steps of a release that need a Mac with Apple silicon.
#
#   scripts/package_mac.sh             builds build/pdfblood-darwin-arm64 from this commit, packs it as a release that holds
#                                      only that, and tries every way of installing it
#   scripts/package_mac.sh RELEASE     tries a finished release (build/release, made elsewhere), Homebrew too
#
# Then scripts/package.sh on Linux takes the program, with the file beside it that names the commit:
#   PDFBLOOD_DARWIN_ARM64=.../pdfblood-darwin-arm64 scripts/package.sh
#
# Needs the pinned Blood (PDFBLOOD_BLOOD_HOME names its folder) and the Xcode command line tools, which bring Python 3.9.
set -euo pipefail
[ "$(uname -sm)" = "Darwin arm64" ] || { echo "this is for a Mac with Apple silicon" >&2; exit 1; }
cd "$(dirname "$0")/.."
if [ $# -gt 0 ]; then exec scripts/package_test_here.sh --brew "$1"; fi

source scripts/env.sh
commit=$(git rev-parse HEAD)
[ -z "$(git status --porcelain)" ] || { echo "there are changes that are not in a commit" >&2; exit 1; }
version=$(python3 -I scripts/package_files.py versions)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p build "$work/native/darwin-arm64"
# for any Apple processor, and for macOS 15 on whatever macOS it is built
BLOOD_CPU=generic MACOSX_DEPLOYMENT_TARGET=15.0 blood build -o build/pdfblood-darwin-arm64
echo "$commit" > build/pdfblood-darwin-arm64.commit
[ "$(build/pdfblood-darwin-arm64 --version)" = "pdfblood $version" ]
codesign --verify build/pdfblood-darwin-arm64
echo "it uses:" && otool -L build/pdfblood-darwin-arm64 | tail -n +2
cp build/pdfblood-darwin-arm64 "$work/native/darwin-arm64/pdfblood"
python3 -I scripts/package_files.py make "$work/native" "$work/release" "$commit"
scripts/package_test_here.sh "$work/release"
echo "take build/pdfblood-darwin-arm64 and build/pdfblood-darwin-arm64.commit to where scripts/package.sh runs"
