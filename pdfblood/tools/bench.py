"""Times pdfblood against pdfplumber (and pdftotext, for text) per corpus file.

Every measurement is a whole process: start, open, extract every page, write the result, exit.
Wall time is taken around the process; peak RSS comes from /usr/bin/time. The tools' runs are
interleaved. Files the oracle cannot read, and encrypted ones, are left out.

  bench.py [--runs 5] [--modes text words tables]
"""

import argparse
import json
import os
import pathlib
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent

# What a caller of the oracle library would run, importing only what it needs.
ORACLE = """
import json, logging, sys
import pdfplumber
logging.disable(logging.CRITICAL)
mode, path = sys.argv[1], sys.argv[2]
out = []
with pdfplumber.open(path) as pdf:
    for page in pdf.pages:
        if mode == "text":
            out.append(page.extract_text())
        elif mode == "words":
            out.append([{k: w[k] for k in ("text", "x0", "x1", "top", "bottom")} for w in page.extract_words()])
        else:
            out.append(page.extract_tables())
        page.close()
json.dump({"pages": out}, sys.stdout)
"""


# The same work inside a process that already has pdfplumber loaded: what a program using the library pays per file.
WARM = """
import json, logging, sys, time
import pdfplumber
logging.disable(logging.CRITICAL)
for line in sys.stdin:
    mode, path = json.loads(line)
    start = time.perf_counter()
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            if mode == "text":
                page.extract_text()
            elif mode == "words":
                page.extract_words()
            else:
                page.extract_tables()
            page.close()
    print(time.perf_counter() - start, flush=True)
"""


def warm_run(worker: subprocess.Popen, mode: str, path: str) -> float:
    worker.stdin.write(json.dumps([mode, path]) + "\n")
    worker.stdin.flush()
    return float(worker.stdout.readline())


def measure(argv: list[str], log: str) -> tuple[float, int, int]:
    """Seconds, peak RSS in KiB, exit status."""
    # No `timeout=`: with one, Python polls for the child and rounds times up to 50 ms steps.
    start = time.monotonic()
    code = subprocess.run(["/usr/bin/time", "-q", "-f", "%M", "-o", log, *argv], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    seconds = time.monotonic() - start
    return seconds, int(pathlib.Path(log).read_text().split()[-1]), code


def quartiles(values: list[float]) -> str:
    q = statistics.quantiles(values, n=4) if len(values) > 1 else [values[0]] * 3
    return f"median {statistics.median(values):.1f} (quartiles {q[0]:.1f}–{q[2]:.1f}, min {min(values):.1f}, max {max(values):.1f})"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default=str(ROOT / "pdfblood"))
    parser.add_argument("--corpus", default=str(ROOT / "corpus"))
    parser.add_argument("--oracle", default=str(ROOT / "build" / "oracle"))
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--modes", nargs="+", default=["text", "words", "tables"])
    parser.add_argument("--report", default=str(ROOT / "reports"))
    args = parser.parse_args()

    corpus = pathlib.Path(args.corpus)
    files = []
    for pdf in sorted(corpus.rglob("*.pdf")):
        cache = pathlib.Path(args.oracle) / (str(pdf.relative_to(corpus)) + ".json")
        want = json.loads(cache.read_text())
        if "error" not in want and want["pages"] and all("ok" in p["text"] for p in want["pages"]):
            # A file we refuse (encrypted, say) would only time the error path, in our favour.
            info = subprocess.run([args.binary, "info", str(pdf)], capture_output=True)
            if info.returncode in (0, 6) and not json.loads(info.stdout)["encrypted"]:
                files.append((str(pdf.relative_to(corpus)), pdf, len(want["pages"])))

    pdftotext = shutil.which("pdftotext")
    results = {}
    with tempfile.NamedTemporaryFile(dir=ROOT / "build") as log, tempfile.NamedTemporaryFile("w", dir=ROOT / "build", suffix=".py") as script:
        script.write(ORACLE)
        script.flush()
        worker = subprocess.Popen([sys.executable, "-I", "-c", WARM], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        for mode in args.modes:
            rows = []
            for name, pdf, pages in files:
                tools = {
                    "pdfblood": [args.binary, mode, "--json", str(pdf)],
                    "pdfplumber": [sys.executable, "-I", script.name, mode, str(pdf)],
                }
                if mode == "text" and pdftotext:
                    tools["pdftotext"] = [pdftotext, str(pdf), "-"]
                samples = {t: [] for t in tools}
                warm = []
                warm_run(worker, mode, str(pdf))  # first use loads what the file needs (CMaps, font metrics)
                for _ in range(args.runs):
                    for tool, argv in tools.items():
                        samples[tool].append(measure(argv, log.name))
                    warm.append(warm_run(worker, mode, str(pdf)))
                row = {"file": name, "pages": pages, "warm": statistics.median(warm)}
                for tool, s in samples.items():
                    row[tool] = {
                        "seconds": statistics.median(x[0] for x in s),
                        "spread": max(x[0] for x in s) - min(x[0] for x in s),
                        "rss_kb": max(x[1] for x in s),
                        "exit": s[0][2],
                    }
                rows.append(row)
                print(mode, name, {t: f"{row[t]['seconds'] * 1000:.1f} ms" for t in tools}, f"warm {row['warm'] * 1000:.1f} ms", flush=True)
            results[mode] = rows
        worker.stdin.close()
        worker.wait()

    lines = [f"# Speed and peak memory ({args.runs} runs per file, medians; {len(files)} files, {sum(f[2] for f in files)} pages)", ""]
    for mode, rows in results.items():
        others = [t for t in ("pdfplumber", "pdftotext") if t in rows[0]]
        lines += [f"## {mode}", ""]
        ratios = [r["warm"] / r["pdfblood"]["seconds"] for r in rows]
        small = [r for r in rows if r["warm"] < 0.1]
        ours_total = sum(r["pdfblood"]["seconds"] for r in rows)
        warm_total = sum(r["warm"] for r in rows)
        lines += [
            "### Against pdfplumber as a library in a warm process (no start-up or import counted for it)",
            "",
            f"- speed-up: {quartiles(ratios)}",
            f"- by total time over all files: {warm_total:.2f} s against {ours_total:.2f} s, {warm_total / ours_total:.0f}x",
            f"- files under 100 ms warm ({len(small)}): median {statistics.median(r['warm'] / r['pdfblood']['seconds'] for r in small):.1f}x",
            f"- files where our whole process is slower than the warm library: {sum(r['pdfblood']['seconds'] > r['warm'] for r in rows)}",
            "",
            "### Whole process against whole process",
            "",
        ]
        for other in others:
            speed = [r[other]["seconds"] / r["pdfblood"]["seconds"] for r in rows]
            memory = [r[other]["rss_kb"] / r["pdfblood"]["rss_kb"] for r in rows]
            slower = [f"{r['file']} ({r['pdfblood']['seconds'] / r[other]['seconds']:.1f}x)" for r in rows if r["pdfblood"]["seconds"] > r[other]["seconds"]]
            lines.append(f"- speed-up over {other}: {quartiles(speed)}")
            lines.append(f"- memory: {other} peak / ours: {quartiles(memory)}")
            lines.append(f"- files where we are slower than {other}: {', '.join(slower) or 'none'}")
        for tool in ["pdfblood", *others]:
            total = sum(r[tool]["seconds"] for r in rows)
            worst = max(rows, key=lambda r: r[tool]["seconds"])
            big = max(rows, key=lambda r: r[tool]["rss_kb"])
            lines.append(
                f"- {tool}: all files {total:.2f} s; slowest {worst[tool]['seconds']:.3f} s ({worst['file']}); "
                f"peak RSS median {statistics.median(r[tool]['rss_kb'] for r in rows) / 1024:.1f} MB, max {big[tool]['rss_kb'] / 1024:.1f} MB ({big['file']}); "
                f"run-to-run spread median {statistics.median(r[tool]['spread'] for r in rows) * 1000:.1f} ms"
            )
        lines.append("")
    text = "\n".join(lines)
    print(text)
    out = pathlib.Path(args.report)
    out.mkdir(exist_ok=True)
    (out / "bench.md").write_text(text)
    (out / "bench.json").write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
