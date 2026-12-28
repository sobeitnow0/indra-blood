"""Time of the Python package on the public benchmark files, beside pdfplumber.

  PDFBLOOD_BINARY=... PYTHONPATH=python .venv/bin/python python/tests/speed.py [--runs 5] [--files FOLDER]

Tables of every page, in a process that has both packages loaded. Imports are not counted for either; the time to import
ours is given apart. The programs that ours starts are part of its time.
"""

import argparse
import logging
import pathlib
import statistics
import subprocess
import sys
import time
import warnings

ROOT = pathlib.Path(__file__).resolve().parents[2]


def ours(path: pathlib.Path) -> None:
    import pdfblood

    with pdfblood.open(path) as pdf:
        for page in pdf.pages:
            page.extract_tables()


def theirs(path: pathlib.Path) -> None:
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            page.extract_tables()
            page.close()


def median(work, path: pathlib.Path, runs: int) -> float:
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        work(path)
        times.append(time.perf_counter() - start)
    return statistics.median(times) * 1000


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--only-ours", action="store_true")
    parser.add_argument("--files", type=pathlib.Path, default=ROOT / ".cache" / "benchmark" / "files")
    args = parser.parse_args()
    warnings.simplefilter("ignore")
    logging.disable(logging.CRITICAL)
    files = sorted(args.files.glob("*.pdf"))
    one = ROOT / "tests" / "cases" / "A3-invoice.pdf"

    load = [float(subprocess.run([sys.executable, "-c", "import time; s = time.perf_counter(); import pdfblood; print(time.perf_counter() - s)"], capture_output=True, text=True, check=True).stdout) for _ in range(21)]
    print(f"import pdfblood: {statistics.median(load) * 1000:.1f} ms")
    whole = []
    for _ in range(21):
        start = time.perf_counter()
        subprocess.run([sys.executable, "-c", f"import pdfblood; pdfblood.open({str(one)!r}).pages[0].extract_tables()"], check=True)
        whole.append(time.perf_counter() - start)
    print(f"a new Python that imports it and reads the tables of a one-page file: {statistics.median(whole) * 1000:.1f} ms")
    ours(one)
    print(f"tables of a one-page file: {median(ours, one, 101):.1f} ms")
    total = {"ours": 0.0, "theirs": 0.0}
    for path in files:
        a = median(ours, path, args.runs)
        total["ours"] += a
        if args.only_ours:
            print(f"{path.name:36} {a:8.1f} ms")
            continue
        b = median(theirs, path, 1)
        total["theirs"] += b
        print(f"{path.name:36} {a:8.1f} ms  pdfplumber {b:8.0f} ms  {b / a:5.0f} times", flush=True)
    print(f"all {len(files)} files: {total['ours']:.0f} ms" + ("" if args.only_ours else f", pdfplumber {total['theirs']:.0f} ms, {total['theirs'] / total['ours']:.0f} times"))


if __name__ == "__main__":
    main()
