#!/bin/sh
# Installs pdfblood on Linux (x86-64, arm64) or macOS 15 or later (Apple silicon), without administrator rights.
#
#   curl -fsSL https://github.com/ohernandezdev/pdfblood/releases/latest/download/install.sh | sh
#   curl -fsSL https://github.com/ohernandezdev/pdfblood/releases/latest/download/install.sh | sh -s -- 0.2.0
#
# It downloads the archive for this computer from the project's releases on GitHub, checks it against the release's list of
# checksums, and puts one file in ~/.local/bin, or in the folder that PDFBLOOD_INSTALL_DIR names. Run it again to update. When
# anything goes wrong, all is as before.
#
# PDFBLOOD_RELEASES names another place with the same files, for a mirror or a test.
set -eu

releases=${PDFBLOOD_RELEASES:-https://github.com/ohernandezdev/pdfblood/releases}
work=
new=
made=

say() { printf '%s\n' "$*"; }

fail() {
  printf 'pdfblood was not installed: %s\n' "$1" >&2
  shift
  for line in "$@"; do printf '%s\n' "$line" >&2; done
  exit 1
}

clean() {
  status=$?
  trap - EXIT
  [ -z "$new" ] || rm -f "$new"
  [ -z "$work" ] || rm -rf "$work"
  # folders that were made for it and hold nothing
  if [ "$status" -ne 0 ] && [ -n "$made" ]; then
    printf '%s' "$made" | while IFS= read -r folder; do rmdir "$folder" 2>/dev/null || break; done
  fi
  exit "$status"
}

make_folder() {
  [ ! -d "$1" ] || return 0
  make_folder "$(dirname "$1")"
  mkdir "$1" 2>/dev/null || fail "cannot make the folder $1"
  made="$1
$made"
}

# fetch URL FILE
fetch() {
  if command -v curl >/dev/null 2>&1; then
    case $1 in
      https:*) curl -fsSL --proto '=https' --retry 3 -o "$2" "$1" ;;
      *) curl -fsSL --retry 3 -o "$2" "$1" ;;
    esac
  elif command -v wget >/dev/null 2>&1; then
    wget -q -O "$2" "$1"
  else
    fail "curl or wget is needed"
  fi
}

checksum() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1"
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1"
  else
    openssl dgst -sha256 -r "$1"
  fi | cut -d ' ' -f 1
}

kind_of_computer() {
  machine=$(uname -m)
  case $(uname -s) in
    Linux) system=linux ;;
    Darwin)
      system=macos
      # a shell that runs translated says x86_64 on Apple silicon too
      [ "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" != 1 ] || machine=arm64
      ;;
    *) fail "there is no pdfblood for $(uname -s)" "On Windows, see https://github.com/ohernandezdev/pdfblood#install" ;;
  esac
  case $machine in
    x86_64 | amd64) machine=x64 ;;
    aarch64 | arm64) machine=arm64 ;;
    *) fail "there is no pdfblood for $system on $machine" ;;
  esac
  if [ $system = macos ]; then
    [ $machine = arm64 ] || fail "on macOS, pdfblood needs Apple silicon"
    release=$(sw_vers -productVersion)
    [ "${release%%.*}" -ge 15 ] || fail "pdfblood needs macOS 15 or later; this is $release"
  fi
  kind=$system-$machine
}

main() {
  version=${1:-latest}
  version=${version#v}
  case $version in
    latest) from=$releases/latest/download ;;
    *[!0-9.]* | .* | *.) fail "'$1' is not a version; give one such as 0.2.0, or nothing for the latest" ;;
    *) from=$releases/download/v$version ;;
  esac
  kind_of_computer
  command -v sha256sum >/dev/null 2>&1 || command -v shasum >/dev/null 2>&1 || command -v openssl >/dev/null 2>&1 ||
    fail "sha256sum, shasum or openssl is needed to check the download"
  folder=${PDFBLOOD_INSTALL_DIR:-${HOME:?is not set}/.local/bin}
  case $folder in /*) ;; *) folder=$(pwd)/$folder ;; esac
  target=$folder/pdfblood
  if [ -L "$target" ]; then
    fail "$target is a link that another installer made" "It leads to $(readlink "$target")" "Remove that one the way it was installed (npm, uv or pipx uninstall), or choose another folder with PDFBLOOD_INSTALL_DIR"
  fi
  [ ! -d "$target" ] || fail "$target is a folder"

  trap clean EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
  work=$(mktemp -d) || fail "cannot make a temporary folder"
  archive=pdfblood-$kind.tar.gz
  fetch "$from/SHA256SUMS" "$work/SHA256SUMS" || fail "cannot download $from/SHA256SUMS" "Is there a version $version? See $releases"
  want=$(sed -n "s/^\([0-9a-f]\{64\}\)  $archive\$/\1/p" "$work/SHA256SUMS")
  [ -n "$want" ] || fail "this release has no $archive"
  fetch "$from/$archive" "$work/$archive" || fail "cannot download $from/$archive"
  have=$(checksum "$work/$archive")
  [ "$want" = "$have" ] || fail "the checksum of $archive is wrong" "It should be $want" "and is       $have" "The download broke off, or the file is not the one that was published. Try again"
  tar -xzf "$work/$archive" -C "$work" "pdfblood-$kind/pdfblood" || fail "cannot unpack $archive"

  old=
  [ ! -x "$target" ] || old=$("$target" --version 2>/dev/null) || old=
  make_folder "$folder"
  # beside the old one, so that putting it in its place is one step: a pdfblood that is running goes on
  new=$folder/.pdfblood-new-$$
  cp "$work/pdfblood-$kind/pdfblood" "$new" 2>/dev/null || fail "cannot write in $folder"
  chmod 755 "$new"
  now=$("$new" --version) || fail "the program does not run on this computer"
  [ "$version" = latest ] || [ "$now" = "pdfblood $version" ] || fail "the archive of version $version holds $now"
  mv -f "$new" "$target" || fail "cannot write $target"
  new=

  if [ -z "$old" ]; then
    say "$now is installed: $target"
  elif [ "$old" = "$now" ]; then
    say "$now was installed already, and is again: $target"
  else
    say "$now is installed in place of ${old#pdfblood }: $target"
  fi
  case ":$PATH:" in
    *":$folder:"*)
      first=$(command -v pdfblood || true)
      [ -z "$first" ] || [ "$first" = "$target" ] || say "But \`pdfblood\` still runs $first, which comes first in your PATH"
      ;;
    *)
      say "$folder is not in your PATH. Add this line to the profile of your shell (~/.profile, ~/.bashrc or ~/.zshrc):"
      say "  export PATH=\"$folder:\$PATH\""
      ;;
  esac
  say "To remove it: rm '$target'"
}

# in one piece at the end, so that a download that breaks off runs nothing
main "$@"
