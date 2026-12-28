"""Makes everything that is published of a version from its built programs. Publishes nothing. scripts/package.sh calls it.

  package_files.py versions                      the version, once every file that names it agrees
  package_files.py make PROGRAMS OUT COMMIT      PROGRAMS/linux-x64/pdfblood, .../win32-x64/pdfblood.exe, and so on
  package_files.py check OUT [PROGRAMS]          that a release is complete, that each package holds the program it should and
                                                 the texts of its commit; prints the version, and on standard error the rest
  package_files.py pypi OUT                      the files that PyPI does not have; an error when it has others by their names

The folders of PROGRAMS have npm's names for the kinds of computers. What is made of the same programs and the same commit is
the same to the byte: no clock, user or path gets in.

  OUT/github     one archive for each kind, install.sh, install.ps1, and SHA256SUMS over all of them
  OUT/npm        pdfblood, and one package for each kind with only its program
  OUT/pypi       one wheel for each kind, and a source package that only says that there is no wheel
  OUT/homebrew, OUT/scoop, OUT/winget     what those need, with the addresses and checksums of the archives
  OUT/commit     the commit it was made from
"""

import base64
import gzip
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from typing import Dict, List, NamedTuple, Tuple

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPOSITORY = "https://github.com/ohernandezdev/pdfblood"
NOTICES = ["LICENSE", "THIRD_PARTY.md"]


class Kind(NamedTuple):
    npm: str  # process.platform-process.arch
    release: str  # in the names of the archives
    words: str
    # The Linux programs are static: they need neither glibc nor musl, only a kernel, so one wheel is for both. 2.17 and
    # 1.1 are the oldest that current versions of pip name.
    wheel: str
    program: str = "pdfblood"
    # npm refused the plain name of the one for Windows as spam; a scope belongs to its owner
    scope: str = ""

    @property
    def package(self) -> str:
        return f"{self.scope}pdfblood-{self.npm}"

    def packed(self, number: str) -> str:
        """The name that `npm pack` gives the file."""
        return f"{self.package.replace('@', '').replace('/', '-')}-{number}.tgz"


KINDS = [
    Kind("linux-x64", "linux-x64", "Linux on x86-64", "manylinux_2_17_x86_64.manylinux2014_x86_64.musllinux_1_1_x86_64"),
    Kind("linux-arm64", "linux-arm64", "Linux on arm64", "manylinux_2_17_aarch64.manylinux2014_aarch64.musllinux_1_1_aarch64"),
    Kind("darwin-arm64", "macos-arm64", "macOS 15 or later on Apple silicon", "macosx_15_0_arm64"),
    Kind("win32-x64", "windows-x64", "Windows on x86-64", "win_amd64", "pdfblood.exe", "@ohernandezdev/"),
]


def version() -> str:
    """The version in the program's source; an error when another file says something else."""
    named = {}
    for file, pattern in {
        "src/cli.blood": r'^pub const VERSION: str = "(.*)"$',
        "package.blood": r'^\s*version: "(.*)"$',
        "npm/package.json": r'^  "version": "(.*)",$',
        "python/pdfblood/__init__.py": r'^__version__ = "(.*)"$',
        "README.md": r"\bIt is version (\d+\.\d+\.\d+)\b",
    }.items():
        found = re.findall(pattern, (ROOT / file).read_text(encoding="utf-8"), flags=re.M)
        # the README need not say it
        if found or file != "README.md":
            named[file] = found[0] if len(found) == 1 else f"{len(found)} versions"
    if len(set(named.values())) != 1 or not re.fullmatch(r"\d+\.\d+\.\d+", named["src/cli.blood"]):
        sys.exit("the files do not agree on the version:\n" + "\n".join(f"  {file}: {v}" for file, v in named.items()))
    return named["src/cli.blood"]


def kind_of(program: bytes) -> str:
    """The kind of computer a program is for, from its header; how it is linked is part of it."""
    if program[:4] == b"\x7fELF":
        machine = struct.unpack_from("<H", program, 18)[0]
        table, size, count = struct.unpack_from("<Q", program, 32)[0], *struct.unpack_from("<HH", program, 54)
        # an interpreter (3) means that it needs the C library of some distribution
        if any(struct.unpack_from("<I", program, table + k * size)[0] == 3 for k in range(count)):
            return "a Linux program that is not static"
        return {62: "linux-x64", 183: "linux-arm64"}.get(machine, f"Linux on machine {machine}")
    if program[:4] == b"\xcf\xfa\xed\xfe":
        at, commands = 32, struct.unpack_from("<I", program, 16)[0]
        for _ in range(commands):
            command, length = struct.unpack_from("<II", program, at)
            if command == 0x32 and struct.unpack_from("<I", program, at + 12)[0] > 15 << 16:
                return "a macOS program for a later version than 15"
            at += length
        return {0x0100000C: "darwin-arm64"}.get(struct.unpack_from("<I", program, 4)[0], "macOS on another processor")
    if program[:2] == b"MZ":
        header = struct.unpack_from("<I", program, 60)[0]
        return {0x8664: "win32-x64"}.get(struct.unpack_from("<H", program, header + 4)[0], "Windows on another processor")
    return "no program"


# ---- Archives that do not depend on when and where they are made ----


def tar_gz(path: pathlib.Path, files: Dict[str, Tuple[bytes, int]], time: int) -> None:
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, (data, mode) in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), mode, time
            tar.addfile(info, io.BytesIO(data))
    path.write_bytes(gzip.compress(held.getvalue(), 9, mtime=0))


def zip_file(path: pathlib.Path, files: Dict[str, Tuple[bytes, int]], stamp: Tuple[int, int, int, int, int, int]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, (data, mode) in files.items():
            info = zipfile.ZipInfo(name, stamp)
            info.create_system = 3  # so that the mode counts, on whatever system this runs
            info.external_attr = (0o100000 | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)


# ---- What each place takes ----


def absolute_links(text: str, number: str) -> str:
    """The README with its links to files of the repository written out: PyPI does not know where they lead."""
    return re.sub(r"\]\((?!https?:|#|mailto:)([^)\s]+)\)", rf"]({REPOSITORY}/blob/v{number}/\1)", text)


def metadata(number: str) -> bytes:
    about = json.loads((ROOT / "npm" / "package.json").read_text(encoding="utf-8"))
    head = [
        "Metadata-Version: 2.4",
        "Name: pdfblood",
        f"Version: {number}",
        "Summary: Read PDFs from Python and the command line: text, words, tables, Markdown, and what needs OCR",
        f"Author: {about['author']['name']}",
        "License-Expression: MIT",
        *(f"License-File: {name}" for name in NOTICES),
        f"Project-URL: Homepage, {REPOSITORY}",
        f"Project-URL: Documentation, {REPOSITORY}/blob/v{number}/docs/python.md",
        f"Project-URL: Issues, {REPOSITORY}/issues",
        "Keywords: pdf,markdown,tables,extract,text",
        "Classifier: Development Status :: 4 - Beta",
        "Classifier: Environment :: Console",
        "Classifier: Operating System :: MacOS :: MacOS X",
        "Classifier: Operating System :: Microsoft :: Windows",
        "Classifier: Operating System :: POSIX :: Linux",
        "Classifier: Programming Language :: Python :: 3",
        "Classifier: Topic :: Text Processing",
        "Classifier: Typing :: Typed",
        "Requires-Python: >=3.9",
        "Description-Content-Type: text/markdown",
    ]
    return ("\n".join(head) + "\n\n" + absolute_links((ROOT / "README.md").read_text(encoding="utf-8"), number)).encode()


def wheel(out: pathlib.Path, kind: Kind, program: bytes, number: str) -> None:
    info = f"pdfblood-{number}.dist-info"
    tag = f"py3-none-{kind.wheel}"
    files: Dict[str, Tuple[bytes, int]] = {}
    for path in sorted((ROOT / "python" / "pdfblood").iterdir()):
        if path.suffix == ".py" or path.name == "py.typed":
            files[f"pdfblood/{path.name}"] = (path.read_bytes(), 0o644)
    # pip and uv put what is in `scripts` beside the python of the environment, as it is: the command starts without Python
    files[f"pdfblood-{number}.data/scripts/{kind.program}"] = (program, 0o755)
    files[f"{info}/METADATA"] = (metadata(number), 0o644)
    tags = "".join(f"Tag: py3-none-{one}\n" for one in kind.wheel.split("."))
    files[f"{info}/WHEEL"] = (f"Wheel-Version: 1.0\nGenerator: pdfblood\nRoot-Is-Purelib: false\n{tags}".encode(), 0o644)
    for name in NOTICES:
        files[f"{info}/licenses/{name}"] = ((ROOT / name).read_bytes(), 0o644)
    record = ""
    for name, (data, _) in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        record += f"{name},sha256={digest},{len(data)}\n"
    files[f"{info}/RECORD"] = (f"{record}{info}/RECORD,,\n".encode(), 0o644)
    # the date is not looked at, and must not be before 1980
    zip_file(out / f"pdfblood-{number}-{tag}.whl", files, (1980, 1, 1, 0, 0, 0))


def no_wheel(out: pathlib.Path, kinds: List[Kind], number: str, time: int) -> None:
    top = f"pdfblood-{number}"
    files = {f"{top}/PKG-INFO": (metadata(number), 0o644)}
    for name in ("pyproject.toml", "no_build.py"):
        text = (ROOT / "python" / "sdist" / name).read_text(encoding="utf-8").replace("@VERSION@", number)
        text = text.replace("@KINDS@", ", ".join(kind.words for kind in kinds))
        files[f"{top}/{name}"] = (text.encode(), 0o644)
    for name in NOTICES:
        files[f"{top}/{name}"] = ((ROOT / name).read_bytes(), 0o644)
    tar_gz(out / f"{top}.tar.gz", files, time)


def npm(out: pathlib.Path, kinds: List[Kind], programs: Dict[str, bytes], number: str) -> None:
    about = json.loads((ROOT / "npm" / "package.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as place:
        folders = []
        for kind in kinds:
            system, processor = kind.npm.split("-")
            name = kind.package
            folder = pathlib.Path(place, f"pdfblood-{kind.npm}")
            folder.mkdir()
            shared = {key: about[key] for key in ("license", "author", "homepage", "repository", "bugs")}
            package = {"name": name, "version": number, "description": f"The pdfblood program for {kind.words}", **shared}
            # Yarn's Plug'n'Play would keep the program inside an archive, where it cannot be started
            package |= {"os": [system], "cpu": [processor], "files": [kind.program, *NOTICES], "preferUnplugged": True}
            (folder / "package.json").write_text(json.dumps(package, indent=2) + "\n")
            (folder / kind.program).write_bytes(programs[kind.npm])
            (folder / kind.program).chmod(0o755)
            readme = (ROOT / "npm" / "platform.md").read_text().replace("@NAME@", name).replace("@KIND@", kind.words)
            (folder / "README.md").write_text(readme)
            folders.append(folder)
        main = pathlib.Path(place, "pdfblood")
        (main / "bin").mkdir(parents=True)
        shutil.copy(ROOT / "npm" / "bin" / "pdfblood.js", main / "bin")
        (main / "bin" / "pdfblood.js").chmod(0o755)
        shutil.copy(ROOT / "README.md", main)
        about["version"] = number
        about["optionalDependencies"] = {kind.package: number for kind in kinds}
        (main / "package.json").write_text(json.dumps(about, indent=2) + "\n")
        for folder in [*folders, main]:
            for name in NOTICES:
                shutil.copy(ROOT / name, folder)
            subprocess.run(["npm", "pack", str(folder), "--pack-destination", str(out), "--silent"], check=True, stdout=subprocess.DEVNULL, cwd=place)


def github(out: pathlib.Path, kinds: List[Kind], programs: Dict[str, bytes], time: int) -> Dict[str, str]:
    """The files of the release; their checksums by name."""
    for kind in kinds:
        top = f"pdfblood-{kind.release}"
        files = {f"{top}/{kind.program}": (programs[kind.npm], 0o755)}
        files |= {f"{top}/{name}": ((ROOT / name).read_bytes(), 0o644) for name in NOTICES}
        if kind.npm.startswith("win32"):
            zip_file(out / f"{top}.zip", files, (1980, 1, 1, 0, 0, 0))
        else:
            tar_gz(out / f"{top}.tar.gz", files, time)
    for name in ("install.sh", "install.ps1"):
        shutil.copy(ROOT / "scripts" / name, out)
    sums = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(out.iterdir())}
    (out / "SHA256SUMS").write_text("".join(f"{digest}  {name}\n" for name, digest in sums.items()))
    return sums


def fill(out: pathlib.Path, source: str, number: str, sums: Dict[str, str]) -> None:
    """The templates of `packaging/`, for those whose archives are all there."""
    (out / source).mkdir()
    for path in sorted((ROOT / "packaging" / source).iterdir()):
        text = path.read_text(encoding="utf-8").replace("@VERSION@", number)
        missing = [name for name in re.findall(r"@SHA256:(.*?)@", text) if name not in sums]
        if missing:
            shutil.rmtree(out / source)
            print(f"{source} is left out: there is no {', '.join(missing)}")
            return
        text = re.sub(r"@SHA256:(.*?)@", lambda m: sums[m[1]], text)
        (out / source / path.name).write_text(text, encoding="utf-8")


def make(programs_at: pathlib.Path, out: pathlib.Path, commit: str) -> None:
    number = version()
    commit = subprocess.run(["git", "rev-parse", commit], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    time = int(subprocess.run(["git", "show", "-s", "--format=%ct", commit], cwd=ROOT, capture_output=True, text=True, check=True).stdout)
    kinds, programs = [], {}
    for kind in KINDS:
        path = programs_at / kind.npm / kind.program
        if not path.is_file():
            print(f"there is no program for {kind.words}: nothing is made for it")
            continue
        data = path.read_bytes()
        if kind_of(data) != kind.npm:
            sys.exit(f"{path} is {kind_of(data)}")
        # the ones that cannot be started here are at least searched for it
        if number.encode() not in data:
            sys.exit(f"{path} is not version {number}")
        kinds.append(kind)
        programs[kind.npm] = data
    if not kinds:
        sys.exit(f"there are no programs in {programs_at}")
    if out.exists():
        shutil.rmtree(out)
    for folder in ("github", "npm", "pypi"):
        (out / folder).mkdir(parents=True)
    (out / "commit").write_text(commit + "\n")
    sums = github(out / "github", kinds, programs, time)
    npm(out / "npm", kinds, programs, number)
    for kind in kinds:
        wheel(out / "pypi", kind, programs[kind.npm], number)
    no_wheel(out / "pypi", kinds, number, time)
    for source in ("homebrew", "scoop", "winget"):
        fill(out, source, number, sums)
    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        print(f"{path.stat().st_size:>9}  {path.relative_to(out)}")


# ---- Looking at a finished release ----


def unpacked(path: pathlib.Path) -> Dict[str, Tuple[bytes, int]]:
    """The files of an archive with their modes."""
    if path.suffix in (".whl", ".zip"):
        with zipfile.ZipFile(path) as archive:
            return {i.filename: (archive.read(i), i.external_attr >> 16 & 0o777) for i in archive.infolist()}
    with tarfile.open(path) as tar:
        return {m.name: (tar.extractfile(m).read(), m.mode & 0o777) for m in tar.getmembers() if m.isfile()}  # type: ignore[union-attr]


def check(out: pathlib.Path, given: "pathlib.Path | None") -> str:
    commit = (out / "commit").read_text().strip()

    def committed(name: str) -> bytes:
        return subprocess.run(["git", "show", f"{commit}:{name}"], cwd=ROOT, capture_output=True, check=True).stdout

    wrong: List[str] = []

    def want(good: bool, what: str) -> None:
        if not good:
            wrong.append(what)

    number = json.loads(committed("npm/package.json"))["version"]
    notices = {name: committed(name) for name in NOTICES}
    readme = committed("README.md")
    expected = {"commit", "github/SHA256SUMS", "github/install.sh", "github/install.ps1", f"npm/pdfblood-{number}.tgz", f"pypi/pdfblood-{number}.tar.gz"}
    expected |= {"homebrew/pdfblood.rb", "scoop/pdfblood.json", *(f"winget/ohernandezdev.pdfblood{part}.yaml" for part in ("", ".installer", ".locale.en-US"))}
    for kind in KINDS:
        archive = f"github/pdfblood-{kind.release}." + ("zip" if kind.npm.startswith("win32") else "tar.gz")
        expected |= {archive, f"npm/{kind.packed(number)}", f"pypi/pdfblood-{number}-py3-none-{kind.wheel}.whl"}
    have = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    if have != expected:
        sys.exit(f"{out} is not a complete release of {number}:\n  missing: {sorted(expected - have)}\n  not known: {sorted(have - expected)}")

    # the archives, and their checksums everywhere they are written down
    sums = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((out / "github").iterdir()) if p.name != "SHA256SUMS"}
    want((out / "github" / "SHA256SUMS").read_text() == "".join(f"{digest}  {name}\n" for name, digest in sums.items()), "SHA256SUMS does not fit the files")
    for name in ("install.sh", "install.ps1"):
        want((out / "github" / name).read_bytes() == committed(f"scripts/{name}"), f"{name} is not that of the commit")
    for source in ("homebrew", "scoop", "winget"):
        for path in (out / source).iterdir():
            text = committed(f"packaging/{source}/{path.name}").decode().replace("@VERSION@", number)
            want(path.read_text() == re.sub(r"@SHA256:(.*?)@", lambda m: sums[m[1]], text), f"{source}/{path.name} has other checksums or words")

    for kind in KINDS:
        archive = f"pdfblood-{kind.release}"
        files = unpacked(out / "github" / (archive + (".zip" if kind.npm.startswith("win32") else ".tar.gz")))
        program, mode = files.get(f"{archive}/{kind.program}", (b"", 0))
        print(f"{hashlib.sha256(program).hexdigest()}  {kind.npm}", file=sys.stderr)
        want(kind_of(program) == kind.npm and mode == 0o755 and number.encode() in program, f"{archive} holds {kind_of(program)}")
        if given:
            want((given / kind.npm / kind.program).read_bytes() == program, f"{archive} holds another program than {given}")
        want({n.rpartition("/")[2]: d for n, (d, _) in files.items()} == {kind.program: program, **notices}, f"{archive} holds other files")
        package = unpacked(out / "npm" / kind.packed(number))
        about = json.loads(package["package/package.json"][0])
        want(package.get(f"package/{kind.program}") == (program, 0o755), f"npm: {kind.package} holds another program")
        want((about["name"], about["version"], about["os"], about["cpu"]) == (kind.package, number, *([x] for x in kind.npm.split("-"))), f"npm: {kind.package} says something else")
        held = unpacked(out / "pypi" / f"pdfblood-{number}-py3-none-{kind.wheel}.whl")
        want(held.get(f"pdfblood-{number}.data/scripts/{kind.program}") == (program, 0o755), f"the wheel for {kind.npm} holds another program")
        info = f"pdfblood-{number}.dist-info"
        want(held[f"{info}/METADATA"][0].partition(b"\n\n")[2].decode() == absolute_links(readme.decode(), number), f"the wheel for {kind.npm} has another README")
        for name, (data, _) in held.items():
            if name.startswith("pdfblood/"):
                want(data == committed(f"python/{name}"), f"the wheel for {kind.npm} has another {name}")
        rows = dict(line.split(",", 1) for line in held[f"{info}/RECORD"][0].decode().split())
        for name, (data, _) in held.items():
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            want(rows.get(name) == ("," if name.endswith("/RECORD") else f"sha256={digest},{len(data)}"), f"the wheel for {kind.npm}: RECORD is wrong on {name}")
    main_package = unpacked(out / "npm" / f"pdfblood-{number}.tgz")
    about = json.loads(main_package["package/package.json"][0])
    want(main_package["package/README.md"][0] == readme, "npm: pdfblood has another README")
    want(main_package["package/bin/pdfblood.js"][0] == committed("npm/bin/pdfblood.js"), "npm: pdfblood has another launcher")
    want(about["optionalDependencies"] == {k.package: number for k in KINDS} and about["version"] == number, "npm: pdfblood asks for other packages")
    if wrong:
        sys.exit("the release is not right:\n  " + "\n  ".join(wrong))
    return number


def not_on_pypi(out: pathlib.Path) -> List[pathlib.Path]:
    files = sorted((out / "pypi").iterdir())
    number = files[0].name.split("-")[1]
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/pdfblood/{number}/json", timeout=30) as answer:
            there = {one["filename"]: one["digests"]["sha256"] for one in json.load(answer)["urls"]}
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        there = {}
    for path in files:
        if there.get(path.name, digest := hashlib.sha256(path.read_bytes()).hexdigest()) != digest:
            sys.exit(f"PyPI has another {path.name} than this release: do not go on")
    # the wheels before the source package, which only says that there is no wheel
    return sorted((p for p in files if p.name not in there), key=lambda p: p.suffix != ".whl")


if __name__ == "__main__":
    os.umask(0o022)
    if sys.argv[1:] == ["versions"]:
        print(version())
    elif len(sys.argv) == 5 and sys.argv[1] == "make":
        make(pathlib.Path(sys.argv[2]).resolve(), pathlib.Path(sys.argv[3]).resolve(), sys.argv[4])
    elif len(sys.argv) in (3, 4) and sys.argv[1] == "check":
        print(check(pathlib.Path(sys.argv[2]).resolve(), pathlib.Path(sys.argv[3]).resolve() if len(sys.argv) == 4 else None))
    elif len(sys.argv) == 3 and sys.argv[1] == "pypi":
        print("".join(f"{path}\n" for path in not_on_pypi(pathlib.Path(sys.argv[2]).resolve())), end="")
    else:
        sys.exit(__doc__)
