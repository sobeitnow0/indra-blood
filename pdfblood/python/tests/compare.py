"""Compares what the Python package gives with what the command prints, on every PDF of some folders.

  PDFBLOOD_BINARY=./pdfblood PYTHONPATH=python python3 python/tests/compare.py [--part 1/4] FOLDER...

Text, words and tables of every page, asked for page by page and side by side as a program would, have to be the same as
those of `pdfblood COMMAND --json FILE`; so do the pages that go on with a table of the page before, the pages that
are reported as damaged, and the files that cannot be opened.
The functions that make files have to give the same bytes as the command, and to refuse what it refuses: every file is turned,
taken apart and put together again, and its pictures and form fields are read.
"""

import argparse
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import warnings

import pdfblood


def command(what: str, path: pathlib.Path) -> "tuple[dict, int]":
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
    run = subprocess.run([pdfblood.find_program(), what, "--json", str(path)], capture_output=True, env=env)
    return (json.loads(run.stdout) if run.stdout else {}), run.returncode


def get(call):
    try:
        return call()
    except pdfblood.PdfbloodError as error:
        return f"error {error.code}"


def differences(path: pathlib.Path) -> "tuple[int, list[str]]":
    want = {what: command(what, path) for what in ("text", "words", "tables")}
    try:
        pdf = pdfblood.open(path)
    except pdfblood.PdfbloodError as error:
        refused = all(status in (4, 5) for _, status in want.values())
        return 0, [] if refused else [f"open: {error}"]
    wrong = []
    with pdf:
        pages = {what: value.get("pages", []) for what, (value, _) in want.items()}
        if any(len(p) != len(pdf.pages) for p in pages.values()):
            return 0, ["the number of pages differs"]
        for n, page in enumerate(pdf.pages):
            for what, call in (("text", page.extract_text), ("words", page.extract_words), ("tables", page.extract_tables)):
                one = pages[what][n]
                expected = one[what] if what in one else f"error {one['error']['code']}"
                if get(call) != expected:
                    wrong.append(f"page {n + 1}: {what} differs")
            if get(lambda: page.continues_page) != pages["tables"][n].get("continues_page"):
                wrong.append(f"page {n + 1}: continues_page differs")
        broken = {f"page {p['page']}: {p['error']['message']}" for list_ in pages.values() for p in list_ if "error" in p and len(p) > 2}
        said = {m.text for m in pdf.messages if m.kind == "error"}
        if not broken <= said:
            wrong.append(f"not reported: {sorted(broken - said)[:3]}")
        if any(status == 6 for _, status in want.values()) and not said:
            wrong.append("the command ends with status 6 and nothing was said")
        return len(pdf.pages), wrong


def made(path: pathlib.Path) -> "list[str]":
    """What differs between the functions that make files and their commands."""
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}

    def run(*arguments: str) -> "tuple[bytes, int]":
        one = subprocess.run([pdfblood.find_program(), *arguments], capture_output=True, env=env)
        return one.stdout, one.returncode

    def same(what: str, call, want: "tuple[bytes, int]") -> None:
        out, status = want
        try:
            got = call()
        except pdfblood.PdfbloodError as error:
            if status == 0 or (status == 6 and out):
                wrong.append(f"{what}: {error}")
            return
        if status not in (0, 6) or got != out:
            wrong.append(f"{what} differs")

    wrong: "list[str]" = []
    name = str(path)
    same("rotate", lambda: pdfblood.rotate(path, 90), run("rotate", name, "--by", "90", "-o", "-"))
    same("select_pages", lambda: pdfblood.select_pages(path.read_bytes(), keep=1), run("pages", name, "--keep", "1", "-o", "-"))
    same("merge", lambda: pdfblood.merge([path, (path, 1)]), run("merge", name, name, "--pages", "1", "-o", "-"))
    fields = run("form", name, "--json")
    same("read_form", lambda: json.dumps(pdfblood.read_form(path)).encode(), (json.dumps(json.loads(fields[0])).encode() if fields[0] else b"", fields[1]))
    with tempfile.TemporaryDirectory() as folder:
        printed = run("images", name, "-o", folder, "--json")
        want = [i["path"] and pathlib.Path(i["path"]).read_bytes() for i in json.loads(printed[0])["images"]] if printed[0] else []
        same("extract_images", lambda: repr([i["data"] for i in pdfblood.extract_images(path)]).encode(), (repr(want).encode() if printed[0] else b"", printed[1]))
    return wrong


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--part", default="1/1")
    parser.add_argument("folders", nargs="+", type=pathlib.Path)
    args = parser.parse_args()
    warnings.simplefilter("ignore")
    part, parts = map(int, args.part.split("/"))
    files = sorted(p for folder in args.folders for p in folder.rglob("*.pdf") if p.is_file())[part - 1 :: parts]
    pages = bad = opened = 0
    for path in files:
        count, wrong = differences(path)
        wrong += made(path)
        pages += count
        opened += count > 0
        bad += bool(wrong)
        for line in wrong[:5]:
            print(f"{path}: {line}")
    print(f"{len(files)} files, {opened} of them opened, {pages} pages; {bad} files differ")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
