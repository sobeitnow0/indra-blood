#!/usr/bin/env bash
# Publishes a finished release, made by scripts/package.sh: on GitHub, npm, PyPI and in the Homebrew tap, in this order.
#
#   scripts/publish.sh --dry-run [RELEASE]     checks everything, says what it would do, and changes nothing
#   scripts/publish.sh [RELEASE]               RELEASE is build/release when it is not given
#
# It asks for the version, once, before anything goes out. After that only npm (the second factor, in the browser or as a code) and
# twine (the PyPI token, which is typed at its prompt, is not shown, and goes into no file, argument or log) ask for something.
#
# When it stops halfway, run it again: it looks at what is out, compares that with the files of the release, and goes on from
# there. It never replaces anything: when something else is out under one of our names it stops. docs/releasing.md has the rest.
set -euo pipefail
cd "$(dirname "$0")/.."
dry=
[ "${1:-}" != --dry-run ] || { dry=1; shift; }
release=$(cd "${1:-build/release}" && pwd)
repository=ohernandezdev/pdfblood
twine=twine==7.0.0
stop() { printf '%s\n' "$@" >&2; exit 1; }
run() { if [ -n "$dry" ]; then echo "would run: $*"; else "$@"; fi; }
step() { printf '\n== %s\n' "$1"; }

# ---- What has to be true before anything goes out ----
step "Checks"
git fetch --quiet origin
version=$(python3 -I scripts/package_files.py check "$release")
commit=$(cat "$release/commit")
echo "the release in $release is version $version from $commit, and complete"
if [ -z "$(git branch --remotes --contains "$commit" --list origin/main)" ]; then
  [ -n "$dry" ] || stop "$commit is not on GitHub's main branch: push it first"
  echo "NOT YET: $commit is not on GitHub's main branch; push it first"
fi
# The commit in the tap is signed as the commits of this repository are, whatever git is set to on this computer
name_of_owner=$(git show -s --format=%an "$commit")
address=$(git show -s --format=%ae "$commit")
case $address in *@users.noreply.github.com) ;; *) stop "the author of $commit has no address of GitHub's (noreply): the tap would show a private one" ;; esac
# GitHub would take a tag that is there, whatever it stands for
tagged=$(git ls-remote --tags origin "v$version" "v$version^{}" | tail -n 1 | cut -f 1)
[ -z "$tagged" ] || [ "$tagged" = "$commit" ] || stop "the tag v$version is there already, on another commit: $tagged"
gh auth status > /dev/null 2>&1 || stop "log in first: gh auth login"
if ! npm whoami > /dev/null 2>&1; then
  [ -n "$dry" ] || stop "log in first: npm login"
  echo "NOT YET: npm is not logged in; run npm login first"
fi

# npm: what is out of a version, as a checksum. Nothing when it is not there; any other trouble stops here.
on_npm() { # NAME
  local answer
  if answer=$(npm view "$1@$version" dist.integrity --prefer-online --loglevel error 2>&1); then echo "$answer"; return; fi
  case $answer in *E404*) ;; *) stop "cannot ask npm about $1:" "$answer" ;; esac
}
sum_of() { echo "sha512-$(openssl dgst -sha512 -binary "$1" | openssl base64 -A)"; }
names=(pdfblood-linux-x64 pdfblood-linux-arm64 pdfblood-darwin-arm64 @ohernandezdev/pdfblood-win32-x64 pdfblood)
# the file that npm pack makes of a package
file_of() { local name=${1#@}; echo "$release/npm/${name//\//-}-$version.tgz"; }
missing=()
for name in "${names[@]}"; do
  out=$(on_npm "$name")
  if [ -z "$out" ]; then missing+=("$name"); elif [ "$out" != "$(sum_of "$(file_of "$name")")" ]; then
    stop "npm has another $name $version than this release: do not go on"
  fi
done
echo "npm: ${#missing[@]} of ${#names[@]} packages are to go out"
# PyPI: prints the files that are not out; stops when one is another
to_pypi() { python3 -I scripts/package_files.py pypi "$release"; }
wheels=$(to_pypi)
echo "PyPI: $(grep -c . <<< "$wheels" || true) of $(find "$release/pypi" -type f | wc -l) files are to go out"

if [ -z "$dry" ]; then
  printf '\nThis publishes version %s on GitHub, npm, PyPI and in the Homebrew tap. A version cannot be taken back.\nType the version to go on: ' "$version"
  read -r answer
  [ "$answer" = "$version" ] || stop "nothing was published"
fi

# ---- GitHub first: the installers, Homebrew, Scoop and winget take their archives from there ----
# As a draft, which nobody else sees, until all files are there
step "GitHub"
state=$(gh release view "v$version" --repo $repository --json isDraft --jq .isDraft 2> /dev/null || true)
if [ -z "$state" ]; then
  run gh release create "v$version" --repo $repository --draft --target "$commit" --title "$version" --generate-notes
  state=true
fi
if [ "$state" = true ]; then
  # what a run before this one left half there is sent again
  run gh release upload "v$version" --repo $repository --clobber "$release"/github/*
fi
if [ -z "$dry" ]; then
  gh release view "v$version" --repo $repository --json assets --jq '.assets[] | "\(.digest | ltrimstr("sha256:"))  \(.name)"' | sort > "${TMPDIR:-/tmp}/pdfblood-assets.$$"
  (cd "$release/github" && sha256sum -- *) | sort | cmp - "${TMPDIR:-/tmp}/pdfblood-assets.$$" || { rm -f "${TMPDIR:-/tmp}/pdfblood-assets.$$"; stop "the files on GitHub are not those of this release"; }
  rm -f "${TMPDIR:-/tmp}/pdfblood-assets.$$"
fi
if [ "$state" = true ]; then run gh release edit "v$version" --repo $repository --draft=false --latest; else echo "the release v$version is out already, with these files"; fi

# ---- npm: the packages with the programs before the one that asks for them ----
step "npm"
[ ${#missing[@]} -gt 0 ] || echo "all packages are out already"
for name in ${missing[@]+"${missing[@]}"}; do
  run npm publish "$(file_of "$name")" --access public || stop "npm did not take $name. Run this again to go on from here"
done

# ---- PyPI ----
step "PyPI"
if [ -z "$wheels" ]; then echo "all files are out already"; else
  echo "twine asks for a password or an API token now: paste the token of PyPI. It is not shown, and is not kept"
  mapfile -t files <<< "$wheels"
  # no settings from files, the keyring or the environment: the token comes from the prompt and from nowhere else
  run env -u TWINE_PASSWORD -u TWINE_USERNAME -u TWINE_REPOSITORY -u TWINE_REPOSITORY_URL PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring \
    uvx --quiet "$twine" upload --config-file /dev/null --username __token__ "${files[@]}" || stop "PyPI did not take all files. Run this again to go on from here"
fi

# ---- The Homebrew tap ----
step "Homebrew"
if [ -n "$dry" ]; then
  echo "would put $release/homebrew/pdfblood.rb in Formula/ of ohernandezdev/homebrew-tap and push it"
else
  tap=$(mktemp -d)
  trap 'rm -rf "$tap"' EXIT
  gh repo clone ohernandezdev/homebrew-tap "$tap" -- --quiet --depth 1
  cp "$release/homebrew/pdfblood.rb" "$tap/Formula/"
  git -C "$tap" add Formula/pdfblood.rb
  if git -C "$tap" diff --cached --quiet; then echo "the tap has this formula already"; else
    GIT_AUTHOR_NAME=$name_of_owner GIT_AUTHOR_EMAIL=$address GIT_COMMITTER_NAME=$name_of_owner GIT_COMMITTER_EMAIL=$address \
      git -C "$tap" commit --quiet -m "pdfblood $version"
    git -C "$tap" push --quiet
    echo "the tap has the formula of $version"
  fi
fi

step "By hand, when you like"
echo "Scoop: put $release/scoop/pdfblood.json in bucket/ of ohernandezdev/scoop-bucket"
echo "winget: a pull request to microsoft/winget-pkgs with the files of $release/winget"
