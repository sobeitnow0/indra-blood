"""Runs the examples of README.md and compares what they print with what the README shows.

An example is a ```console block: lines that start with `$ ` are run in a shell, in a directory with the public
files of benchmark/files.txt, and the lines under them are what must come out, messages included, as a terminal shows
them. `[...]` stands for lines left out. A ```python block is run too, and the ```text block after it is what it prints.

  readme_test.py [--binary ./pdfblood]
"""

import argparse
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
FILES = ROOT / ".cache" / "benchmark" / "files"


def matches(shown: str, printed: str) -> bool:
    parts = [re.escape(part) for part in re.split(r"^\[\.\.\.\]\n", shown, flags=re.M)]
    return re.fullmatch(r"(?:.*\n)*?".join(parts), printed) is not None


def self_test() -> None:
    assert matches("a\nb\n", "a\nb\n") and not matches("a\n", "a\nb\n") and not matches("a.c\n", "abc\n")
    assert matches("[...]\nb\n[...]\n", "a\nb\nc\nd\n") and not matches("[...]\nb\nd\n[...]\n", "a\nb\nc\nd\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=pathlib.Path, default=ROOT / "pdfblood")
    args = parser.parse_args()
    self_test()
    if not FILES.is_dir():
        sys.exit("run python3 benchmark/files.py first")

    text = (ROOT / "README.md").read_text()
    blocks = re.findall(r"^```console\n(.*?)^```$", text, flags=re.S | re.M)
    scripts = re.findall(r"^```python\n(.*?)^```\n\n```text\n(.*?)^```$", text, flags=re.S | re.M)
    assert blocks and scripts and len(scripts) == text.count("```python\n"), "README.md has no examples, or one without its output"
    count, wrong = 0, []
    with tempfile.TemporaryDirectory() as place:
        home = pathlib.Path(place)
        shutil.copytree(FILES, home / "files")
        (home / "bin").mkdir()
        (home / "bin" / "pdfblood").symlink_to(args.binary.resolve())
        environment = {**os.environ, "PATH": f"{home / 'bin'}:{os.environ['PATH']}"}
        environment.pop("PDFBLOOD_COMMAND", None)
        environment |= {"PDFBLOOD_BINARY": str(args.binary.resolve()), "PYTHONPATH": str(ROOT / "python"), "PYTHONDONTWRITEBYTECODE": "1"}

        def check(command: str | list[str], shown: str) -> None:
            nonlocal count
            shell = isinstance(command, str)
            run = subprocess.run(command, shell=shell, cwd=home / "files", env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            count += 1
            printed = run.stdout.decode()
            if run.returncode != 0 or not matches(shown, printed):
                wrong.append(f"$ {command if shell else command[-1]}\nstatus {run.returncode}, prints:\n{printed[:2000]}")

        for block in blocks:
            for command, shown in re.findall(r"^\$ (.*)\n((?:(?!\$ ).*\n)*)", block, flags=re.M):
                check(command, shown)
        for script, shown in scripts:
            check([sys.executable, "-c", script], shown)
    if wrong:
        sys.exit("README.md shows something else than the program prints:\n" + "\n".join(wrong))
    print(f"README: {count} examples print what it shows")


if __name__ == "__main__":
    main()
