"""Runs the pinned pdfplumber over the corpus and caches its answers in build/oracle/.

The answers are the reference the harness compares against; nothing in the product reads them.
"""

import argparse
import concurrent.futures
import json
import logging
import pathlib
import resource
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PINNED = "0.11.11"
TEXT_STRATEGY = {"vertical_strategy": "text", "horizontal_strategy": "text"}
# Bump when the shape of the cached answers changes, so that stale ones are redone.
FORMAT = 2


def password_of(path: str) -> str:
    """A generated file may come with the password that opens it, in `<name>.password`."""
    sidecar = pathlib.Path(path + ".password")
    return sidecar.read_text() if sidecar.exists() else ""


def answers(path: str) -> dict:
    import pdfplumber

    if pdfplumber.__version__ != PINNED:
        sys.exit(f"pdfplumber {pdfplumber.__version__} is not the pinned {PINNED}")
    logging.disable(logging.CRITICAL)

    def attempt(f):
        try:
            return {"ok": f()}
        except BaseException as e:  # the oracle may fail in any way on damaged files
            return {"error": type(e).__name__}

    def words(page):
        return [[w["text"], w["x0"], w["x1"], w["top"], w["bottom"]] for w in page.extract_words()]

    def chars(page):
        return [[c["text"], c["x0"], c["x1"], c["top"], c["bottom"], bool(c["upright"]), c["size"]] for c in page.chars]

    result = {"format": FORMAT, "pages": []}
    try:
        with pdfplumber.open(path, password=password_of(path)) as pdf:
            for page in pdf.pages:
                result["pages"].append(
                    {
                        "chars": attempt(lambda: chars(page)),
                        "text": attempt(page.extract_text),
                        "words": attempt(lambda: words(page)),
                        "tables": attempt(page.extract_tables),
                        "tables_text": attempt(lambda: page.extract_tables(TEXT_STRATEGY)),
                    }
                )
                page.close()
    except BaseException as e:
        result["error"] = type(e).__name__
    return result


def limit() -> None:
    if sys.platform != "darwin":  # macOS has no such limit
        resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default=str(ROOT / "corpus"))
    parser.add_argument("--out", default=str(ROOT / "build" / "oracle"))
    parser.add_argument("--one", nargs=2, metavar=("FILE", "OUT"))
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--jobs", type=int, default=1, help="files answered at the same time, one process each")
    args = parser.parse_args()

    if args.one:
        data = answers(args.one[0])
        pathlib.Path(args.one[1]).write_text(json.dumps(data))
        return

    corpus = pathlib.Path(args.corpus)

    def answer(pdf: pathlib.Path) -> None:
        out = pathlib.Path(args.out) / (str(pdf.relative_to(corpus)) + ".json")
        if out.exists() and not args.force and json.loads(out.read_text()).get("format") == FORMAT:
            return
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, "-I", __file__, "--one", str(pdf), str(out)]
        try:
            code = subprocess.run(cmd, timeout=600, preexec_fn=limit, capture_output=True).returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
        if code != 0:
            out.write_text(json.dumps({"format": FORMAT, "pages": [], "error": f"oracle process {code}"}))
        print(pdf.relative_to(corpus), "ok" if code == 0 else code, flush=True)

    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(answer, sorted(corpus.rglob("*.pdf"))))


if __name__ == "__main__":
    main()
