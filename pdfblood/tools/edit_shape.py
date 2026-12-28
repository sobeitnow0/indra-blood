#!/usr/bin/env python3
"""Whether a value stands in its place or is an object of its own must not change what an editing command makes of a file.

    python3 -I tools/edit_shape.py [--binary BIN] [--jobs 4] [--work DIR] FILE_OR_DIR...

Each file is first written by pdfblood itself (`rotate` by 180), so that the strict reader of pdf_reader.py can take it apart.
Then it is written twice more: once with every array and dictionary moved into an object of its own, and once with every
object that can be moved into the places that name it. Each command has to make the same of all three. Two files are the
same when they unfold to the same tree from the catalog, down to a depth no list of a catalog reaches."""

import argparse
import concurrent.futures
import hashlib
import pathlib
import subprocess
import sys
import tempfile
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from pdf_reader import Name, Pdf, Ref, Stream  # noqa: E402

DEPTH = 16
COMMANDS = (["merge", "IN", "IN"], ["pages", "IN", "--keep", "z-1"], ["pages", "IN", "--keep", "1"], ["pages", "IN", "--keep", "1,1"], ["rotate", "IN", "--by", "90"])


def text(v, refs):
    if isinstance(v, Ref):
        return b"%d 0 R" % refs.get(v, v)
    if isinstance(v, dict):
        return b"<<" + b"".join(text(Name(k), refs) + b" " + text(x, refs) for k, x in v.items()) + b">>"
    if isinstance(v, list):
        return b"[" + b" ".join(text(x, refs) for x in v) + b"]"
    if isinstance(v, str):
        return b"/" + b"".join(bytes([c]) if 0x21 <= c <= 0x7E and c not in b"()<>[]{}/%#" else b"#%02X" % c for c in v.encode("latin1"))
    if isinstance(v, bytes):
        return b"<" + v.hex().encode() + b">"
    if isinstance(v, bool) or v is None:
        return {True: b"true", False: b"false", None: b"null"}[v]
    return (b"%d" % v) if isinstance(v, int) else (b"%.17f" % v).rstrip(b"0").rstrip(b".") or b"0"


def write(objects, root, path):
    """`objects`: number to value; numbers may have gaps."""
    out, where = bytearray(b"%PDF-1.7\n"), {}
    for n, v in objects.items():
        where[n] = len(out)
        raw = getattr(v, "raw", None)
        out += b"%d 0 obj\n" % n + text(v, {}) + (b"\nstream\n" + raw + b"\nendstream" if isinstance(v, Stream) else b"") + b"\nendobj\n"
    start, size = len(out), max(objects) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    out += b"".join(b"%010d 00000 n \n" % where[n] if n in where else b"0000000000 00000 f \n" for n in range(1, size))
    out += b"trailer\n<</Size %d/Root %d 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (size, root, start)
    path.write_bytes(out)


def plain(pdf):
    return {int(n): pdf[Ref(n)] for n in sorted(pdf.reachable())}


def moved_out(objects):
    """Every array and dictionary in another one becomes an object."""
    out, free = {}, [max(objects)]

    def move(v, top=False):
        if isinstance(v, Stream):
            s = Stream({k: move(x) if k not in ("Length", "Filter", "DecodeParms") else x for k, x in v.items()})
            s.raw = v.raw
            return s
        if isinstance(v, (dict, list)) and not isinstance(v, str):
            new = {k: move(x) for k, x in v.items()} if isinstance(v, dict) else [move(x) for x in v]
            if top:
                return new
            free[0] += 1
            out[free[0]] = new
            return Ref(free[0])
        return v

    for n, v in objects.items():
        out[n] = move(v, True)
    return dict(sorted(out.items()))


def moved_in(objects):
    """Every object that nothing tells from another by its number goes into the places that name it."""
    fixed = set()
    for n, v in objects.items():
        # pages, fields, annotations, layers, bookmarks and tags are told apart by their number
        if isinstance(v, Stream) or isinstance(v, dict) and ("Type" in v and v["Type"] not in ("Annot", "Font", "FontDescriptor", "Encoding", "Metadata", "Names", "Action", "ExtGState", "Filespec")
                                                            or {"Parent", "P", "Subtype", "T", "Title", "Next", "F", "S", "FT", "Kids", "ParentTree"} & set(v)):
            fixed.add(n)
    # what comes back to itself has to be named somewhere on the way
    state = {}

    def visit(start):
        stack = [(start, None)]
        while stack:
            n, it = stack.pop()
            if it is None:
                if state.get(n) or n in fixed or n not in objects:
                    continue
                state[n] = 1
                it = iter([r for r in refs(objects[n])])
            for r in it:
                if r in fixed or r not in objects:
                    continue
                if state.get(r) == 1:
                    fixed.add(r)
                elif not state.get(r):
                    stack += [(n, it), (r, None)]
                    break
            else:
                state[n] = 2

    for n in objects:
        visit(n)

    def move(v, depth=0):
        if isinstance(v, Ref):
            if v in objects and v not in fixed and depth >= 40:
                fixed.add(int(v))
            return move(objects[v], depth + 1) if v in objects and v not in fixed else v
        if isinstance(v, Stream):
            s = Stream({k: move(x, depth + 1) for k, x in v.items()})
            s.raw = v.raw
            return s
        if isinstance(v, dict):
            return {k: move(x, depth + 1) for k, x in v.items()}
        return [move(x, depth + 1) for x in v] if isinstance(v, list) else v

    # a long chain needs an object now and then
    while True:
        before = len(fixed)
        made = {n: move(v) for n, v in objects.items() if n in fixed}
        if len(fixed) == before:
            return made


def refs(v):
    todo = [v]
    while todo:
        v = todo.pop()
        if isinstance(v, Ref):
            yield int(v)
        elif isinstance(v, dict):
            todo += v.values()
        elif isinstance(v, list):
            todo += v


def unpacked(pdf, stream):
    """The data of a stream; as it stands when it has another filter or is damaged."""
    kinds = pdf[stream.get("Filter")]
    kinds = [pdf[k] for k in kinds] if isinstance(kinds, list) else [kinds] if kinds else []
    if kinds not in ([], ["FlateDecode"]) or "DecodeParms" in stream:
        return stream.raw
    try:
        return zlib.decompress(stream.raw) if kinds else stream.raw
    except zlib.error:
        return stream.raw


def shape(pdf):
    """A digest of what the catalog unfolds to."""
    memo = {}

    def digest(v, depth):
        if isinstance(v, Ref):
            key = (int(v), depth)
            if key not in memo:
                memo[key] = b"" if depth <= 0 else digest(pdf[v], depth)
            return memo[key]
        if depth <= 0:
            return b""
        h = hashlib.sha1()
        if isinstance(v, dict):
            for k in sorted(v):
                if k != "Length" and pdf[v[k]] is not None:
                    h.update(k.encode() + b"=" + digest(v[k], depth - 1) + b";")
            if isinstance(v, Stream):
                h.update(hashlib.sha1(unpacked(pdf, v)).digest())
        elif isinstance(v, list):
            h.update(b"[")
            for x in v:
                h.update(digest(x, depth - 1) + b",")
        else:
            h.update(repr(float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v).encode())
        return h.digest()

    return {k: digest(pdf.root[k], DEPTH).hex()[:12] for k in pdf.root if pdf[pdf.root[k]] is not None}


def compare(binary, path, work, commands=COMMANDS):
    """The differences, one line for each."""
    run = lambda *a, **k: subprocess.run([binary, *map(str, a)], capture_output=True, timeout=60)
    with tempfile.TemporaryDirectory(dir=work) as d:
        d = pathlib.Path(d)
        r = run("rotate", path, "--by", "180", "-o", d / "first.pdf")
        if r.returncode:
            return
        try:
            pdf = Pdf((d / "first.pdf").read_bytes())
            objects = plain(pdf)
        except (AssertionError, KeyError, RecursionError):
            return
        root = int(pdf.trailer["Root"])
        for name, made in (("as-is", objects), ("out", moved_out(objects)), ("in", moved_in(objects))):
            (d / name).mkdir()
            write(made, root, d / name / "x.pdf")
        for args in commands:
            made = {}
            for name in ("as-is", "out", "in"):
                r = run(*[d / name / "x.pdf" if a == "IN" else a for a in args], "-o", d / "o.pdf", "--force")
                said = b"\n".join(l for l in r.stderr.replace(bytes(d / name), b"").splitlines() if b"could not be read" not in l)
                made[name] = (r.returncode, said, shape(Pdf((d / "o.pdf").read_bytes())) if r.returncode in (0, 6) else None)
            for name in ("out", "in"):
                if made[name] != made["as-is"]:
                    a, b = made["as-is"], made[name]
                    where = sorted(k for k in set(a[2] or {}) | set(b[2] or {}) if (a[2] or {}).get(k) != (b[2] or {}).get(k))
                    yield f"{path}: {' '.join(args)}: with values moved {name}: status {a[0]} and {b[0]}, differs in {where}; said {b[1][-200:] if a[1] != b[1] else 'the same'}"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    root = pathlib.Path(__file__).resolve().parent.parent
    p.add_argument("paths", nargs="+")
    p.add_argument("--binary", default=str(root / "pdfblood"))
    p.add_argument("--work", default=str(root / "build"))
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--shard", default="0/1")
    p.add_argument("--most", type=int, default=400_000, help="larger files are left out")
    o = p.parse_args()
    files = [f for x in map(pathlib.Path, o.paths) for f in (sorted(x.rglob("*.pdf")) if x.is_dir() else [x])]
    i, n = map(int, o.shard.split("/"))
    files = [f for f in files if f.stat().st_size <= o.most][i::n]
    sys.setrecursionlimit(10_000)
    with concurrent.futures.ProcessPoolExecutor(o.jobs) as pool:
        faults = [x for r in pool.map(one, [(o.binary, f, o.work) for f in files]) for x in r]
    for f in faults:
        print("FAULT", f)
    print(f"shapes: {len(files)} files, {len(faults)} differences")
    sys.exit(1 if faults else 0)


def one(job):
    try:
        return list(compare(*job))
    except Exception as e:
        return [f"{job[1]}: {type(e).__name__}: {str(e)[:200]}"]


if __name__ == "__main__":
    main()
