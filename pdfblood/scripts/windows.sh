#!/usr/bin/env bash
# Builds pdfblood.exe for Windows 10 and later on x86-64, on Linux or macOS: scripts/windows.sh [OUTPUT]
# Beside it goes OUTPUT.commit with the commit it was built from, unless there are changes that are not in one.
#
# Needs, besides the pinned Blood: clang, lld-link and the import libraries of the Windows SDK and of the
# Visual C++ tools, as `xwin splat` (https://github.com/Jake-Shadle/xwin) lays them out. Their licence is
# Microsoft's, so nothing here downloads them. PDFBLOOD_WINDOWS_SDK names the directory with `crt` and `sdk`.
#
# The C library and the Visual C++ runtime are linked in: the program needs nothing installed.
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$root"

out=${1:-build/windows-x64/pdfblood.exe}
sdk=${PDFBLOOD_WINDOWS_SDK:-}
for place in "${XDG_CACHE_HOME:-$HOME/.cache}/pdfblood-build/xwin" "${XDG_CACHE_HOME:-$HOME/.cache}/cargo-xwin/xwin"; do
  [ -n "$sdk" ] || [ ! -d "$place/sdk" ] || sdk=$place
done
crt=$sdk/crt/lib/x86_64
[ -f "$crt/libcmt.lib" ] || { echo "no Windows libraries; set PDFBLOOD_WINDOWS_SDK (see $0)" >&2; exit 1; }

# Blood asks for the C library and the runtime as DLLs; under these names the linker finds the static ones
static=$(mktemp -d)
trap 'rm -rf "$static"' EXIT
cp "$crt/libcmt.lib" "$static/msvcrt.lib"
cp "$crt/libvcruntime.lib" "$static/vcruntime.lib"
cp "$sdk/sdk/lib/ucrt/x86_64/libucrt.lib" "$static/ucrt.lib"

mkdir -p "$(dirname "$out")"
LIB="$static;$crt;$sdk/sdk/lib/um/x86_64;$sdk/sdk/lib/ucrt/x86_64" BLOOD_CPU=x86-64 \
  $CAP blood build --target x86_64-pc-windows-msvc -o "$out"
rm -f "$out.commit"
[ -n "$(git status --porcelain)" ] || git rev-parse HEAD > "$out.commit"
