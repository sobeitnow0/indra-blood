#!/usr/bin/env python3
"""Pages of several real files, and pages taken again, in one new file: the lists of layers, fields, names, labels, bookmarks and tags are put together there.

    python3 -I tools/edit_partial.py --work DIR [--qpdf qpdf] [--binary ./pdfblood] [--shard 0/8] [--jobs 4] FILE_OR_DIR...

Every new file has to be read by the strict reader of pdf_reader.py down to its last object, and `qpdf --check` may not complain of
it in a way that it does not complain of the files it was made from. pdfblood has to read it again without finding damage, with
the text that the pages had. A document that was taken in part before has to come out as when it is taken alone."""

import argparse
import collections
import concurrent.futures
import json
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from pdf_reader import Pdf, Ref  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
KINDS = (b"/OCProperties", b"/AcroForm", b"/Names", b"/Dests", b"/PageLabels", b"/StructTreeRoot", b"/Outlines")


def run(*words):
    return subprocess.run([str(w) for w in words], capture_output=True, timeout=120)


def complaints(o, path):
    if not o.qpdf:
        return set()
    lines = run(o.qpdf, "--check", path).stderr.decode("utf-8", "replace").splitlines()
    # what is wrong, without where: the last part of the line, without numbers
    lines = [re.sub(r"\S*\d\S*", "", re.split(r"\): |: ", line)[-1]).strip(" :,") for line in lines if line.startswith(("WARNING", "qpdf:"))]
    return {line for line in lines if "succeeded with warnings" not in line}


def pages_of(o, path):
    """The text of each page; none when pdfblood finds the file damaged."""
    r = run(o.binary, "text", path)
    # what a layer hides depends on the file as a whole
    return r.stdout.decode("utf-8", "replace").split("\f") if r.returncode == 0 and b"switched off" not in r.stderr else None


def one(job):
    o, path, other = job
    faults, count = [], 0
    n, m = (json.loads(run(o.binary, "info", p).stdout)["page_count"] for p in (path, other))
    if n > o.pages or m > o.pages:
        return 0, []
    known = complaints(o, path) | complaints(o, other)
    text, more = pages_of(o, path), pages_of(o, other)
    everything, last = list(range(1, n + 1)), f"{n}"
    ways = [(["pages", path, "--keep", "1,1"], [1, 1], []), (["pages", path, "--keep", f"z-1,{last},1"], [*reversed(everything), n, 1], []),
            (["merge", path, "--pages", "1", other, "--pages", "1"], [1], [1]), (["merge", path, "--pages", f"{last},1", other, path], [n, 1], None)]
    with tempfile.TemporaryDirectory(dir=o.work) as d:
        made = pathlib.Path(d) / "made.pdf"
        for args, mine, theirs in ways:
            name = f"{path}: {args[0]} {' '.join(str(a) for a in args[2:])}"
            r = run(o.binary, *args, "-o", made, "--force")
            if r.returncode not in (0, 6):
                continue
            count += 1
            try:
                pdf = Pdf(made.read_bytes())
                # the data of streams is that of the files and can be damaged there
                for num in pdf.where:
                    assert pdf[Ref(num)] is not Ellipsis
                assert not pdf.reachable() - set(pdf.where), "a reference to nothing"
            except Exception as e:
                faults.append(f"{name}: {type(e).__name__}: {str(e)[:200]}")
                continue
            if new := complaints(o, made) - known:
                faults.append(f"{name}: qpdf: {sorted(new)[:3]}")
            again = pages_of(o, made)
            if text and more and again is not None:
                want = [text[i - 1] for i in mine] + ([more[i - 1] for i in theirs] if theirs is not None else more + text)
                if again != want:
                    faults.append(f"{name}: the text of the pages is another")
            elif text and more and r.returncode == 0 and (hurt := run(o.binary, "text", made)).returncode:
                faults.append(f"{name}: read again: {hurt.stderr[-150:]}")
        if n > 1:
            for place, ranges in (("a", "1-z"), ("b", "1,1-z")):
                r = run(o.binary, "split", path, "--ranges", ranges, "-o", pathlib.Path(d) / place)
            whole = [sorted((pathlib.Path(d) / place).glob("*-*-*.pdf")) or sorted((pathlib.Path(d) / place).glob("*.pdf")) for place in "ab"]
            if r.returncode in (0, 6) and all(whole):
                count += 1
                if max(p.stat().st_size for p in whole[0]) != max(p.stat().st_size for p in whole[1]) or max(whole[0], key=lambda p: p.stat().st_size).read_bytes() != max(whole[1], key=lambda p: p.stat().st_size).read_bytes():
                    faults.append(f"{path}: whole after a part of it is not the same as whole")
    return count, faults


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("paths", nargs="+")
    p.add_argument("--binary", default=str(ROOT / "pdfblood"))
    p.add_argument("--qpdf", default="")
    p.add_argument("--work", required=True)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--shard", default="0/1")
    p.add_argument("--pages", type=int, default=60, help="longer files are left out")
    o = p.parse_args()
    files = [f for x in map(pathlib.Path, o.paths) for f in (sorted(x.rglob("*.pdf")) if x.is_dir() else [x])]
    # with something to put together: seen through pdfblood itself, which unpacks what is packed
    having = []
    for f in files:
        r = run(o.binary, "rotate", f, "--by", "180", "-o", pathlib.Path(o.work) / f"seen-{o.shard.replace('/', '-')}.pdf", "--force") if hash_of(f, o.shard) else None
        if r and r.returncode == 0:
            try:
                root = repr(Pdf((pathlib.Path(o.work) / f"seen-{o.shard.replace('/', '-')}.pdf").read_bytes()).root).encode()
            except Exception:
                continue
            if kinds := frozenset(k for k in KINDS if b"'" + k[1:] + b"'" in root):
                having.append((f, kinds))
    # each with the next one that has a kind of list in common
    jobs = []
    for i, (f, kinds) in enumerate(having):
        rest = having[i + 1:] + having[:i + 1]
        jobs.append((o, f, next((g for g, k in rest if k & kinds and (b"/OCProperties" not in kinds or b"/OCProperties" in k)), f)))
    seen = collections.Counter(k.decode() for _, kinds in having for k in kinds)
    with concurrent.futures.ProcessPoolExecutor(o.jobs) as pool:
        results = list(pool.map(guarded, jobs))
    for _, faults in results:
        for fault in faults:
            print("FAULT", fault)
    print(json.dumps({"files": len(having), "made": sum(c for c, _ in results), "faults": sum(len(f) for _, f in results), **seen}))
    sys.exit(any(f for _, f in results))


def hash_of(path, shard):
    """Whether a file belongs to this part of the work."""
    i, n = map(int, shard.split("/"))
    return sum(path.name.encode()) % n == i


def guarded(job):
    try:
        return one(job)
    except Exception as e:
        return 0, [f"{job[1]}: {type(e).__name__}: {str(e)[:200]}"]


if __name__ == "__main__":
    main()
