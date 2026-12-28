#!/usr/bin/env python3
"""Edits of damaged files: no crash, no hang, and never a broken file.

    python3 -I tools/edit_fuzz.py --cases 50000 [--seed 1] [--jobs 4] [--keep DIR] [FILE...]

Small PDFs (tests/cases, or the files given) are damaged: bytes changed, cut out, doubled or moved, numbers and references
exchanged, keys swapped, object streams and cross-reference data included. Each case runs one editing command on one or two
of them. Whatever pdfblood writes has to be read without a fault by the strict reader of pdf_reader.py, with every object
in its place, a sound page tree and nothing superfluous; what it refuses, it has to refuse with a message, and without
leaving a file. Every run has 1 GB of address space beyond what the program reserves, and 10 seconds."""

import argparse
import concurrent.futures
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from processes import BIN, ROOT, WINDOWS  # noqa: E402
from pdf_reader import Pdf, Ref  # noqa: E402

KEYS = [b"/Kids", b"/Parent", b"/Pages", b"/Count", b"/Contents", b"/Resources", b"/Annots", b"/Type", b"/Page", b"/Length", b"/Filter",
        b"/First", b"/Next", b"/Prev", b"/Dest", b"/Names", b"/Nums", b"/Fields", b"/T", b"/OCGs", b"/D", b"/A", b"/Root", b"/Size", b"/K",
        b"/MediaBox", b"/Rotate", b"/StructParents", b"/AcroForm", b"/Outlines", b"/XObject", b"/Font", b"/FlateDecode", b"/ASCII85Decode"]
ODD = [b"null", b"0", b"-1", b"99999999999999999999", b"1e5", b"[", b"]", b"<<", b">>", b"(", b")", b"()", b"<4", b"/", b"/#", b"true", b"1 0 R",
       b"2 0 R", b"3 0 R", b"endobj", b"stream", b"%", b"\0", b"\r", b"0.0000001", b"[" * 70, b"<</A" * 70, b"4294967296 0 R", b"5 65535 R"]


def damage(data, rng):
    data = bytearray(data)
    for _ in range(rng.choice((1, 1, 1, 2, 3, 6, 15))):
        if not data:
            break
        kind, at = rng.randrange(12), rng.randrange(len(data))
        if kind == 0:
            data[at] = rng.randrange(256)
        elif kind == 1:
            data[at] ^= 1 << rng.randrange(8)
        elif kind == 2:
            del data[at:at + rng.choice((1, 2, 5, 30, 300))]
        elif kind == 3:
            data[at:at] = data[at:at + rng.choice((1, 10, 100, 1000))]
        elif kind == 4:
            data[at:at] = rng.choice(ODD)
        elif kind == 5 and rng.random() < 0.3:
            del data[at:]
        elif kind in (6, 7):
            refs = list(re.finditer(rb"\d+ \d+ R", data))
            if refs:
                one, two = rng.choice(refs), rng.choice(refs)
                data[one.start():one.end()] = data[two.start():two.end()] if kind == 6 else b"%d 0 R" % rng.randrange(40)
        elif kind == 8:
            numbers = list(re.finditer(rb"(?<=[ \[])-?\d+", data))
            if numbers:
                one = rng.choice(numbers)
                data[one.start():one.end()] = rng.choice((b"0", b"-1", b"1", b"65536", b"2147483648", b"1000000000000", b"%d" % rng.randrange(1000)))
        elif kind == 9:
            keys = [m for m in re.finditer(rb"/[A-Za-z]+", data)]
            if keys:
                one = rng.choice(keys)
                data[one.start():one.end()] = rng.choice(KEYS)
        elif kind == 10:
            objects = list(re.finditer(rb"\d+ 0 obj.*?endobj\s*", data, re.S))
            if objects:
                one, two = rng.choice(objects), rng.choice(objects)
                data[one.start():one.end()] = data[two.start():two.end()]
        elif kind == 11:
            streams = [m for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S)]
            if streams:
                one = rng.choice(streams)
                try:
                    inside = bytearray(zlib.decompress(one[1]))
                except zlib.error:
                    continue
                if inside:
                    inside[rng.randrange(len(inside))] = rng.choice(b"0123456789/<>[]()R ")
                    data[one.start(1):one.end(1)] = zlib.compress(inside)
    return bytes(data)


def limits():
    import resource
    if sys.platform != "darwin":  # macOS has no such limit
        resource.setrlimit(resource.RLIMIT_AS, (8_000_000_000, 8_000_000_000))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def command(rng, first, second):
    pick = lambda: rng.choice(("1", "1-", "z", "z-1", "1,1", "2-", "1,z,1"))
    return rng.choice((
        lambda: ["merge", first, second], lambda: ["merge", first, first], lambda: ["merge", second, "--pages", pick(), first],
        lambda: ["split", first], lambda: ["split", first, "--bookmarks"], lambda: ["split", first, "--ranges", pick()],
        lambda: ["rotate", first, "--by", "90"], lambda: ["pages", first, "--keep", pick()], lambda: ["pages", first, "--drop", "1"]))()


def verify(path):
    data = path.read_bytes()
    pdf = Pdf(data)
    assert pdf.pages, "no pages"
    seen = pdf.reachable()
    boxes = {n for n in pdf.where if pdf[Ref(n)].__class__.__name__ == "Stream" and pdf[Ref(n)].get("Type") in ("ObjStm", "XRef")}
    return len(set(pdf.where) - seen - boxes)


def batch(job):
    seed, count, files, keep = job
    rng, out = random.Random(seed), {"cases": 0, "written": 0, "refused": 0, "reported": 0, "faults": [], "slowest": 0.0}
    sources = [pathlib.Path(f).read_bytes() for f in files]
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as d:
        d = pathlib.Path(d)
        for number in range(count):
            for name in ("a.pdf", "b.pdf"):
                (d / name).write_bytes(damage(rng.choice(sources), rng))
            if rng.random() < 0.5:
                (d / "b.pdf").write_bytes(rng.choice(sources))
            args = command(rng, "a.pdf", "b.pdf")
            target = "o" if args[0] == "split" else "o.pdf"
            begun = time.monotonic()
            fault = None
            try:
                r = subprocess.run([BIN, *args, "-o", target], cwd=d, capture_output=True, timeout=10, preexec_fn=None if WINDOWS else limits)
                left = [f for f in os.listdir(d) if f not in ("a.pdf", "b.pdf", "o")]
                made = [d / "o" / f for f in os.listdir(d / "o")] if (d / "o").is_dir() else [d / f for f in left if f == "o.pdf"]
                out["written"] += bool(made)
                if r.returncode in (0, 6):
                    out["reported"] += r.returncode == 6
                    if not made:
                        fault = "nothing was written"
                    for f in made[:40]:
                        try:
                            spare = verify(f)
                            if spare:
                                fault = f"{f.name}: {spare} superfluous objects"
                        except Exception as e:
                            fault = f"{f.name}: {type(e).__name__}: {str(e)[:200]}"
                else:
                    out["refused"] += 1
                    if r.returncode not in (2, 4, 5) or b"error[" not in r.stderr:
                        fault = f"status {r.returncode}: {r.stderr[-300:]!r}"
                    elif made:
                        fault = "refused, and yet it wrote a file"
                if [f for f in left if f != "o.pdf"]:
                    fault = f"left behind: {left}"
            except subprocess.TimeoutExpired:
                fault = "more than 10 seconds"
            out["slowest"] = max(out["slowest"], time.monotonic() - begun)
            out["cases"] += 1
            if fault:
                where = pathlib.Path(keep) / f"{seed}-{number}"
                shutil.copytree(d, where, dirs_exist_ok=True)
                (where / "command").write_text(" ".join(args))
                out["faults"].append(f"{where}: {' '.join(args)}: {fault}")
            for f in ("o", "o.pdf"):
                p = d / f
                shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="*")
    p.add_argument("--cases", type=int, default=2000)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--keep", default=str(ROOT / "build" / "edit-faults"))
    o = p.parse_args()
    os.makedirs(o.keep, exist_ok=True)
    files = o.files or sorted(map(str, (ROOT / "tests" / "cases").glob("*.pdf"))) + sorted(map(str, (ROOT / "build" / "edit").glob("[a-z]*.pdf")))
    files = [f for f in files if os.path.isfile(f) and 0 < os.path.getsize(f) < 60_000]
    size = 100
    jobs = [(o.seed * 1_000_000 + i, min(size, o.cases - i * size), files, o.keep) for i in range((o.cases + size - 1) // size)]
    total, faults = {"cases": 0, "written": 0, "refused": 0, "reported": 0}, []
    slowest = 0.0
    with concurrent.futures.ProcessPoolExecutor(o.jobs) as pool:
        for r in pool.map(batch, jobs):
            for k in total:
                total[k] += r[k]
            faults += r["faults"]
            slowest = max(slowest, r["slowest"])
    for f in faults[:20]:
        print("FAULT", f[:500])
    print(f"edit fuzz: {total}, {len(faults)} faults, slowest {slowest:.2f} s, {len(files)} files")
    sys.exit(1 if faults else 0)


if __name__ == "__main__":
    main()
