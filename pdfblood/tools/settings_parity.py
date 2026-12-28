"""Compares non-default settings and crops with pdfplumber, on the first pages of every file.

The oracle answers are cached in build/settings-oracle/.

  settings_parity.py [--corpus DIR] [--only NAME] [--cases PREFIX]
"""

import argparse
import collections
import hashlib
import json
import logging
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = 3
TOLERANCE = 0.01

# Each case: a name, a command, the settings under pdfplumber's names, and a crop given as
# fractions of the page box (or none).
TABLES = [
    ("lines_strict", {"vertical_strategy": "lines_strict", "horizontal_strategy": "lines_strict"}),
    ("v-text", {"vertical_strategy": "text"}),
    ("h-text", {"horizontal_strategy": "text"}),
    ("explicit", {"vertical_strategy": "explicit", "horizontal_strategy": "explicit", "explicit_vertical_lines": [50, 180, 300, 450, 560], "explicit_horizontal_lines": [60, 200, 340, 500, 700]}),
    ("explicit+lines", {"explicit_vertical_lines": [40, 306], "explicit_horizontal_lines": [100]}),
    ("snap0-join0", {"snap_tolerance": 0, "join_tolerance": 0}),
    ("snap8-x1", {"snap_tolerance": 8, "snap_x_tolerance": 1}),
    ("join10", {"join_tolerance": 10, "join_y_tolerance": 2}),
    ("short-edges", {"edge_min_length": 20, "edge_min_length_prefilter": 0}),
    ("cross", {"intersection_tolerance": 8, "intersection_x_tolerance": 1}),
    ("cross0", {"intersection_tolerance": 0}),
    ("min-words", {"vertical_strategy": "text", "horizontal_strategy": "text", "min_words_vertical": 6, "min_words_horizontal": 3}),
    ("cell-tolerance", {"text_x_tolerance": 1, "text_y_tolerance": 1}),
    ("cell-flags", {"text_keep_blank_chars": True, "text_use_text_flow": True}),
    ("cell-layout", {"text_layout": True}),
]
WORDS = [
    ("tight", {"x_tolerance": 1, "y_tolerance": 1}),
    ("loose", {"x_tolerance": 10, "y_tolerance": 8}),
    ("ratio", {"x_tolerance_ratio": 0.15}),
    ("blanks", {"keep_blank_chars": True}),
    ("flow", {"use_text_flow": True}),
    ("punctuation", {"split_at_punctuation": True}),
    ("punct-list", {"split_at_punctuation": "-:/", "expand_ligatures": False}),
]
TEXT = [
    ("tolerances", {"x_tolerance": 1.5, "y_tolerance": 7}),
    ("flow-blanks", {"use_text_flow": True, "keep_blank_chars": True}),
    ("layout", {"layout": True}),
    ("layout-dense", {"layout": True, "x_density": 4, "y_density": 8}),
]
CROPS = [("top-left", (0, 0, 0.5, 0.5)), ("middle", (0.21, 0.27, 0.79, 0.73)), ("band", (0, 0.4, 1, 0.45))]

CASES = (
    [(f"tables:{n}", "tables", s, None) for n, s in TABLES]
    + [(f"words:{n}", "words", s, None) for n, s in WORDS]
    + [(f"text:{n}", "text", s, None) for n, s in TEXT]
    + [(f"{c}:crop-{n}", c, {}, box) for n, box in CROPS for c in ("text", "words", "tables")]
    + [("text:crop-layout", "text", {"layout": True}, (0.1, 0.1, 0.9, 0.9))]
)


def oracle(path: str) -> dict:
    import pdfplumber

    logging.disable(logging.CRITICAL)
    sidecar = pathlib.Path(path + ".password")
    password = sidecar.read_text() if sidecar.exists() else ""

    def attempt(f):
        try:
            return {"ok": f()}
        except BaseException as e:
            return {"error": type(e).__name__}

    def extract(page, command, settings):
        if command == "tables":
            return page.extract_tables(dict(settings))
        if command == "text":
            return page.extract_text(**settings)
        return [[w["text"], w["x0"], w["x1"], w["top"], w["bottom"]] for w in page.extract_words(**settings)]

    pages = []
    try:
        with pdfplumber.open(path, password=password) as pdf:
            for page in pdf.pages[:PAGES]:
                cases = {}
                for name, command, settings, crop in CASES:
                    target, box = page, None
                    if crop:
                        x0, top, x1, bottom = page.bbox
                        w, h = x1 - x0, bottom - top
                        box = [x0 + crop[0] * w, top + crop[1] * h, x0 + crop[2] * w, top + crop[3] * h]
                        # a full-width fraction must not leave the page by rounding
                        box = [max(box[0], x0), max(box[1], top), min(box[2], x1), min(box[3], bottom)]

                    def run():
                        return extract(page.crop(tuple(box)) if box else page, command, settings)

                    cases[name] = {"box": box, **attempt(run)}
                pages.append(cases)
                page.close()
    except BaseException as e:
        return {"error": type(e).__name__, "pages": []}
    return {"pages": pages}


def flags(settings: dict) -> list[str]:
    out = []
    for name, value in settings.items():
        if isinstance(value, bool):
            text = "true" if value else "false"
        elif isinstance(value, list):
            text = ",".join(map(str, value))
        else:
            text = str(value)
        out += ["--set", f"{name}={text}"]
    return out


def run(binary: str, pdf: pathlib.Path, command: str, settings: dict, box, pages: str) -> dict:
    import os

    env = dict(os.environ)
    env.pop("PDFBLOOD_PASSWORD", None)
    sidecar = pathlib.Path(str(pdf) + ".password")
    if sidecar.exists():
        env["PDFBLOOD_PASSWORD"] = sidecar.read_text()
    argv = [binary, command, "--json", "--compat", "pdfplumber", "--pages", pages, *flags(settings)]
    if box:
        argv += ["--crop", ",".join(repr(float(v)) for v in box)]
    try:
        proc = subprocess.run([*argv, str(pdf)], capture_output=True, timeout=120, env=env)
    except subprocess.TimeoutExpired:
        return {"failure": "timeout"}
    if proc.returncode not in (0, 6):
        return {"failure": f"exit {proc.returncode}: {proc.stderr.decode(errors='replace')[:200]}"}
    return json.loads(proc.stdout)


def same(command: str, want, page: dict) -> bool:
    if command not in page:
        return False
    got = page[command]
    if command != "words":
        return got == want
    if len(got) != len(want):
        return False
    return all(
        w[0] == g["text"] and all(abs(a - b) <= TOLERANCE for a, b in zip(w[1:], (g["x0"], g["x1"], g["top"], g["bottom"])))
        for w, g in zip(want, got)
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default=str(ROOT / "pdfblood"))
    parser.add_argument("--corpus", default=str(ROOT / "corpus"))
    parser.add_argument("--cache", default=str(ROOT / "build" / "settings-oracle"))
    parser.add_argument("--only")
    parser.add_argument("--cases", default="", help="only the cases whose name contains this")
    parser.add_argument("--report", default=str(ROOT / "reports" / "settings.md"))
    parser.add_argument("--one", nargs=2, metavar=("FILE", "OUT"))
    args = parser.parse_args()
    if args.one:
        pathlib.Path(args.one[1]).write_text(json.dumps(oracle(args.one[0])))
        return

    corpus = pathlib.Path(args.corpus)
    cache = pathlib.Path(args.cache)
    cache.mkdir(parents=True, exist_ok=True)
    version = hashlib.sha256(json.dumps([CASES, PAGES]).encode()).hexdigest()[:12]
    total, good = collections.Counter(), collections.Counter()
    differing = collections.defaultdict(list)
    for pdf in sorted(corpus.rglob("*.pdf")):
        name = str(pdf.relative_to(corpus))
        if args.only and args.only not in name:
            continue
        digest = hashlib.sha256(pdf.read_bytes()).hexdigest()[:12]
        out = cache / f"{digest}-{version}.json"
        if not out.exists():
            try:
                subprocess.run([sys.executable, "-I", __file__, "--one", str(pdf), str(out)], timeout=600, check=True, capture_output=True)
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as e:
                out.write_text(json.dumps({"error": type(e).__name__, "pages": []}))
            print("oracle", name, flush=True)
        want = json.loads(out.read_text())
        if not want["pages"]:
            continue
        pages = ",".join(str(i + 1) for i in range(len(want["pages"])))
        for case, command, settings, crop in CASES:
            if args.cases not in case:
                continue
            answers = [p[case] for p in want["pages"]]
            if crop:
                got = []
                for i, answer in enumerate(answers):
                    result = run(args.binary, pdf, command, settings, answer["box"], str(i + 1))
                    got.append(result["pages"][0] if result.get("pages") else {"error": result.get("failure")})
            else:
                result = run(args.binary, pdf, command, settings, None, pages)
                got = result.get("pages") or [{"error": result.get("failure")}] * len(answers)
            for i, answer in enumerate(answers):
                if "ok" not in answer:
                    continue
                total[case] += 1
                page = got[i] if i < len(got) else {}
                if same(command, answer["ok"], page):
                    good[case] += 1
                else:
                    differing[case].append(f"{name} p{i + 1}")
                    if args.only:
                        print(f"--- {case} {name} p{i + 1}\n  want {str(answer['ok'])[:400]}\n  got  {str(page)[:400]}")

    lines = ["# Non-default settings and crops against pdfplumber", ""]
    lines.append(f"{sum(good.values())}/{sum(total.values())} page results identical, over {len(total)} cases on up to {PAGES} pages per file.")
    lines += ["", "| case | identical |", "|---|---|"]
    lines += [f"| {case} | {good[case]}/{total[case]} |" for case, *_ in CASES if total[case]]
    lines += ["", "## Differences", ""]
    lines += [f"- {case}: {len(files)} — {', '.join(files[:6])}{' …' if len(files) > 6 else ''}" for case, files in differing.items()] or ["- none"]
    text = "\n".join(lines) + "\n"
    print(text)
    if not args.only and not args.cases:
        pathlib.Path(args.report).write_text(text)
    sys.exit(1 if differing else 0)


if __name__ == "__main__":
    main()
