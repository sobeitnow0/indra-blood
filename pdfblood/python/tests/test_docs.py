"""Runs every example of docs/python.md, compares what it prints, and checks its types when mypy is there.

  PDFBLOOD_BINARY=./pdfblood PYTHONPATH=python python3 python/tests/test_docs.py [--show]

An example is a ```python block; the ```text block after it is what it must print. They run in a folder with the
public files of the benchmark (python3 benchmark/files.py fetches them). `--show` prints what each one gives.
"""

import importlib.util
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
FILES = ROOT / ".cache" / "benchmark" / "files"
BLOCK = re.compile(r"^```python\n(.*?)^```\n(?:\n```text\n(.*?)^```$)?", re.S | re.M)


def main() -> None:
    if not FILES.is_dir():
        sys.exit("run python3 benchmark/files.py first")
    text = (ROOT / "docs" / "python.md").read_text(encoding="utf-8")
    examples = BLOCK.findall(text)
    if len(examples) != text.count("```python") or not all(shown for _, shown in examples):
        sys.exit("docs/python.md has an example without its output")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    for name in ("PYTHONPATH", "PDFBLOOD_BINARY"):
        if name in env:
            env[name] = os.path.abspath(env[name])
    wrong = []
    with tempfile.TemporaryDirectory() as folder:
        # a copy, for some examples write files
        place = pathlib.Path(folder, "files")
        shutil.copytree(FILES, place)
        for n, (code, shown) in enumerate(examples, 1):
            file = pathlib.Path(folder, f"example{n}.py")
            file.write_text(code, encoding="utf-8")
            run = subprocess.run([sys.executable, str(file)], cwd=place, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
            if "--show" in sys.argv:
                print(f"--- {n}\n{run.stdout}{run.stderr}")
            # notes are fine, but nothing may be missing from what the examples read
            if run.returncode != 0 or run.stdout != shown or "PartialWarning" in run.stderr:
                wrong.append(f"example {n}, status {run.returncode}, prints:\n{run.stdout}{run.stderr}")
        typed = importlib.util.find_spec("mypy") is not None
        if typed:
            files = [str(p) for p in sorted(pathlib.Path(folder).glob("*.py"))]
            check = subprocess.run([sys.executable, "-m", "mypy", "--strict", "--cache-dir", os.devnull, *files], cwd=folder, env={**env, "MYPYPATH": env.get("PYTHONPATH", "")}, capture_output=True, text=True)
            if check.returncode != 0:
                wrong.append(check.stdout + check.stderr)
    if wrong:
        sys.exit("docs/python.md shows something else than its examples do:\n" + "\n".join(wrong))
    print(f"docs/python.md: {len(examples)} examples print what it shows" + (", and their types are right" if typed else "; mypy is not installed, their types were not checked"))


if __name__ == "__main__":
    main()
