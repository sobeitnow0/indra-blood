"""Downloads the public PDFs of files.txt to .cache/benchmark/files, each checked by its digest."""

import hashlib
import pathlib
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
CACHE = HERE.parent / ".cache" / "benchmark"
FILES = CACHE / "files"


def listed(use: str | None = None) -> list[pathlib.Path]:
    return [FILES / name for _, kind, name, _ in entries() if use in (None, kind)]


def entries() -> list[list[str]]:
    lines = (HERE / "files.txt").read_text().splitlines()
    return [line.split() for line in lines if line and not line.startswith("#")]


def good(path: pathlib.Path, digest: str) -> bool:
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest


def fetch() -> None:
    for digest, _, name, address in entries():
        path = FILES / name
        if good(path, digest):
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(address, headers={"User-Agent": "benchmark-files/1"})
        with urllib.request.urlopen(request, timeout=120) as answer:
            path.write_bytes(answer.read())
        if not good(path, digest):
            path.unlink()
            sys.exit(f"{address} no longer gives the file that was measured")


if __name__ == "__main__":
    fetch()
    print(f"{len(entries())} files in {FILES}")
