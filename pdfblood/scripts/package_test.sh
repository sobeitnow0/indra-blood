#!/usr/bin/env bash
# Installs what scripts/package.sh made, in clean containers of four distributions, in every way: install.sh, pip, uv and npm;
# reads a PDF, uninstalls, and looks at what is left. Needs Docker, and for arm64 on x86-64 its emulation (qemu).
#
#   scripts/package_test.sh [ubuntu|debian|alpine|fedora]... [--arch amd64|arm64] [--keep]
#
# Everything is served from build/release on this computer (scripts/package_server.py). The images and containers it makes
# are removed, the images it downloads too, unless --keep leaves them for the next time.
set -euo pipefail
cd "$(dirname "$0")/.."

arch=$(uname -m | sed 's/x86_64/amd64/; s/aarch64/arm64/')
keep=
names=()
while [ $# -gt 0 ]; do
  case $1 in
    --arch) arch=$2; shift ;;
    --keep) keep=1 ;;
    *) names+=("$1") ;;
  esac
  shift
done
[ ${#names[@]} -gt 0 ] || names=(ubuntu debian alpine fedora)

version=$(python3 -I scripts/package_files.py versions)
work=$(mktemp -d "${TMPDIR:-/tmp}/pdfblood-test.XXXXXX")
port=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
python3 -I scripts/package_server.py build/release "$port" &
server=$!
cleanup() {
  kill "$server" 2>/dev/null || true
  docker ps -aq --filter "label=pdfblood-test=$port" | xargs -r docker rm -f > /dev/null
  rm -rf "$work"
}
trap cleanup EXIT

mkdir "$work/test"
cp tests/cases/A3-invoice.pdf scripts/package_test_inside.sh "$work/test/"
# what every installation has to give
"${PDFBLOOD_BINARY:-npm/native/linux-$(uname -m | sed 's/x86_64/x64/; s/aarch64/arm64/')/pdfblood}" tables --csv tests/cases/A3-invoice.pdf > "$work/test/expected.csv"
chmod -R a+rX "$work"

image_of() {
  case $1 in
    ubuntu) echo ubuntu:24.04 ;;
    debian) echo debian:13-slim ;;
    alpine) echo alpine:3.22 ;;
    fedora) echo fedora:43 ;;
    *) echo "unknown distribution $1" >&2; return 1 ;;
  esac
}
# what a user of each has, or installs, before pdfblood
prepare() {
  case $1 in
    ubuntu | debian) echo 'export DEBIAN_FRONTEND=noninteractive; apt-get -qq update && apt-get -qq install -y --no-install-recommends ca-certificates curl python3 python3-venv python3-pip nodejs npm > /dev/null' ;;
    alpine) echo 'for k in 1 2 3; do apk add --quiet --no-cache python3 py3-pip nodejs npm && break; done' ;;
    fedora) echo 'dnf -q -y install python3 python3-pip nodejs npm diffutils findutils > /dev/null' ;;
  esac
  echo 'python3 -m venv /opt/uv && /opt/uv/bin/pip install --quiet uv'
}

test_one() {
  local name=$1 image prepared=pdfblood-test-$1:$arch
  image=$(image_of "$name")
  if ! docker image inspect "$prepared" > /dev/null 2>&1; then
    docker run --name "pdfblood-test-$port-$name" --label "pdfblood-test=$port" --platform "linux/$arch" --memory 2g --cpus 2 --network host "$image" sh -ec "$(prepare "$name")" 2>&1
    docker commit "pdfblood-test-$port-$name" "$prepared" > /dev/null
    # an image cannot be removed while a container of it is there
    docker rm "pdfblood-test-$port-$name" > /dev/null
  fi
  docker run --rm --label "pdfblood-test=$port" --platform "linux/$arch" --memory 2g --cpus 2 --network host -v "$work/test:/test:ro" "$prepared" \
    sh /test/package_test_inside.sh "$port" "$version" ${WAYS:-sh pip uv npm}
}

failed=0
downloaded=()
for name in "${names[@]}"; do
  docker image inspect "$(image_of "$name")" > /dev/null 2>&1 || downloaded+=("$(image_of "$name")")
  test_one "$name" > "$work/$name.log" 2>&1 &
  echo $! > "$work/$name.pid"
done
for name in "${names[@]}"; do
  if wait "$(cat "$work/$name.pid")"; then result=ok; else result=FAILED; failed=1; fi
  echo "== $name on $arch: $result"
  cat "$work/$name.log"
  [ -n "$keep" ] || docker rmi "pdfblood-test-$name:$arch" > /dev/null 2>&1 || true
done
[ -n "$keep" ] || [ ${#downloaded[@]} = 0 ] || docker rmi "${downloaded[@]}" > /dev/null 2>&1 || true
exit $failed
