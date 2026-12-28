# Development

Needs the Blood compiler named in `.blood-version` and Clang 16 or later.

```sh
scripts/build.sh          # writes ./pdfblood
scripts/setup.sh          # Python packages for comparison and the public test files (pinned digests)
scripts/check.sh          # types, lints, tests, damaged input, parity with pdfplumber, and the examples in the README
scripts/bench.sh          # speed and peak memory, file by file, against pdfplumber on its own test files
scripts/check_python.sh   # the Python package: types, tests, the examples of docs/python.md; check.sh runs it too
scripts/package.sh        # everything that is published, in build/release (see the script for what it needs)
scripts/package_test.sh   # installs that in clean containers, in every way; see releasing.md
```

The scripts use the compiler in `PDFBLOOD_BLOOD_HOME` when that is set, and put `PDFBLOOD_RUN_PREFIX` (a memory or CPU
limiter) in front of heavy commands.

`scripts/gen_data.py` rewrites the tables under `src/data/` from their publishers' files.

## Windows

`scripts/windows.sh` builds `pdfblood.exe` in `build/windows-x64`, on Linux or macOS, from the libraries that `xwin splat` lays out (the
script says where it looks for them). What differs from system to system is in `src/system.blood`.

The tests run on Windows with Python 3.12 or later, from a copy of the repository with `pdfblood.exe` in its root or named by
`PDFBLOOD_BIN`. Use an account without administrator rights:

```powershell
python -X utf8 tools\windows_test.py    # paths, patterns, devices, held files, shells, memory
python -X utf8 tools\cases.py           # likewise cli_test.py, read_test.py, marks_test.py, hostile.py and fuzz.py
```

The unit tests, the parity with pdfplumber and the examples of the README run on Linux and macOS only.

## Numbers and examples in the README

No measured number in the README is typed by hand. They come from two files:

- `benchmark/results.json`: speed, memory and size, written by `benchmark/run.py`;
- `benchmark/quality.json`: the results of the quality test, typed in once from its report; `null` for one that is still to come,
  which is shown as `??`.

`benchmark/render.py` puts them in the README, in [benchmark.md](benchmark.md) and in the chart. To refresh them:

```sh
TARGETS=x64 scripts/package.sh   # the binary that users get
python3 benchmark/run.py         # on a quiet computer; --engines pdfblood measures only ours again, --tasks edit only editing
python3 benchmark/render.py
python3 tools/readme_test.py     # runs every example of the README and compares its output
```

The examples of the README are run by `tools/readme_test.py`, which `scripts/check.sh` calls: if the output changes, the
check fails until the README says what the program prints.
