"""Looks for silent loss: damaged copies of good documents whose text shrinks while the run says all is well.

For each document, mutants of every kind are made (seeded); one that exits 0 with no page error and
lacks characters that the original gives is kept and listed, with the bytes around the change.

  mutants.py --corpus DIR [--files 60] [--per-kind 3] [--seed 1] [--keep DIR]
"""

import argparse
import collections
import concurrent.futures
import json
import os
import pathlib
import random
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
KINDS = ["truncate", "zero", "delete", "insert", "bitflip", "length", "offset", "endobj", "endstream", "count", "kids", "tail"]


def read(binary: str, path: pathlib.Path) -> tuple[int, collections.Counter, bool]:
    """Exit status, how often each character comes, and whether any record carries an error."""
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
    try:
        p = subprocess.run([binary, "text", "--jsonl", "--jobs", "1", str(path)], capture_output=True, timeout=60, env=env)
    except subprocess.TimeoutExpired:
        return -99, collections.Counter(), True
    chars, errors = collections.Counter(), False
    for line in p.stdout.decode("utf-8", "replace").splitlines():
        record = json.loads(line)
        errors = errors or record["error"] is not None
        chars.update("".join((record["result"] or "").split()))
    return p.returncode, chars, errors


def replace_one(data: bytes, pattern: bytes, rng: random.Random, new) -> tuple[bytes, int] | None:
    found = list(re.finditer(pattern, data))
    if not found:
        return None
    m = rng.choice(found)
    return data[: m.start()] + new(m) + data[m.end() :], m.start()


def mutate(data: bytes, kind: str, rng: random.Random) -> tuple[bytes, int] | None:
    """The damaged bytes and where the damage starts, or None when the kind does not apply."""
    n = len(data)
    if n < 200:
        return None
    at = rng.randrange(20, n - 20)
    size = rng.choice([1, 4, 16, 64, 256])
    if kind == "truncate":
        return data[:at], at
    if kind == "zero":
        return data[:at] + bytes(min(size, n - at)) + data[at + size :], at
    if kind == "delete":
        return data[:at] + data[at + size :], at
    if kind == "insert":
        return data[:at] + bytes(rng.randrange(256) for _ in range(size)) + data[at:], at
    if kind == "bitflip":
        return data[:at] + bytes([data[at] ^ (1 << rng.randrange(8))]) + data[at + 1 :], at
    if kind == "length":
        return replace_one(data, rb"/Length \d+", rng, lambda m: b"/Length %d" % rng.choice([0, 1, 7, 99999999]))
    if kind == "offset":
        return replace_one(data, rb"\n\d{10} \d{5} n", rng, lambda m: b"\n%010d 00000 n" % rng.randrange(n))
    if kind == "endobj":
        return replace_one(data, rb"endobj", rng, lambda m: b"      ")
    if kind == "endstream":
        return replace_one(data, rb"endstream", rng, lambda m: b"         ")
    if kind == "count":
        return replace_one(data, rb"/Count \d+", rng, lambda m: b"/Count %d" % rng.choice([0, 1, 9999]))
    if kind == "kids":
        return replace_one(data, rb"(?<=[\[ ])\d+ 0 R(?=[^<>]{0,40}\])", rng, lambda m: b"99999 0 R")
    return data + bytes(rng.randrange(256) for _ in range(size * 8)), n


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default=str(ROOT / "pdfblood"))
    parser.add_argument("--corpus", default=str(ROOT / "corpus"))
    parser.add_argument("--files", type=int, default=60)
    parser.add_argument("--per-kind", type=int, default=3)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--keep", default=str(ROOT / "build" / "mut"))
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()

    corpus = pathlib.Path(args.corpus)
    keep = pathlib.Path(args.keep)
    keep.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    candidates = sorted(corpus.rglob("*.pdf"))
    rng.shuffle(candidates)
    good = []
    for path in candidates:
        if len(good) >= args.files:
            break
        if 1000 < path.stat().st_size < 600_000:
            code, chars, errors = read(args.binary, path)
            if code == 0 and not errors and chars.total() > 100:
                good.append((path, chars))

    def one(item):
        number, (path, chars) = item
        local = random.Random(f"{args.seed}:{number}")
        data = path.read_bytes()
        found, runs = [], 0
        for kind in KINDS:
            for i in range(args.per_kind):
                made = mutate(data, kind, local)
                if made is None:
                    continue
                target = keep / f"{number:02d}-{kind}-{i}.pdf"
                target.write_bytes(made[0])
                code, after, errors = read(args.binary, target)
                runs += 1
                lost = (chars - after).total()
                if code == 0 and not errors and lost:
                    at = made[1]
                    found.append({"mutant": target.name, "source": str(path.relative_to(corpus)), "kind": kind, "at": at, "lost": lost, "of": chars.total(), "was": repr(data[max(0, at - 40) : at + 60]), "is": repr(made[0][max(0, at - 40) : at + 60])})
                else:
                    target.unlink()
                if code not in (0, 3, 4, 5, 6):
                    found.append({"mutant": target.name, "source": str(path.relative_to(corpus)), "kind": "BAD EXIT %d" % code, "at": made[1], "lost": chars.total(), "of": chars.total()})
        return found, runs

    silent, runs = [], 0
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for found, n in pool.map(one, enumerate(good)):
            silent += found
            runs += n
    silent.sort(key=lambda s: -s["lost"] / s["of"])
    (keep / "silent.json").write_text(json.dumps(silent, indent=1))
    print(f"{len(good)} documents, {runs} mutants, {len(silent)} silent losses")
    print(collections.Counter(s["kind"] for s in silent).most_common())


if __name__ == "__main__":
    main()
