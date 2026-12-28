#!/usr/bin/env bash
# Makes everything that is published of one version, from one commit, in build/release: the files of the GitHub release with
# their checksums and installers, the npm packages, the Python wheels, and what Homebrew, Scoop and winget need. Publishes
# nothing; docs/releasing.md says what comes then.
#
# The Linux programs are built here. They are static (musl) and for any x86-64 or arm64 CPU, so they run on every
# distribution. Needs, besides the pinned Blood: clang, lld, llvm-ar, curl, npm, python3, and for arm64 the libgcc of
# gcc-aarch64-linux-gnu. The other two are built on their own systems and named here; without them the rest is made:
#
#   PDFBLOOD_DARWIN_ARM64   from scripts/package_mac.sh, on a Mac
#   PDFBLOOD_WINDOWS_X64    pdfblood.exe
#
# Beside each may stand FILE.commit with the commit it was built from, which must be this one.
# TARGETS="x64" leaves the Linux program for arm64 out. ALLOW_CHANGES=1 packs a tree with changes that are not committed.
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$root"

musl=musl-1.2.6
musl_sha256=d585fd3b613c66151fc3249e8ed44f77020cb5e6c1e635a616d3f9f82460512a
# a changed musl-cache.c gets a sysroot of its own
sysroot=$musl-$(sha256sum "$root/scripts/musl-cache.c" "$root/scripts/package.sh" | sha256sum | cut -c 1-12)
# outside the repository: the compiler refuses a package directory that holds links
cache=${PDFBLOOD_BUILD_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/pdfblood-build}
mkdir -p "$cache"
# many systems install it beside clang only
LLVM_AR=${LLVM_AR:-$(command -v llvm-ar || echo "$(dirname "$(readlink -f "$(command -v clang)")")/llvm-ar")}

version=$(python3 -I scripts/package_files.py versions)
commit=$(git rev-parse HEAD)
if [ -z "${ALLOW_CHANGES:-}" ] && [ -n "$(git status --porcelain)" ]; then
  echo "there are changes that are not in a commit (ALLOW_CHANGES=1 packs them for a test):" >&2
  git status --short >&2
  exit 1
fi

# sysroot MACHINE NODE_ARCH: a static musl for one machine, as Blood looks for it
sysroot() {
  local machine=$1 dir=$cache/$sysroot-$1
  local lib=$dir/usr/lib/$machine-linux-musl
  [ -f "$lib/complete" ] && return
  local tar=$cache/$musl.tar.gz
  echo "$musl_sha256  $tar" | sha256sum --check --quiet
  rm -rf "$dir" "$cache/build-$machine"
  mkdir -p "$cache/build-$machine" "$lib"
  tar -xzf "$tar" -C "$cache/build-$machine" --strip-components=1
  (
    cd "$cache/build-$machine"
    # each thread keeps the blocks that it frees; musl-cache.c says why. These are the four doors of the allocator
    cp "$root/scripts/musl-cache.c" src/malloc/cache.c
    sed -i 's/\t__libc_free(p);/\tvoid __cache_free(void *); __cache_free(p);/' src/malloc/free.c
    sed -i 's/\treturn __libc_realloc(p, n);/\tvoid *__cache_realloc(void *, size_t); return __cache_realloc(p, n);/' src/malloc/realloc.c
    sed -i 's/\tvoid \*p = malloc(n);/\tvoid *__cache_calloc(size_t); return __cache_calloc(n);\n&/' src/malloc/calloc.c
    sed -i '/^static void \*default_malloc/,/^}/s/\treturn __libc_malloc_impl(n);/\tvoid *__cache_malloc(size_t); return __cache_malloc(n);/' src/malloc/lite_malloc.c
    # and a thread that ends gives back what it kept
    sed -i 's/^\t__pthread_tsd_run_dtors();$/&\n\tvoid __cache_flush(void); __cache_flush();/' src/thread/pthread_create.c
    [ "$(cat src/malloc/{free,realloc,calloc,lite_malloc}.c src/thread/pthread_create.c | grep -c '; __cache_\|; return __cache_')" = 5 ] || { echo "musl is not the one that musl-cache.c was made for" >&2; exit 1; }
    CC="clang --target=$machine-linux-musl" AR=$LLVM_AR RANLIB=true CROSS_COMPILE= \
      ./configure --target="$machine-linux-musl" --disable-shared --prefix="$dir/usr" --libdir="$lib" > configure.log
    $CAP make -j4 install-libs install-headers > make.log
  )
  # the compiler's own start files and helpers
  local gcc
  if [ "$machine" = "$(uname -m)" ]; then gcc=gcc; else gcc=$machine-linux-gnu-gcc; fi
  for file in crtbeginT.o crtend.o libgcc.a libgcc_eh.a; do
    cp "$($gcc -print-file-name=$file)" "$lib/"
  done
  touch "$lib/complete"
}

build_target() {
  local target=$1 machine
  case $target in
    x64) machine=x86_64 ;;
    arm64) machine=aarch64 ;;
    *) echo "unknown target $target" >&2; return 1 ;;
  esac
  sysroot $machine
  mkdir -p "npm/native/linux-$target"
  BLOOD_CPU=generic BLOOD_MUSL_SYSROOT=$cache/$sysroot-$machine \
    $CAP blood build --target "$machine-unknown-linux-musl" -o "npm/native/linux-$target/pdfblood"
}

[ -f "$cache/$musl.tar.gz" ] || curl --fail --silent --show-error --output "$cache/$musl.tar.gz" "https://musl.libc.org/releases/$musl.tar.gz"
rm -rf npm/native
# side by side; a failure of any stops the script
running=()
for target in ${TARGETS:-x64 arm64}; do
  build_target "$target" &
  running+=($!)
done
for job in "${running[@]}"; do wait "$job"; done

# given KIND FILE NAME: a program that was built elsewhere
given() {
  [ -n "$2" ] || return 0
  if [ -f "$2.commit" ] && [ "$(cat "$2.commit")" != "$commit" ]; then
    echo "$2 was built from $(cat "$2.commit"), not from $commit" >&2
    exit 1
  fi
  [ -f "$2.commit" ] || echo "note: nothing says from which commit $2 was built"
  mkdir -p "npm/native/$1"
  install -m 755 "$2" "npm/native/$1/$3"
}
given darwin-arm64 "${PDFBLOOD_DARWIN_ARM64:-}" pdfblood
given win32-x64 "${PDFBLOOD_WINDOWS_X64:-}" pdfblood.exe

# the one for this computer says itself what it is
here=npm/native/linux-$(uname -m | sed 's/x86_64/x64/; s/aarch64/arm64/')/pdfblood
[ ! -x "$here" ] || [ "$("$here" --version)" = "pdfblood $version" ] || { echo "$here is not version $version" >&2; exit 1; }

python3 -I scripts/package_files.py make npm/native build/release "$commit"
python3 -I tools/addresses.py build/release/npm/* build/release/pypi/* build/release/github/pdfblood-*
echo "version $version from $commit is in build/release"
