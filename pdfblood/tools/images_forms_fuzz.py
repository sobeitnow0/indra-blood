#!/usr/bin/env python3
"""Damaged files for `images` and `form`: no crash, no hang, and nothing invalid is written.

    python3 -I tools/images_forms_fuzz.py [--binary ./pdfblood] [--cases 2000] [--seed 1] [--jobs 4] [--qpdf PATH] [--keep DIR] FILE...

Every FILE is a seed; without any, those under tests/pictures and the form of forms_test.py are taken. A case changes a seed in one to
six ways and runs a command over it. What is written has to be whole: PNG files are unpacked, JPEG and JPEG 2000 files have
to begin as such, and PDF files are read again, by qpdf too when it is there.
"""
import argparse
import atexit
import collections
import concurrent.futures
import json
import os
import pathlib
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from forms_test import make as form_case  # noqa: E402
from processes import BIN  # noqa: E402

LIMIT = 20
NUMBERS = [b"0", b"-1", b"1", b"2", b"65535", b"65536", b"99999", b"2147483647", b"4294967295", b"-2147483648", b"99999999999999", b"0.0001", b"1e9"]
WORDS = [b"/DCTDecode", b"/JPXDecode", b"/JBIG2Decode", b"/CCITTFaxDecode", b"/FlateDecode", b"/LZWDecode", b"/RunLengthDecode", b"/Indexed", b"/DeviceN",
         b"/Separation", b"/ICCBased", b"/Lab", b"/DeviceCMYK", b"/DeviceRGB", b"/DeviceGray", b"/Pattern", b"/SMask", b"/Mask", b"/Matte", b"/Decode",
         b"/Kids", b"/Parent", b"/Fields", b"/Opt", b"/AP", b"/N", b"/MK", b"/DA", b"/Tx", b"/Btn", b"/Ch", b"/Sig", b"/V", b"/Off", b"null", b"true", b"[", b"]", b"<<", b">>"]


def damage(data, rng):
    d = bytearray(data)
    for _ in range(rng.choice((1, 1, 1, 2, 3, 6))):
        if len(d) < 16:
            break
        kind = rng.randrange(10)
        at = rng.randrange(len(d))
        if kind == 0:
            d[at] = rng.randrange(256)
        elif kind == 1:
            d[at] ^= 1 << rng.randrange(8)
        elif kind == 2:
            for i in range(at, min(at + rng.randrange(1, 64), len(d))):
                d[i] = rng.randrange(256)
        elif kind == 3:
            del d[at:at + rng.randrange(1, 200)]
        elif kind == 4:
            d[at:at] = d[rng.randrange(len(d)):][:rng.randrange(1, 200)]
        elif kind == 5 and rng.random() < 0.3:
            del d[at:]
        elif kind in (6, 7, 8):
            # a number of a dictionary becomes another one, or a reference leads elsewhere
            window = bytes(d[at:at + 4000])
            found = [m for m in re.finditer(rb"(?<=[ /\[A-Za-z])-?\d+(?:\.\d+)?", window)][:40]
            if found:
                m = rng.choice(found)
                new = rng.choice(NUMBERS) if rng.random() < 0.6 else b"%d" % rng.randrange(60)
                d[at + m.start():at + m.end()] = (b" " if window[m.start() - 1:m.start()].isalpha() else b"") + new
        else:
            window = bytes(d[at:at + 4000])
            found = [m for m in re.finditer(rb"/[A-Za-z0-9]+", window)][:40]
            if found:
                m = rng.choice(found)
                d[at + m.start():at + m.end()] = rng.choice(WORDS)
    return bytes(d)


def png_trouble(d):
    if d[:8] != b"\x89PNG\r\n\x1a\n":
        return "no PNG file"
    at, body, head, names = 8, b"", None, []
    while at + 12 <= len(d):
        n = struct.unpack(">I", d[at:at + 4])[0]
        name, part = d[at + 4:at + 8], d[at + 8:at + 8 + n]
        if struct.unpack(">I", d[at + 8 + n:at + 12 + n])[0] != zlib.crc32(name + part):
            return "a wrong checksum"
        names.append(name)
        if name == b"IHDR":
            head = struct.unpack(">IIBBBBB", part)
        elif name == b"IDAT":
            body += part
        at += 12 + n
    if at != len(d) or not head or names[0] != b"IHDR" or names[-1] != b"IEND":
        return "chunks out of order"
    width, height, bits, kind = head[:4]
    if kind == 3 and b"PLTE" not in names:
        return "no palette"
    stride = (width * {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind] * bits + 7) // 8 + 1
    rows = zlib.decompress(body)
    if len(rows) != stride * height or not width or not height:
        return "rows of a wrong length"
    if max(rows[::stride]) > 4:
        return "an unknown filter"
    return None


def one(job):
    binary, qpdf, seed_path, number, keep = job
    rng = random.Random(number)
    with open(seed_path, "rb") as f:
        data = damage(f.read(), rng)
    folder = tempfile.mkdtemp(prefix="pdfblood-fuzz-")
    trouble, status = None, None
    try:
        path = os.path.join(folder, "in.pdf")
        with open(path, "wb") as f:
            f.write(data)
        out = os.path.join(folder, "out")
        form = b"AcroForm" in data and rng.random() < 0.9
        started = time.monotonic()
        limits = ["--max-memory", "400M"]

        def run(args):
            return subprocess.run([binary, *args, *limits], capture_output=True, timeout=LIMIT)

        r = run(["form", path, "--json"] if form else ["images", path, "-o", out, "--json"])
        status = r.returncode
        runs = [r]
        if r.returncode in (0, 6) and r.stdout:
            result = json.loads(r.stdout)
            if form and result["fields"]:
                sets = []
                for field in rng.sample(result["fields"], min(4, len(result["fields"]))):
                    value = rng.choice(field.get("allowed") or ["Jos\u00e9 7", "7", "x" * 300, "a\nb", ""])
                    if "=" not in field["name"] and field["name"] and "\0" not in field["name"] + value:
                        sets += ["--set", field["name"] + "=" + value]
                r = run(["form", path, "-o", out, *(sets or ["--flatten"]), *(["--flatten"] if rng.random() < 0.4 else [])])
                runs.append(r)
                status = r.returncode
                if r.returncode in (0, 6) and os.path.exists(out):
                    again = run(["form", out, "--json"])
                    runs.append(again)
                    if again.returncode not in (0, 4, 6):
                        trouble = f"the output cannot be read: {again.returncode}"
                    if qpdf:
                        c = subprocess.run([qpdf, "--check", out], capture_output=True, timeout=60)
                        if c.returncode == 2:
                            # what qpdf finds wrong in the input too is not ours
                            b = subprocess.run([qpdf, "--check", path], capture_output=True, timeout=60)
                            words = c.stderr.decode(errors="replace")
                            # a page that lists content which is not there does so in the output too
                            lost = "ignoring non-stream in an array of streams"
                            same = lost.encode() in b.stderr
                            told = r.returncode == 6 and all("content stream" in w or same and lost in w for w in words.splitlines() if w.startswith("ERROR"))
                            if b.returncode != 2 and not told:
                                trouble = "qpdf: " + c.stderr.decode(errors="replace")[-300:]
                elif os.path.exists(out):
                    trouble = "a file is left after an error"
            elif not form:
                for picture in result["images"]:
                    if not picture["path"]:
                        if not picture["error"]:
                            trouble = "a picture is missing without a word"
                        continue
                    with open(picture["path"], "rb") as f:
                        d = f.read()
                    if picture["format"] == "png":
                        trouble = trouble or png_trouble(d)
                    elif picture["format"] == "jpeg" and d[:2] != b"\xff\xd8" or picture["format"] == "jpeg2000" and d[:4] not in (b"\xff\x4f\xff\x51", b"\0\0\0\x0c"):
                        trouble = "the file is not what it is said to be"
                if os.path.isdir(out) and any(name.startswith(".pdfblood") for name in os.listdir(out)):
                    trouble = "a temporary file is left"
        for r in runs:
            if r.returncode not in (0, 1, 2, 4, 5, 6):
                trouble = f"exit {r.returncode}: {r.stderr.decode(errors='replace')[-300:]}"
            elif b"of memory" in r.stderr and form:
                trouble = "more than 400 MB of memory"
        if not trouble and time.monotonic() - started > LIMIT * 0.7:
            trouble = f"{time.monotonic() - started:.1f} s"
    except subprocess.TimeoutExpired as e:
        trouble = f"no end after {LIMIT} s: {e.cmd[1]}"
    except Exception as e:  # what cannot be parsed is a fault of the output
        trouble = f"{type(e).__name__}: {e}"
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if trouble and keep:
        with open(os.path.join(keep, f"{number}.pdf"), "wb") as f:
            f.write(data)
    return number, os.path.basename(seed_path), status, trouble


def main():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="*")
    p.add_argument("--binary", default=BIN)
    p.add_argument("--cases", type=int, default=2000)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--qpdf", default=shutil.which("qpdf"))
    p.add_argument("--keep")
    a = p.parse_args()
    seeds = a.files or sorted(str(f) for f in pathlib.Path(here, "tests", "pictures").glob("*.pdf"))
    made = tempfile.mkdtemp(prefix="pdfblood-fuzz-")
    atexit.register(shutil.rmtree, made, True)
    if not a.files:
        seeds.append(os.path.join(made, "form.pdf"))
        pathlib.Path(seeds[-1]).write_bytes(form_case())
    if a.keep:
        os.makedirs(a.keep, exist_ok=True)
    rng = random.Random(a.seed)
    jobs = [(os.path.abspath(a.binary), a.qpdf, rng.choice(seeds), a.seed * 10_000_000 + i, a.keep) for i in range(a.cases)]
    counts, bad, started = collections.Counter(), [], time.monotonic()
    with concurrent.futures.ProcessPoolExecutor(a.jobs) as pool:
        for number, seed, status, trouble in pool.map(one, jobs, chunksize=16):
            counts[status] += 1
            if sum(counts.values()) % 1000 == 0:
                print(f"{sum(counts.values())} cases, {time.monotonic() - started:.0f} s", file=sys.stderr, flush=True)
            if trouble:
                bad.append((number, seed, trouble))
    print(f"{a.cases} cases from {len(seeds)} files; statuses {dict(sorted(counts.items(), key=str))}; {len(bad)} faults")
    for number, seed, trouble in bad[:40]:
        print(f"  {number} {seed}: {trouble}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
