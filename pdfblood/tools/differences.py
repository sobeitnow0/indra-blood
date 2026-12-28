"""Where the default behaviour differs from pdfplumber, and which rules make it differ.

For every page whose default text, words or tables differ from the cached pdfplumber answer, each
rule is switched off on its own (`--compat RULE`): the rules that change the output are the ones at
work. A seeded sample of the differing pages is written out, to be looked at against the page images.

  differences.py --corpus DIR --oracle DIR [--sample 60] [--seed 1] [--jobs 8]
"""

import argparse
import collections
import concurrent.futures
import json
import os
import pathlib
import random
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
RULES = (
    "scan-trailer offset-recovery stream-length untyped-page string-escapes odd-hex form-state page-origin box-order "
    "crop-box base14-widths missing-widths missing-font embedded-cmap char-spacing vertical-metrics symbol-encoding "
    "empty-glyph fake-bold direction gap baseline columns exact-gap layout-rows fill-F slanted-lines thin-rects "
    "invisible-shapes prose-tables open-border cmap4 quote-line cid-fallback winansi-bullet cmap-resync"
).split()
MODES = ("text", "words", "tables")
TOLERANCE = 0.01


def run(binary: str, mode: str, pdf: pathlib.Path, compat: str, pages: list[int] | None = None) -> dict[int, object]:
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
    sidecar = pathlib.Path(str(pdf) + ".password")
    if sidecar.exists():
        env["PDFBLOOD_PASSWORD"] = sidecar.read_text()
    args = [binary, mode, "--json"]
    if compat:
        args += ["--compat", compat]
    if pages:
        args += ["--pages", ",".join(map(str, pages))]
    try:
        p = subprocess.run([*args, str(pdf)], capture_output=True, timeout=120, env=env)
        data = json.loads(p.stdout)
    except (subprocess.TimeoutExpired, ValueError):
        return {}
    out = {}
    for page in data["pages"]:
        value = page.get(mode)
        if mode == "words" and value is not None:
            value = [[w["text"], w["x0"], w["x1"], w["top"], w["bottom"]] for w in value]
        out[page["page"]] = value
    return out


def same(mode: str, want, got) -> bool:
    if got is None:
        return False
    if mode != "words":
        return want == got
    return len(want) == len(got) and all(
        w[0] == g[0] and all(abs(a - b) <= TOLERANCE for a, b in zip(w[1:], g[1:])) for w, g in zip(want, got)
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default=str(ROOT / "pdfblood"))
    parser.add_argument("--corpus", default=str(ROOT / "corpus"))
    parser.add_argument("--oracle", default=str(ROOT / "build" / "oracle"))
    parser.add_argument("--sample", type=int, default=60)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--report", default=str(ROOT / "build" / "differences.json"))
    args = parser.parse_args()
    corpus = pathlib.Path(args.corpus)

    def examine(pdf: pathlib.Path) -> list[dict]:
        cache = pathlib.Path(args.oracle) / (str(pdf.relative_to(corpus)) + ".json")
        if not cache.exists():
            return []
        want = json.loads(cache.read_text())
        if "error" in want:
            return []
        found: dict[int, dict] = {}
        for mode in MODES:
            default = run(args.binary, mode, pdf, "")
            expected = {i + 1: p[mode]["ok"] for i, p in enumerate(want["pages"]) if "ok" in p[mode]}
            differing = [n for n, value in expected.items() if not same(mode, value, default.get(n))]
            # pages that differ even with every rule off are behind, not different by a rule
            if not differing:
                continue
            compat = run(args.binary, mode, pdf, "pdfplumber", differing)
            differing = [n for n in differing if compat.get(n) != default.get(n)]
            if not differing:
                continue
            involved = collections.defaultdict(set)
            for rule in RULES:
                without = run(args.binary, mode, pdf, rule, differing)
                for n in differing:
                    if without.get(n) != default.get(n):
                        involved[n].add(rule)
            for n in differing:
                entry = found.setdefault(n, {"file": str(pdf.relative_to(corpus)), "page": n, "modes": [], "rules": set()})
                entry["modes"].append(mode)
                entry["rules"] |= involved[n]
        return [{**e, "rules": sorted(e["rules"])} for e in found.values()]

    pdfs = sorted(corpus.rglob("*.pdf"))
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        pages = [entry for entries in pool.map(examine, pdfs) for entry in entries]

    rules = collections.Counter(r for p in pages for r in p["rules"])
    print(f"{len(pages)} pages differ by default")
    for rule, count in rules.most_common():
        print(f"  {rule}: {count}")
    together = sum(1 for p in pages if not p["rules"])
    print(f"  only several rules together: {together}")
    sample = random.Random(args.seed).sample(pages, min(args.sample, len(pages)))
    pathlib.Path(args.report).write_text(json.dumps({"pages": pages, "sample": sample}, indent=1) + "\n")


if __name__ == "__main__":
    main()
