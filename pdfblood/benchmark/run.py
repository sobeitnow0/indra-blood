"""Speed, memory and size of pdfblood and other PDF tools on the public files of files.txt.

  python3 benchmark/run.py                        everything; writes results.json, then run render.py
  python3 benchmark/run.py --tasks edit           only editing; also: read, pictures, or one task such as merge
  python3 benchmark/run.py --engines pdfblood     only these engines; the results of the others stay

Every file is read by a process of its own, one process at a time. The tools take turns: in each of --runs rounds each goes
over all files once, the native ones twice, and the numbers are medians. How busy other programs kept the computer meanwhile
is noted beside each round, and one with more than --quiet threads is repeated. `merge` is one process that
makes one file of all of them. `split` writes a file for each page, `rotate` turns all pages by 90 degrees, `pictures` writes
the pictures of the pages. What is written is looked at after each measurement: too few pages count as a failure.
Time: for the native programs (pdfblood, pdftotext, qpdf, pdfimages) the whole process, start included. For the tools in Python
and JavaScript only the work: imports, models and a first small file are done before the clock starts (see worker.py).
Memory: the most that any file needed, summed over the processes of the tool.
Size: the pdfblood binary, or all that `pip install` puts on the disk for a tool.

Linux. Needs uv, for opendataloader a `java`, for pdf-lib `node` and `npm`, and in PATH the native programs to compare
with; what is missing is left out and said.
"""

import argparse
import datetime
import json
import os
import pathlib
import platform
import re
import resource
import shutil
import statistics
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import files  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
RESULTS = HERE / "results.json"
SMALL = ROOT / "tests" / "cases" / "A1-statement.pdf"

# name: (tasks, what pip installs)
EDIT = ["merge", "split", "rotate"]
TASKS = {"read": ["text", "tables", "markdown"], "edit": EDIT, "pictures": ["pictures"]}
PYTHON = {
    "PyMuPDF": (["text", "pictures"], "pymupdf==2.3"),
    "pdfplumber": (["text", "tables"], "pdfplumber==0.11.11"),
    "PyMuPDF4LLM": (["markdown"], "pymupdf4llm==2.3"),
    "MarkItDown": (["markdown"], "markitdown[pdf]==0.1.10"),
    "opendataloader": (["markdown"], "opendataloader-pdf==2.7.0"),
    "pypdf": (EDIT, "pypdf==7.4.2"),
}
JAVASCRIPT = {"pdf-lib": (EDIT, "pdf-lib@1.17.1")}
NATIVE = {"pdfblood": ["text", "tables", "markdown", *EDIT, "pictures"], "pdftotext": ["text"], "qpdf": EDIT, "pdfimages": ["pictures"]}


def children(pid: int) -> list[int]:
    try:
        return [int(x) for x in pathlib.Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]
    except OSError:
        return []


def watch(pid: int, pause: float, done: threading.Event, peaks: dict[int, int]) -> None:
    """Keeps the peak resident memory, in KiB, of `pid` and of every process under it."""
    while not done.is_set():
        todo = [pid]
        while todo:
            one = todo.pop()
            todo += children(one)
            try:
                status = pathlib.Path(f"/proc/{one}/status").read_text()
            except OSError:
                continue
            if "VmHWM:" in status:
                peaks[one] = max(peaks.get(one, 0), int(status.split("VmHWM:")[1].split()[0]))
        time.sleep(pause)


def run(argv: list[str], timeout: float, pause: float | None) -> tuple[float, int, bytes, int]:
    """Seconds, exit status, output and peak memory in KiB (0 when `pause` is None: not watched)."""
    peaks: dict[int, int] = {}
    done = threading.Event()
    start = time.perf_counter()
    process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    watcher = None
    if pause is not None:
        watcher = threading.Thread(target=watch, args=(process.pid, pause, done, peaks))
        watcher.start()
    killer = threading.Timer(timeout, lambda: os.killpg(process.pid, 9))
    killer.start()
    output = process.stdout.read()
    status = process.wait()
    seconds = time.perf_counter() - start
    killer.cancel()
    done.set()
    if watcher:
        watcher.join()
    return seconds, status, output, sum(peaks.values())


def environment(engine: str) -> pathlib.Path:
    """The Python of an environment that holds this engine and nothing else."""
    home = files.CACHE / "envs" / engine
    package = PYTHON[engine][1]
    mark = home / "installed"
    if not mark.is_file() or mark.read_text() != package:
        subprocess.run(["uv", "venv", "--quiet", "--clear", "--python", "3.12", home], check=True)
        subprocess.run(["uv", "pip", "install", "--quiet", "--python", home / "bin" / "python", package], check=True)
        mark.write_text(package)
    return home / "bin" / "python"


def modules(engine: str) -> pathlib.Path:
    """The folder with the packages of a JavaScript engine."""
    home, package = files.CACHE / "envs" / engine, JAVASCRIPT[engine][1]
    if not (home / "node_modules").is_dir():
        home.mkdir(parents=True, exist_ok=True)
        subprocess.run(["npm", "install", "--silent", "--no-audit", "--no-fund", "--prefix", home, package], check=True)
    return home / "node_modules"


def installed_size(engine: str, binary: pathlib.Path) -> float | None:
    if engine == "pdfblood":
        return binary.stat().st_size / 1e6
    if engine not in PYTHON and engine not in JAVASCRIPT:
        return None
    packages = files.CACHE / "envs" / engine / ("lib" if engine in PYTHON else "node_modules")
    return sum(p.stat().st_size for p in packages.rglob("*") if p.is_file() and "__pycache__" not in p.parts) / 1e6


def version(engine: str, binary: pathlib.Path) -> str:
    if engine == "pdfblood":
        return subprocess.run([binary, "--version"], capture_output=True, text=True, check=True).stdout.split()[-1]
    if engine in ("pdftotext", "pdfimages"):
        return subprocess.run([engine, "-v"], capture_output=True, text=True).stderr.split("\n")[0].split()[-1]
    if engine == "qpdf":
        return subprocess.run([engine, "--version"], capture_output=True, text=True).stdout.split("\n")[0].split()[-1]
    return re.split("==|@", (PYTHON | JAVASCRIPT)[engine][1])[1]


def command(engine: str, task: str, binary: pathlib.Path, paths: list[pathlib.Path], out: pathlib.Path) -> list[str]:
    """How a tool is called for one measurement."""
    one, new = str(paths[0]), str(out / "new.pdf")
    if engine in PYTHON:
        return [str(environment(engine)), "-I", str(HERE / "worker.py"), engine, task, str(SMALL), str(out), *map(str, paths)]
    if engine in JAVASCRIPT:
        return ["node", str(HERE / "worker.mjs"), str(modules(engine)), task, str(SMALL), str(out), *map(str, paths)]
    return {
        "pdfblood": {
            "merge": [str(binary), "merge", *map(str, paths), "-o", new],
            "split": [str(binary), "split", one, "-o", str(out)],
            "rotate": [str(binary), "rotate", one, "--by", "90", "-o", new],
            "pictures": [str(binary), "images", one, "-o", str(out)],
        }.get(task, [str(binary), task, one]),
        "qpdf": {
            "merge": ["qpdf", "--empty", "--pages", *map(str, paths), "--", new],
            "split": ["qpdf", "--split-pages", one, str(out / "%d.pdf")],
            "rotate": ["qpdf", "--rotate=+90", one, new],
        }.get(task),
        "pdftotext": ["pdftotext", one, "-"],
        "pdfimages": ["pdfimages", "-all", one, str(out / "p")],
    }[engine]


def complete(task: str, binary: pathlib.Path, out: pathlib.Path, pages: int) -> bool:
    """Whether what a tool wrote has the pages that it should have."""
    if task not in EDIT:
        return True
    made = list(out.glob("*.pdf"))
    if task == "split":
        return len(made) == pages
    if len(made) != 1:
        return False
    info = subprocess.run([binary, "info", made[0]], capture_output=True)
    return bool(info.stdout) and json.loads(info.stdout)["page_count"] == pages


def busy() -> float:
    """Processor seconds that the whole computer has used so far."""
    ticks = [int(x) for x in pathlib.Path("/proc/stat").read_text().split("\n")[0].split()[1:9]]
    return (sum(ticks) - ticks[3] - ticks[4]) / os.sysconf("SC_CLK_TCK")


def ours() -> float:
    """Those that this program and the tools it started have used."""
    return sum(sum(resource.getrusage(who)[:2]) for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN))


class Others:
    """How many threads the other programs of the computer keep busy, from here to `threads()`."""

    def __init__(self) -> None:
        self.start, self.busy, self.ours = time.perf_counter(), busy(), ours()

    def threads(self) -> float:
        while time.perf_counter() - self.start < 0.5:  # the counters are coarse
            time.sleep(0.05)
        return max(0.0, (busy() - self.busy - ours() + self.ours) / (time.perf_counter() - self.start))


class Job:
    """One tool and one task, measured a round at a time."""

    def __init__(self, engine: str, task: str, binary: pathlib.Path, pages: dict[str, int], args: argparse.Namespace) -> None:
        self.engine, self.task, self.binary, self.pages, self.args = engine, task, binary, pages, args
        self.native = engine in NATIVE
        listed = files.listed("speed")
        self.inputs = {"all files": listed} if task == "merge" else {p.name: [p] for p in listed}
        self.times: dict[str, list[float]] = {name: [] for name in self.inputs}
        self.failed: list[str] = []
        self.peak = self.written = self.made = 0
        self.loads: list[float] = []
        self.others: list[float] = []
        self.repeated = 0

    def once(self, name: str, pause: float | None) -> tuple[float, int]:
        """Seconds and peak memory of one run; the seconds are negative when it failed."""
        out = files.CACHE / "out"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        paths = self.inputs[name]
        seconds, status, output, memory = run(command(self.engine, self.task, self.binary, paths, out), self.args.timeout, pause)
        if not self.native and status == 0:
            seconds = json.loads(output.decode().strip().splitlines()[-1])["seconds"]
        # pdfblood (6) and qpdf (3) say so when something in the file is damaged, and do their work
        good = status == 0 or (self.engine, status) in (("pdfblood", 6), ("qpdf", 3))
        if not good or not complete(self.task, self.binary, out, sum(self.pages[p.name] for p in paths)):
            return -1.0, memory
        return seconds, memory

    def warm_up(self) -> None:
        """Once over all files without the clock: they are read from the disk, and what is written is counted. The native tools
        are over in milliseconds, so their memory is watched here, more closely than would be fair while they are timed."""
        for name in self.inputs:
            for _ in range(3 if self.native else 1):
                seconds, memory = self.once(name, 0.0005 if self.native else 0.02)
                self.peak = max(self.peak, memory)
            if seconds < 0:
                self.failed.append(name)
            results = [p.stat().st_size for p in (files.CACHE / "out").rglob("*") if p.is_file()]
            self.written, self.made = self.written + sum(results), self.made + len(results)

    def round(self) -> None:
        """All files once; again when other programs were too busy meanwhile."""
        for attempt in range(20):
            load, others, seconds = round(os.getloadavg()[0], 1), Others(), {}
            for name in self.inputs:
                if name not in self.failed:
                    seconds[name], memory = self.once(name, None if self.native else 0.02)
                    self.peak = max(self.peak, memory)
            threads = others.threads()
            print(f"{self.engine:15}{self.task:10}{sum(seconds.values()):8.3f} s   load {load:5.1f}   others keep {threads:4.1f} threads busy{'' if threads <= self.args.quiet else ': again'}", flush=True)
            if threads <= self.args.quiet:
                break
            self.repeated += 1
            time.sleep(min(30, 2 * attempt + 1))
        else:
            sys.exit(f"other programs keep more than {self.args.quiet} threads busy; nothing was written")
        self.loads.append(load)
        self.others.append(round(threads, 1))
        for name, value in seconds.items():
            if value < 0:
                self.failed.append(name)
            self.times[name].append(value)

    def result(self) -> dict:
        per_file = {name: round(statistics.median(v), 4) for name, v in self.times.items() if name not in self.failed}
        edits = {"files_written": self.made, "written_mb": round(self.written / 1e6, 1)} if self.task in (*EDIT, "pictures") else {}
        return {
            "engine": self.engine,
            "version": version(self.engine, self.binary),
            "task": self.task,
            "seconds": round(sum(per_file.values()), 3),
            "pages": sum(self.pages.get(name, 0) for name in per_file) or sum(self.pages.values()),
            **edits,
            "peak_mb": round(self.peak * 1024 / 1e6, 1),
            "installed_mb": None if (size := installed_size(self.engine, self.binary)) is None else round(size, 1),
            "failed": self.failed,
            "runs": len(self.loads),
            "date": datetime.date.today().isoformat(),
            "load": self.loads,
            "others": self.others,
            "repeated": self.repeated,
            "per_file": per_file,
        }


def machine() -> dict:
    cpu = next((line.split(":", 1)[1].strip() for line in pathlib.Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), platform.machine())
    memory = int(pathlib.Path("/proc/meminfo").read_text().split()[1]) / 1024**2
    return {"cpu": cpu, "threads": os.cpu_count(), "memory_gb": round(memory), "system": f"Linux {platform.machine()}"}


def build(binary: pathlib.Path, packed: pathlib.Path) -> tuple[str, str]:
    """The commit that the program was built from, with + when its sources have changed since, and where it comes from."""
    git = lambda *words: subprocess.run(["git", *words], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    noted = ROOT / "build" / "release" / "commit"
    if binary == packed.resolve() and noted.is_file():
        commit = noted.read_text().strip()
        return commit[:7] + ("+" if git("diff", "--name-only", commit, "--", "src") else ""), "npm package"
    return git("log", "-1", "--format=%h", "--", "src") + ("+" if git("status", "--porcelain", "--", "src") else ""), "local build"


def main() -> None:
    names = [*NATIVE, *PYTHON, *JAVASCRIPT]
    machine_kind = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
    packed = ROOT / "npm" / "native" / f"linux-{machine_kind}" / "pdfblood"
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engines", nargs="+", choices=names, default=names)
    parser.add_argument("--tasks", nargs="+", choices=[*dict.fromkeys([*TASKS, *(t for group in TASKS.values() for t in group)])], default=[*TASKS])
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--quiet", type=float, default=2, help="a round is repeated when other programs keep more threads busy than this")
    parser.add_argument("--timeout", type=float, default=600, help="seconds for one file")
    parser.add_argument("--binary", type=pathlib.Path, default=packed if packed.is_file() else ROOT / "pdfblood",
                        help="default: the one of the npm package if scripts/package.sh has built it, else ./pdfblood")
    args = parser.parse_args()

    wanted = {t for name in args.tasks for t in TASKS.get(name, [name])}

    files.fetch()
    binary = args.binary.resolve()
    pages = {}
    for path in files.listed("speed"):
        info = subprocess.run([binary, "info", path], capture_output=True, check=True)
        pages[path.name] = json.loads(info.stdout)["page_count"]

    old = json.loads(RESULTS.read_text()) if RESULTS.is_file() else {"results": []}
    jobs = []
    for engine in args.engines:
        needs = {"pdfblood": None, "opendataloader": "java", "pdf-lib": "npm"}.get(engine, "uv" if engine in PYTHON else engine)
        if needs and not shutil.which(needs):
            print(f"{engine} is left out: there is no `{needs}`", file=sys.stderr)
            continue
        jobs += [Job(engine, task, binary, pages, args) for task in NATIVE.get(engine) or (PYTHON | JAVASCRIPT)[engine][0] if task in wanted]
    print("first over all files without the clock", flush=True)
    for job in jobs:
        job.warm_up()
    # the tools take turns, each round beginning with another one; the quick ones are measured twice as often
    for number in range(args.runs):
        turn = jobs[number % len(jobs):] + jobs[:number % len(jobs)] if jobs else []
        for job in [*turn, *(j for j in reversed(turn) if j.native)]:
            job.round()
    shutil.rmtree(files.CACHE / "out", ignore_errors=True)

    rows = [job.result() for job in jobs]
    new = {(r["engine"], r["task"]) for r in rows}
    old["results"] = [r for r in old["results"] if (r["engine"], r["task"]) not in new] + rows
    if any(job.engine == "pdfblood" for job in jobs):
        old["commit"], old["binary"] = build(binary, packed)
    old |= {"machine": machine(), "files": len(pages), "pages": sum(pages.values())}
    RESULTS.write_text(json.dumps(old, indent=1) + "\n")


if __name__ == "__main__":
    main()
