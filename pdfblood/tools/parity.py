"""Compares pdfblood with the cached oracle answers, page by page.

  parity.py                 full report (writes reports/parity.json and reports/parity.md)
  parity.py --only NAME     one file, with the first difference of each mode

By default pdfblood runs with `--compat pdfplumber`.
"""

import argparse
import collections
import concurrent.futures
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODES = {
    "chars": ["chars", "--json"],
    "text": ["text", "--json"],
    "words": ["words", "--json"],
    "tables": ["tables", "--json"],
    "tables_text": ["tables", "--strategy", "text", "--json"],
}
TOLERANCE = 0.01
CHAR_FIELDS = ("text", "x0", "x1", "top", "bottom", "upright", "size")


def run(binary: str, args: list[str], pdf: pathlib.Path, compat: str) -> dict:
    sidecar = pathlib.Path(str(pdf) + ".password")
    env = dict(os.environ)
    env.pop("PDFBLOOD_PASSWORD", None)
    if sidecar.exists():
        env["PDFBLOOD_PASSWORD"] = sidecar.read_text()
    try:
        extra = ["--compat", compat] if compat else []
        proc = subprocess.run([binary, *args, *extra, str(pdf)], capture_output=True, timeout=120, env=env)
    except subprocess.TimeoutExpired:
        return {"failure": "timeout", "pages": []}
    stderr = proc.stderr.decode("utf-8", "replace").strip()
    if proc.returncode not in (0, 6):
        return {"failure": f"exit {proc.returncode}: {stderr[:200]}", "pages": []}
    try:
        data = json.loads(proc.stdout)
    except ValueError as e:
        return {"failure": f"bad JSON ({e})", "pages": []}
    data["stderr"] = stderr
    return data


def key_of(mode: str) -> str:
    return "tables" if mode.startswith("tables") else mode


def same_words(want: list, got: list) -> bool:
    if len(want) != len(got):
        return False
    for w, g in zip(want, got):
        if w[0] != g["text"]:
            return False
        if any(abs(a - b) > TOLERANCE for a, b in zip(w[1:], (g["x0"], g["x1"], g["top"], g["bottom"]))):
            return False
    return True


def matches(mode: str, want, page: dict) -> bool:
    key = key_of(mode)
    if key not in page:
        return False
    if mode == "words":
        return same_words(want, page[key])
    if mode == "chars":
        # characters are compared exactly: every bit of every coordinate
        return want == [[c[f] for f in CHAR_FIELDS] for c in page[key]]
    return page[key] == want


def describe(mode: str, want, page: dict) -> str:
    key = key_of(mode)
    got = page.get(key)
    if got is None:
        return f"no {key}: {page.get('error')}"
    if mode == "text":
        i = next((i for i, (a, b) in enumerate(zip(want, got)) if a != b), min(len(want), len(got)))
        return f"at char {i} of {len(want)}/{len(got)}:\n  want {want[max(0, i - 30):i + 50]!r}\n  got  {got[max(0, i - 30):i + 50]!r}"
    if mode in ("words", "chars"):
        for i, (w, g) in enumerate(zip(want, got)):
            values = [g[f] for f in CHAR_FIELDS] if mode == "chars" else list(g.values())
            if not (w == values if mode == "chars" else same_words([w], [g])):
                return f"{mode[:-1]} {i} of {len(want)}/{len(got)}:\n  want {w}\n  got  {values}"
        return f"count {len(want)} vs {len(got)}"
    if len(want) != len(got):
        return f"{len(want)} tables vs {len(got)}; shapes {[len(t) for t in want]} vs {[len(t) for t in got]}"
    for t, (a, b) in enumerate(zip(want, got)):
        if a != b:
            if len(a) != len(b):
                return f"table {t}: {len(a)} rows vs {len(b)}"
            for r, (x, y) in enumerate(zip(a, b)):
                if x != y:
                    return f"table {t} row {r}:\n  want {x}\n  got  {y}"
    return "equal?"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default=str(ROOT / "pdfblood"))
    parser.add_argument("--corpus", default=str(ROOT / "corpus"))
    parser.add_argument("--oracle", default=str(ROOT / "build" / "oracle"))
    parser.add_argument("--only")
    parser.add_argument("--compat", default="pdfplumber", help="value of --compat; empty runs the default behaviour")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--expect", help="fail on a crash, an unexpected error or fewer matching pages than this file records")
    parser.add_argument("--report", default=str(ROOT / "reports"))
    args = parser.parse_args()

    corpus = pathlib.Path(args.corpus)
    content, content_ok = collections.Counter(), collections.Counter()
    empty, empty_ok = collections.Counter(), collections.Counter()
    added = collections.defaultdict(list)
    extra_pages = set()
    differing = collections.defaultdict(lambda: collections.defaultdict(list))
    unreadable = []
    crashes = []
    flagged = set()
    flagged_empty = set()
    pdfs = [p for p in sorted(corpus.rglob("*.pdf")) if not args.only or args.only in str(p.relative_to(corpus))]
    pool = concurrent.futures.ThreadPoolExecutor(args.jobs)

    def ours(pdf: pathlib.Path) -> dict:
        return {mode: run(args.binary, argv, pdf, args.compat) for mode, argv in MODES.items()}

    for pdf, outputs in zip(pdfs, pool.map(ours, pdfs)):
        name = str(pdf.relative_to(corpus))
        cache = pathlib.Path(args.oracle) / (name + ".json")
        if not cache.exists():
            sys.exit(f"missing oracle answers for {name}: run tools/oracle.py")
        want = json.loads(cache.read_text())
        for mode, out in outputs.items():
            failure = out.get("failure", "")
            if failure and not failure.startswith(("exit 2:", "exit 3:", "exit 4:", "exit 5:")):
                crashes.append((name, mode, failure.split("\n")[0]))
        if "error" in want:
            unreadable.append((name, f"oracle: {want['error']}; ours: {outputs['text'].get('failure') or str(len(outputs['text']['pages'])) + ' pages'}"))
            continue
        for mode, out in outputs.items():
            pages = out["pages"]
            for i, oracle_page in enumerate(want["pages"]):
                if "error" in oracle_page[mode]:
                    unreadable.append((name, f"page {i + 1} {mode}: oracle {oracle_page[mode]['error']}"))
                    continue
                answer = oracle_page[mode]["ok"]
                page = pages[i] if i < len(pages) else {"error": out.get("failure", "missing page")}
                has_content = bool(answer)
                if "error" in page and i < len(pages):
                    # an error on a page where the oracle got content is a fault of ours; where it
                    # got nothing, we are only saying why the page is empty
                    (flagged if has_content else flagged_empty).add(f"{name} page {i + 1}: {page['error']['code']}")
                ok = matches(mode, answer, page)
                if has_content:
                    content[mode] += 1
                    content_ok[mode] += ok
                else:
                    empty[mode] += 1
                    empty_ok[mode] += ok
                    if not ok and page.get(key_of(mode)):
                        added[mode].append(f"{name} page {i + 1}")
                if not ok:
                    differing[name][mode].append(i + 1)
                    if args.only and differing[name][mode][0] == i + 1:
                        print(f"--- {name} [{mode}] page {i + 1}: {describe(mode, answer, page)}")
                        if out.get("failure") or out.get("stderr"):
                            print("    stderr:", out.get("failure") or out.get("stderr")[:300])
            for page in pages[len(want["pages"]) :]:
                extra_pages.add(f"{name} page {page['page']}")
                if page.get(key_of(mode)):
                    added[mode].append(f"{name} page {page['page']} (not in the oracle)")

    lines = ["# Parity against pdfplumber 0.11.11", ""]
    lines.append("| mode | pages with content, identical | empty on both sides | pages where we add content |")
    lines.append("|---|---|---|---|")
    for mode in MODES:
        rate = 100 * content_ok[mode] / content[mode] if content[mode] else 0
        lines.append(f"| {mode} | {content_ok[mode]}/{content[mode]} ({rate:.1f}%) | {empty_ok[mode]}/{empty[mode]} | {len(added[mode])} |")
    lines += ["", "`chars` is compared exactly (every bit of x0, x1, top, bottom, size); `words` within 0.01 pt; the rest exactly."]
    lines += ["", "## Pages where we add content", ""]
    lines += [f"- {mode}: {', '.join(pages[:8])}{' …' if len(pages) > 8 else ''}" for mode, pages in added.items() if pages] or ["- none"]
    lines += ["", "## Pages the oracle does not have (we return them, empty or not)", ""]
    lines += [f"- {p}" for p in sorted(extra_pages)] or ["- none"]
    lines += ["", "## Pages with content for the oracle that we report an error on", ""]
    lines += [f"- {f}" for f in sorted(flagged)] or ["- none"]
    lines += ["", "## Pages the oracle returns empty without a word, for which we give the reason", ""]
    lines += [f"- {f}" for f in sorted(flagged_empty)] or ["- none"]
    lines += ["", "## Differing files", ""]
    for name, modes in sorted(differing.items()):
        parts = "; ".join(f"{m}: {p if len(p) <= 8 else str(len(p)) + ' pages'}" for m, p in modes.items())
        lines.append(f"- {name} — {parts}")
    lines += ["", "## Crashes, hangs and bad output", ""]
    lines += [f"- {n} [{m}] {f}" for n, m, f in crashes] or ["- none"]
    lines += ["", "## Unreadable by the oracle (not counted)", ""]
    lines += [f"- {n} — {why}" for n, why in unreadable]
    text = "\n".join(lines) + "\n"
    print(text)
    if not args.only:
        out = pathlib.Path(args.report)
        out.mkdir(exist_ok=True)
        (out / "parity.md").write_text(text)
        (out / "parity.json").write_text(json.dumps({"content_matched": content_ok, "content": content, "empty_matched": empty_ok, "empty": empty, "added": {m: len(v) for m, v in added.items()}, "crashes": len(crashes)}, indent=2) + "\n")

    if args.expect:
        expected = json.loads(pathlib.Path(args.expect).read_text())
        short = [f"{m}: {content_ok[m]} < {n}" for m, n in expected.items() if content_ok[m] < n]
        if short or crashes:
            sys.exit(f"parity check failed: {', '.join(short)} crashes={len(crashes)}")


if __name__ == "__main__":
    main()
