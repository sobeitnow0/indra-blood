"""Finds the pdfblood program of this package and runs it."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from typing import IO, Dict, Iterator, List, Optional, Sequence, Tuple

NAME = "pdfblood.exe" if os.name == "nt" else "pdfblood"
# without it, a program without a console would show one for a moment
FLAGS: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_found: Optional[str] = None


def _candidates() -> Iterator[str]:
    here = os.path.dirname(os.path.abspath(__file__))
    site = os.path.dirname(here)
    # the installer wrote down where it put each file, whatever the kind of installation
    from . import __version__

    try:
        with open(os.path.join(site, f"pdfblood-{__version__}.dist-info", "RECORD"), encoding="utf-8") as record:
            for line in record:
                path = line.split(",")[0].strip('"')
                if path.replace("\\", "/").rpartition("/")[2] == NAME:
                    yield os.path.normpath(os.path.join(site, path))
    except OSError:
        pass
    # pip install --target
    yield os.path.join(site, "bin", NAME)
    import sysconfig

    yield os.path.join(sysconfig.get_path("scripts"), NAME)


def find_program() -> str:
    """The path of the program. `PDFBLOOD_BINARY` in the environment names another one."""
    global _found
    named = os.environ.get("PDFBLOOD_BINARY")
    if named:
        return named
    if _found is None:
        looked = []
        for path in _candidates():
            looked.append(path)
            if os.path.isfile(path):
                _found = path
                break
        else:
            raise FileNotFoundError(
                "the pdfblood program is not where pip puts it (looked for " + ", ".join(dict.fromkeys(looked)) + "); "
                "install the package again: python -m pip install --force-reinstall pdfblood"
            )
    return _found


def environment(password: Optional[str]) -> Dict[str, str]:
    """The password goes through the environment: the arguments of a process can be read by every user."""
    env = dict(os.environ)
    env.pop("PDFBLOOD_PASSWORD", None)
    if password:
        env["PDFBLOOD_PASSWORD"] = password
    return env


class Running:
    """The program at work on one file. Its output is read as it comes; what it says on standard error is kept."""

    def __init__(self, arguments: Sequence[str], data: Optional[bytes], password: Optional[str]) -> None:
        self.process = subprocess.Popen(
            [find_program(), *arguments],
            stdin=subprocess.DEVNULL if data is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment(password),
            creationflags=FLAGS,
        )
        assert self.process.stdout is not None and self.process.stderr is not None
        self.output: IO[bytes] = self.process.stdout
        self._errors: List[bytes] = []
        # a pipe that nobody reads would stop the program once it is full
        self._reader = threading.Thread(target=_drain, args=(self.process.stderr, self._errors), daemon=True)
        self._reader.start()
        if data is not None:
            assert self.process.stdin is not None
            # the program reads all of it before it writes anything
            try:
                self.process.stdin.write(data)
                self.process.stdin.close()
            except OSError:
                # it ended early, and says why; closing again would raise again
                try:
                    self.process.stdin.close()
                except OSError:
                    pass

    def finish(self) -> Tuple[bytes, bytes, int]:
        """The rest of the output, what was said on standard error, and the exit status."""
        rest = self.output.read()
        self.output.close()
        self._reader.join()
        return rest, b"".join(self._errors), self.process.wait()

    def stop(self) -> None:
        """Ends it, whatever it is doing. Safe to call twice, and after `finish`."""
        if self.process.poll() is None:
            self.process.kill()
        self.output.close()
        # its second process sees within milliseconds that the first is gone; then the thread that reads its errors ends too
        self.process.wait()


def _drain(pipe: IO[bytes], into: List[bytes]) -> None:
    with pipe:
        for part in iter(lambda: pipe.read(65536), b""):
            into.append(part)


def main() -> int:
    """`python -m pdfblood`: the command itself."""
    arguments = [find_program(), *sys.argv[1:]]
    env = dict(os.environ)
    # the commands it offers have to start it the same way
    env.setdefault("PDFBLOOD_COMMAND", "python3 -m pdfblood")
    if os.name != "nt":
        sys.stdout.flush()
        os.execve(arguments[0], arguments, env)
    return subprocess.call(arguments, env=env)
