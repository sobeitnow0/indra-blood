"""Every address of this project in the docs, the skill, the packages and the installers must be its own repository.

A wrong owner is not a typo: `npx skills add OWNER/pdfblood` gives whoever holds that account a way to
put instructions into our users' agents. So any repository address that is not listed here is an error.

addresses.py            checks the files in the repository
addresses.py FILE...    checks what is inside built packages too: .tgz of npm, .whl, .tar.gz and .zip
"""

import json
import pathlib
import re
import subprocess
import sys
import tarfile
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OWNER = "ohernandezdev"
REPOSITORY = f"{OWNER}/pdfblood"
# other projects the docs may link to, each checked by hand: the language pdfblood is written in
LINKED = {"anomalyco/blood"}
# what stands before /pdfblood in paths of files
KINDS = ("linux-x64", "linux-arm64", "darwin-arm64", "win32-x64", "macos-arm64", "windows-x64")
DIRECTORIES = {"", ".", "..", "bin", "build", "skills", "native", "npm", "python", "Programs", "homebrew", "scoop", "pypi", *KINDS, *(f"pdfblood-{k}" for k in KINDS), "scripts", "target", "$target", "linux-$target", "$folder", "pdfblood-$kind"}

PACKAGE = {
    "author": {"name": "Omar Hernandez", "url": f"https://github.com/{OWNER}"},
    "homepage": f"https://github.com/{REPOSITORY}#readme",
    "repository": {"type": "git", "url": f"git+https://github.com/{REPOSITORY}.git"},
    "bugs": {"url": f"https://github.com/{REPOSITORY}/issues"},
}

# the npm page of the package and its badge: npm has one pdfblood, so these name no owner
# Homebrew's short name for the formula in the owner's tap
TAP = f"{OWNER}/tap/pdfblood"
PAGES = re.compile(r"https://(?:www\.npmjs\.com/package|img\.shields\.io/npm/v)/pdfblood(?![A-Za-z0-9_/-])")

NAME = r"[A-Za-z0-9_.-]+"
HOSTED = re.compile(rf"(?:github|gitlab|bitbucket|codeberg)(?:usercontent)?\.(?:com|org)[/:]({NAME})(?:/({NAME}))?", re.I)
SHORT = re.compile(rf"\b(?:github|gitlab|bitbucket):({NAME})/({NAME})", re.I)
SKILL = re.compile(r"\bskills\s+add\s+(\S+)")
OWNED = re.compile(r"([A-Za-z0-9_.$@-]*)/pdfblood(?![A-Za-z0-9_-])", re.I)


def problems(text: str, notices: bool = False) -> list[str]:
    """The wrong addresses in `text`. `notices` holds other projects' licences, with their links."""
    found, text = [], PAGES.sub("", text).replace(TAP, "")
    for match in [*HOSTED.finditer(text), *SHORT.finditer(text)]:
        owner, name = match[1], re.sub(r"(\.git)?\.?$", "", match[2] or "")
        if name.lower() == "pdfblood" or not notices:
            if not (owner == OWNER and name in ("", "pdfblood")) and f"{owner}/{name}" not in LINKED:
                found.append(match[0])
    for match in SKILL.finditer(text):
        if match[1].strip("`'\"").rstrip(".,;:)`'\"") != REPOSITORY:
            found.append(match[0])
    for match in OWNED.finditer(text):
        if match[1] != OWNER and match[1] not in DIRECTORIES:
            found.append(match[0])
    return found


def package_problems(text: str) -> list[str]:
    package = json.loads(text)
    return [f"{key} is {package.get(key)!r}, not {value!r}" for key, value in PACKAGE.items() if package.get(key) != value]


def self_test() -> None:
    for good in (
        f"npx skills add {REPOSITORY}", f"`npx skills add {REPOSITORY}`.", f"https://github.com/{REPOSITORY}.git", f"git@github.com:{REPOSITORY}.git",
        "[Blood](https://github.com/anomalyco/blood);", "build/pdfblood-0.1.0.tgz ./pdfblood skills/pdfblood/SKILL.md", f"https://github.com/{REPOSITORY}/issues",
        TAP, "https://www.npmjs.com/package/pdfblood", "https://img.shields.io/npm/v/pdfblood?color=8a0303",
    ):
        assert not problems(good), (good, problems(good))
    for bad in (
        "npx skills add someone/pdfblood", "npx skills add pdfblood", "see someone/pdfblood", "https://github.com/someone/pdfblood", "git@github.com:someone/pdfblood.git",
        "github:someone/pdfblood", "someone/tap/pdfblood", "https://raw.githubusercontent.com/someone/pdfblood/main/x", "https://github.com/someone/else", f"https://github.com/{OWNER}/other",
        f"https://github.com/{OWNER}s/pdfblood", f"npx skills add {REPOSITORY}s", "https://gitlab.com/someone/pdfblood",
        "https://www.npmjs.com/package/@someone/pdfblood", "https://www.npmjs.com/package/pdfblood-pro/pdfblood",
    ):
        assert problems(bad), bad
    assert problems("https://github.com/someone/pdfblood", notices=True) and not problems("https://github.com/someone/else", notices=True)
    assert package_problems("{}") and not package_problems(json.dumps(PACKAGE))


def main() -> None:
    self_test()
    files: dict[str, bytes] = {}
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z", "--", "*.md", "skills", "npm", "python", "packaging", "scripts/install.*", "scripts/package.sh", "scripts/package_files.py", "third_party"], cwd=ROOT, capture_output=True, check=True)
    for name in listed.stdout.decode().split("\0"):
        if name and (ROOT / name).is_file():
            files[name] = (ROOT / name).read_bytes()
    assert {"README.md", "skills/pdfblood/SKILL.md", "npm/package.json"} <= files.keys(), sorted(files)
    for archive in sys.argv[1:]:
        if archive.endswith((".whl", ".zip")):
            with zipfile.ZipFile(archive) as held:
                packed = {f"{archive}:{name}": held.read(name) for name in held.namelist()}
        else:
            with tarfile.open(archive) as tar:
                packed = {f"{archive}:{m.name}": tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
        assert packed, archive
        if archive.endswith(".tgz"):
            assert f"{archive}:package/package.json" in packed and f"{archive}:package/README.md" in packed, sorted(packed)
        files |= packed

    wrong = []
    for name, data in files.items():
        # a program holds the licences of others, and bytes that look like paths: only whole addresses count there
        program = b"\0" in data[:1024]
        text = data.decode("utf-8", "replace")
        if program:
            text = "\n".join(m[0] for m in HOSTED.finditer(text))
        notices = program or "THIRD_PARTY" in name or name.startswith("third_party/")
        wrong += [f"{name}: {p}" for p in problems(text, notices)]
        if name.endswith("package.json"):
            wrong += [f"{name}: {p}" for p in package_problems(text)]
    if not re.search(rf"npx (-y )?skills add {REPOSITORY}\b", files["README.md"].decode()):
        wrong.append("README.md does not say how to add the skill")
    if wrong:
        sys.exit("wrong addresses:\n  " + "\n  ".join(wrong))
    print(f"addresses: {len(files)} files, all {REPOSITORY}")


if __name__ == "__main__":
    main()
