"""New files from old ones: merge, split, rotate, select pages, take out images, read and fill forms.

Each function is one run of the program. A source is never changed. Without an output the result comes as bytes.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import tempfile
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union, cast, overload

from ._document import MOST_RANGES, Source, read_source, spec_of
from ._messages import Message, UsageError, error_of_all, parse, warn
from ._program import Running
from ._types import Form, ImageData, ImageFile, PartData, PartFile

StrPath = Union[str, "os.PathLike[str]"]
PageSpec = Union[int, str, Iterable[int]]
"""One page, numbers of pages from 1, or what the command takes, such as `"1-3,8-"`."""


def _pages(pages: PageSpec) -> str:
    if isinstance(pages, str):
        return pages
    numbers = [pages] if isinstance(pages, int) else list(pages)
    if not numbers:
        raise UsageError("pages takes the numbers of one or more pages, from 1", "bad_page_range")
    spec, held = spec_of(numbers)
    if len(held) != len(numbers):
        raise UsageError(f"more than {MOST_RANGES} separate ranges of pages in one call", "bad_page_range")
    return spec


class _Run:
    """One run: its sources as arguments, and a private folder, made when needed and gone afterwards."""

    def __init__(self, password: Optional[str]) -> None:
        self.password = password
        self.input: Optional[bytes] = None
        self.folder: Optional[str] = None

    def __enter__(self) -> "_Run":
        return self

    def __exit__(self, *_: object) -> None:
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)

    def place(self, name: str) -> str:
        """A path in the folder, which nobody else can look into."""
        if self.folder is None:
            self.folder = tempfile.mkdtemp(prefix="pdfblood-")
        return os.path.join(self.folder, name)

    def hold(self, data: bytes, name: str) -> str:
        path = self.place(name)
        with open(path, "wb") as file:
            file.write(data)
        return path

    def source(self, source: Source, number: int = 1) -> str:
        path, data = read_source(source)
        if path is not None:
            return path
        assert data is not None
        # standard input can be named once; what comes after goes through a file
        if self.input is None:
            self.input = data
            return "-"
        return self.hold(data, f"bytes-{number}.pdf")

    def __call__(self, *arguments: str) -> Tuple[bytes, List[Message]]:
        running = Running(arguments, self.input, self.password)
        try:
            out, errors, status = running.finish()
        except BaseException:
            _end(running)
            raise
        messages = parse(errors)
        if self.folder is not None:
            inside = self.folder + os.sep
            messages = [m._replace(text=m.text.replace(inside, "")) for m in messages]
        # 6: something is missing, and the messages say what
        if status not in (0, 6) or (status == 6 and not out):
            raise error_of_all(messages, status)
        return out, messages


def _end(running: Running) -> None:
    """Asks the program to end, so that it can take back what it has begun to write."""
    running.process.terminate()
    try:
        running.process.wait(5)
    except subprocess.TimeoutExpired:
        pass
    running.stop()


def _tell(messages: Iterable[Message]) -> None:
    for message in dict.fromkeys(messages):
        warn(message)


def _write(run: _Run, arguments: Sequence[str], output: Optional[StrPath], overwrite: bool) -> Union[bytes, pathlib.Path]:
    """Runs a command that makes one PDF."""
    if output is None:
        out, messages = run(*arguments, "-o", "-")
        _tell(messages)
        return out
    path = os.path.abspath(output)
    _, messages = run(*arguments, "-o", path, "--json", *(["--force"] if overwrite else []))
    _tell(messages)
    return pathlib.Path(output)


def _folder(directory: StrPath) -> str:
    return os.path.abspath(directory)


@overload
def merge(sources: Iterable[Union[Source, Tuple[Source, PageSpec]]], output: None = None, *, password: Optional[str] = None, overwrite: bool = False) -> bytes: ...


@overload
def merge(sources: Iterable[Union[Source, Tuple[Source, PageSpec]]], output: StrPath, *, password: Optional[str] = None, overwrite: bool = False) -> pathlib.Path: ...


def merge(sources: Iterable[Union[Source, Tuple[Source, PageSpec]]], output: Optional[StrPath] = None, *, password: Optional[str] = None, overwrite: bool = False) -> Union[bytes, pathlib.Path]:
    """One PDF of several. A source is a path, bytes or a file object, or a pair of one and its pages: `("a.pdf", "2-9")`."""
    if isinstance(sources, (str, bytes, bytearray, memoryview, os.PathLike)) or hasattr(sources, "read"):
        raise TypeError("merge takes a list of files")
    with _Run(password) as run:
        arguments = ["merge"]
        for number, one in enumerate(sources, 1):
            source, pages = one if isinstance(one, tuple) else (one, None)
            arguments.append(run.source(source, number))
            if pages is not None:
                arguments += ["--pages", _pages(pages)]
        return _write(run, arguments, output, overwrite)


@overload
def rotate(source: Source, by: int, output: None = None, *, pages: Optional[PageSpec] = None, password: Optional[str] = None, overwrite: bool = False) -> bytes: ...


@overload
def rotate(source: Source, by: int, output: StrPath, *, pages: Optional[PageSpec] = None, password: Optional[str] = None, overwrite: bool = False) -> pathlib.Path: ...


def rotate(source: Source, by: int, output: Optional[StrPath] = None, *, pages: Optional[PageSpec] = None, password: Optional[str] = None, overwrite: bool = False) -> Union[bytes, pathlib.Path]:
    """Turns pages clockwise by 90, 180 or 270 degrees, on top of the turn they have: all of them, or `pages`."""
    with _Run(password) as run:
        arguments = ["rotate", run.source(source), "--by", str(by)]
        if pages is not None:
            arguments += ["--pages", _pages(pages)]
        return _write(run, arguments, output, overwrite)


@overload
def select_pages(source: Source, output: None = None, *, keep: Optional[PageSpec] = None, drop: Optional[PageSpec] = None, password: Optional[str] = None, overwrite: bool = False) -> bytes: ...


@overload
def select_pages(source: Source, output: StrPath, *, keep: Optional[PageSpec] = None, drop: Optional[PageSpec] = None, password: Optional[str] = None, overwrite: bool = False) -> pathlib.Path: ...


def select_pages(
    source: Source, output: Optional[StrPath] = None, *, keep: Optional[PageSpec] = None, drop: Optional[PageSpec] = None, password: Optional[str] = None, overwrite: bool = False
) -> Union[bytes, pathlib.Path]:
    """A PDF with the pages of `keep`, in that order, or with all but those of `drop`."""
    if (keep is None) == (drop is None):
        raise UsageError("select_pages takes one of keep and drop", "usage")
    chosen = ["--keep", _pages(keep)] if keep is not None else ["--drop", _pages(cast(PageSpec, drop))]
    with _Run(password) as run:
        return _write(run, ["pages", run.source(source), *chosen], output, overwrite)


@overload
def split(
    source: Source, directory: None = None, *, every: Optional[int] = None, ranges: Optional[Iterable[Union[str, Tuple[int, int]]]] = None, bookmarks: bool = False,
    pages: Optional[PageSpec] = None, password: Optional[str] = None, overwrite: bool = False,
) -> List[PartData]: ...  # fmt: skip


@overload
def split(
    source: Source, directory: StrPath, *, every: Optional[int] = None, ranges: Optional[Iterable[Union[str, Tuple[int, int]]]] = None, bookmarks: bool = False,
    pages: Optional[PageSpec] = None, password: Optional[str] = None, overwrite: bool = False,
) -> List[PartFile]: ...  # fmt: skip


def split(
    source: Source,
    directory: Optional[StrPath] = None,
    *,
    every: Optional[int] = None,
    ranges: Optional[Iterable[Union[str, Tuple[int, int]]]] = None,
    bookmarks: bool = False,
    pages: Optional[PageSpec] = None,
    password: Optional[str] = None,
    overwrite: bool = False,
) -> Union[List[PartData], List[PartFile]]:
    """One PDF for each page, for `every` so many pages, for each of `ranges` (`["1-3", (4, 9)]`), or for each bookmark at the
    top. With a directory each part has the path of its file in `output`; without one its bytes are in `data`."""
    arguments: List[str] = []
    if every is not None:
        arguments += ["--every", str(every)]
    if ranges is not None:
        items = [ranges] if isinstance(ranges, str) else ranges
        arguments += ["--ranges", ",".join(one if isinstance(one, str) else f"{one[0]}-{one[1]}" for one in items)]
    if bookmarks:
        arguments.append("--bookmarks")
    if pages is not None:
        arguments += ["--pages", _pages(pages)]
    with _Run(password) as run:
        into = run.place("parts") if directory is None else _folder(directory)
        out, messages = run("split", run.source(source), *arguments, "-o", into, "--json", *(["--force"] if overwrite else []))
        parts = cast(List[Dict[str, Any]], json.loads(out)["files"])
        _results(parts, "output", into, directory)
    _tell(messages)
    return cast(Union[List[PartData], List[PartFile]], parts)


@overload
def extract_images(source: Source, directory: None = None, *, pages: Optional[PageSpec] = None, min_size: Union[int, Tuple[int, int], None] = None, password: Optional[str] = None, overwrite: bool = False) -> List[ImageData]: ...


@overload
def extract_images(source: Source, directory: StrPath, *, pages: Optional[PageSpec] = None, min_size: Union[int, Tuple[int, int], None] = None, password: Optional[str] = None, overwrite: bool = False) -> List[ImageFile]: ...


def extract_images(
    source: Source,
    directory: Optional[StrPath] = None,
    *,
    pages: Optional[PageSpec] = None,
    min_size: Union[int, Tuple[int, int], None] = None,
    password: Optional[str] = None,
    overwrite: bool = False,
) -> Union[List[ImageData], List[ImageFile]]:
    """The pictures that the pages draw, each once, as PNG, JPEG or JPEG 2000. With a directory each has the path of its file in
    `path`; without one its bytes are in `data`. Either is None for a picture that could not be read: `error` says why."""
    arguments: List[str] = []
    if pages is not None:
        arguments += ["--pages", _pages(pages)]
    if min_size is not None:
        arguments += ["--min-size", str(min_size) if isinstance(min_size, int) else f"{min_size[0]}x{min_size[1]}"]
    with _Run(password) as run:
        into = run.place("images") if directory is None else _folder(directory)
        out, messages = run("images", run.source(source), *arguments, "-o", into, "--json", *(["--force"] if overwrite else []))
        images = cast(List[Dict[str, Any]], json.loads(out)["images"])
        _results(images, "path", into, directory)
    _tell(messages)
    return cast(Union[List[ImageData], List[ImageFile]], images)


def _results(found: List[Dict[str, Any]], key: str, into: str, directory: Optional[StrPath]) -> None:
    """The files as the caller named their directory, or what is in them."""
    for one in found:
        path = one.pop(key)
        if path is not None:
            # in the JSON, odd characters of the caller's own directory are written as escapes
            path = os.path.join(into, os.path.basename(path))
        if directory is None:
            one["data"] = None if path is None else pathlib.Path(path).read_bytes()
        else:
            one[key] = None if path is None else pathlib.Path(directory, os.path.basename(path))


def read_form(source: Source, *, password: Optional[str] = None) -> Form:
    """The fields of a form with their values and what they take."""
    with _Run(password) as run:
        out, messages = run("form", run.source(source), "--json")
    _tell(messages)
    return cast(Form, json.loads(out))


@overload
def fill_form(
    source: Source, values: Optional[Mapping[str, object]] = None, output: None = None, *, font: Optional[StrPath] = None, flatten: bool = False,
    password: Optional[str] = None, overwrite: bool = False,
) -> bytes: ...  # fmt: skip


@overload
def fill_form(
    source: Source, values: Optional[Mapping[str, object]], output: StrPath, *, font: Optional[StrPath] = None, flatten: bool = False,
    password: Optional[str] = None, overwrite: bool = False,
) -> pathlib.Path: ...  # fmt: skip


def fill_form(
    source: Source,
    values: Optional[Mapping[str, object]] = None,
    output: Optional[StrPath] = None,
    *,
    font: Optional[StrPath] = None,
    flatten: bool = False,
    password: Optional[str] = None,
    overwrite: bool = False,
) -> Union[bytes, pathlib.Path]:
    """Fills the fields of a form: `{"name": "Ada", "agree": True, "days": ["Mon", "Wed"]}`, or what `read_form` gave, with other
    values in it. All values are accepted or nothing is written. `font` is a TrueType file for letters that the form's fonts do
    not have. `flatten` makes the fields part of the page; it needs no values."""
    arguments: List[str] = []
    if flatten:
        arguments.append("--flatten")
    if font is not None:
        arguments += ["--font", os.path.abspath(font)]
    with _Run(password) as run:
        file = run.source(source)
        if values is not None:
            # not as arguments, which every user of the computer can read
            data = json.dumps(values).encode()
            if run.input is None:
                run.input = data
                arguments += ["--fill", "-"]
            else:
                arguments += ["--fill", run.hold(data, "values.json")]
        return _write(run, ["form", file, *arguments], output, overwrite)
