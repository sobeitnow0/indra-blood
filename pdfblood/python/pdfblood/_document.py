"""An open PDF and its pages."""

from __future__ import annotations

import io
import json
import os
import stat
import threading
import weakref
from bisect import bisect_right
from collections import OrderedDict, deque
from itertools import chain
from typing import IO, Any, Deque, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Set, Tuple, Union, cast, overload

from ._messages import Message, PasswordError, PdfbloodError, UsageError, error_of, is_about_pages, parse, warn
from ._program import Running
from ._types import Char, Info, Inspection, PageInspection, Table, TableSettings, Word

Source = Union[str, "os.PathLike[str]", bytes, bytearray, memoryview, IO[bytes]]
"""A path, the bytes of a file, or a file object opened in binary mode."""

Box = Tuple[float, float, float, float]
Key = Tuple[str, ...]

# A program that reads on ahead of the caller is stopped by its full pipe after some pages, and holds some 10 MB. Text,
# tables, words and one more side by side are usual; more are not worth keeping.
MOST_STREAMS = 4
MOST_KEPT = 16
# Windows allows 32767 characters for all arguments, and a range takes at most 16: two numbers up to 2000000 and two marks.
MOST_RANGES = 1500


class _Record:
    """What the program gave for one page: one line of its JSON."""

    def __init__(self, number: int, line: bytes, value: Dict[str, Any], after_previous: bool) -> None:
        self.number = number
        self.line = line
        self._value: Optional[Dict[str, Any]] = value
        # the page before was read in the same run, so that a table that goes on from there was noticed
        self.after_previous = after_previous

    def value(self) -> Dict[str, Any]:
        """A new copy each time: callers may change what they get."""
        value, self._value = self._value, None
        return cast(Dict[str, Any], json.loads(self.line)) if value is None else value


class _Stream:
    """The program going through pages in order."""

    def __init__(self, running: Running, numbers: Iterable[int]) -> None:
        self.running = running
        self.pending: Deque[int] = deque(numbers)
        self.before = 0


class _Slot:
    """The last page asked for with one command and its options, and the program that reads on from there."""

    def __init__(self) -> None:
        self.last = 0
        self.record: Optional[_Record] = None
        self.stream: Optional[_Stream] = None


def spec_of(numbers: Iterable[int]) -> Tuple[str, List[int]]:
    """`1-3,7` and the numbers it holds: all of them, or as many as fit in one argument."""
    ranges: List[List[int]] = []
    held = []
    for n in numbers:
        if ranges and ranges[-1][1] == n - 1:
            ranges[-1][1] = n
        elif len(ranges) == MOST_RANGES:
            break
        else:
            ranges.append([n, n])
        held.append(n)
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges), held


def _stop_all(live: Set[Running]) -> None:
    while live:
        live.pop().stop()


class _File:
    """Runs the program on one file, and keeps what is needed to do that seldom."""

    def __init__(self, path: Optional[str], data: Optional[bytes], password: Optional[str], options: Sequence[str]) -> None:
        self.path = path
        self.data = data
        self.password = password
        self.options = list(options)
        self.numbers: Sequence[int] = ()
        self.closed = False
        self.messages: List[Message] = []
        self.lock = threading.RLock()
        self.slots: "OrderedDict[Key, _Slot]" = OrderedDict()
        self.live: Set[Running] = set()
        self._stopper = weakref.finalize(self, _stop_all, self.live)

    def start(self, command: Sequence[str]) -> Running:
        if self.closed:
            raise ValueError("the PDF is closed")
        file = "-" if self.path is None else self.path
        running = Running([*command, *self.options, "--", file], self.data, self.password)
        self.live.add(running)
        return running

    def end(self, running: Running) -> Tuple[bytes, List[Message], int]:
        try:
            rest, errors, status = running.finish()
        except BaseException:
            running.stop()
            raise
        finally:
            self.live.discard(running)
        return rest, parse(errors), status

    def tell(self, messages: Iterable[Message]) -> None:
        """Keeps what is new, and passes it on as warnings."""
        with self.lock:
            new = [m for m in dict.fromkeys(messages) if m not in self.messages]
            self.messages += new
        for message in new:
            warn(message)

    def whole(self, command: Sequence[str]) -> bytes:
        """The output for the pages of this file in one piece."""
        with self.lock:
            out, messages, status = self.end(self.start(command))
        # 6: something is missing, and the messages say what
        if status not in (0, 6) or (not out and any(m.kind == "error" for m in messages)):
            raise _failure(messages, status)
        self.tell(messages)
        return out

    def page(self, key: Key, number: int, after_previous: bool = False) -> _Record:
        """The record of one page. With `after_previous`, one that knows how the page before ended."""
        told: List[Message] = []
        with self.lock:
            if self.closed:
                raise ValueError("the PDF is closed")
            slot = self.slots.setdefault(key, _Slot())
            self.slots.move_to_end(key)
            record = slot.record
            if record is None or record.number != number or (after_previous and not record.after_previous):
                try:
                    record = self._read(slot, key, number, after_previous, told)
                except BaseException:
                    self._drop(slot)
                    raise
                slot.record, slot.last = record, number
            self._trim()
        self.tell(told)
        return record

    def _read(self, slot: _Slot, key: Key, number: int, after_previous: bool, told: List[Message]) -> _Record:
        stream = slot.stream
        # a table that goes on from the page before is only noticed by who has read that one
        previous = number > 1 and (after_previous or (key[0] == "tables" and self._follows(number - 1, number)))
        if stream is None or stream.pending[0] != number or (after_previous and stream.before != number - 1):
            self._drop(slot)
            # One page is read by itself. Whoever asks for the next one too gets a program that reads on; so does everyone
            # for Markdown, which looks over the whole file for its headings before the first page.
            on = key[0] == "markdown" or (slot.last > 0 and self._follows(slot.last, number))
            back = previous and (on or after_previous)
            wanted = self._from(number) if on else iter([number])
            spec, held = spec_of(chain([number - 1], wanted) if back else wanted)
            stream = _Stream(self.start([key[0], "--jsonl", *key[1:], "--pages", spec]), held)
            slot.stream = stream
            if back:
                self._next(slot, stream, told)
                # what is wrong with that page was said when it was asked for, or will be
                told.clear()
        return self._next(slot, stream, told)

    def _next(self, slot: _Slot, stream: _Stream, told: List[Message]) -> _Record:
        number = stream.pending.popleft()
        line = stream.running.output.readline()
        value: Dict[str, Any] = {}
        if line.endswith(b"\n"):
            value = json.loads(line)
        if value.get("page") != number:
            _, messages, status = self.end(stream.running)
            slot.stream = None
            problem = value.get("error")
            if problem:
                raise error_of(problem["code"], problem["message"])
            raise _failure(messages, status)
        problem = value["error"]
        # without a result there is an exception to say it
        if problem and value["result"] is not None:
            told.append(Message("error", problem["code"], f"page {number}: {problem['message']}"))
        record = _Record(number, line, value, number == 1 or stream.before == number - 1)
        stream.before = number
        if not stream.pending:
            _, messages, _ = self.end(stream.running)
            slot.stream = None
            # the troubles of single pages came with their records
            told += [m for m in messages if m.kind != "error" or not is_about_pages(m)]
        return record

    def _follows(self, a: int, b: int) -> bool:
        """Whether `b` comes right after `a` among the pages of this file that were asked for."""
        at = bisect_right(self.numbers, a)
        return at > 0 and self.numbers[at - 1] == a and at < len(self.numbers) and self.numbers[at] == b

    def _from(self, number: int) -> Iterator[int]:
        for at in range(bisect_right(self.numbers, number - 1), len(self.numbers)):
            yield self.numbers[at]

    def _drop(self, slot: _Slot) -> None:
        if slot.stream is not None:
            running, slot.stream = slot.stream.running, None
            running.stop()
            self.live.discard(running)

    def _trim(self) -> None:
        reading = [slot for slot in self.slots.values() if slot.stream is not None]
        for slot in reading[: max(0, len(reading) - MOST_STREAMS)]:
            self._drop(slot)
        while len(self.slots) > MOST_KEPT:
            self._drop(self.slots.popitem(last=False)[1])

    def forget(self, number: int) -> None:
        with self.lock:
            for slot in self.slots.values():
                if slot.last == number:
                    slot.record = None

    def close(self) -> None:
        with self.lock:
            self.closed = True
            _stop_all(self.live)
            self.slots.clear()
            self.data = None


def _failure(messages: List[Message], status: int) -> PdfbloodError:
    for message in reversed(messages):
        if message.kind == "error":
            return error_of(message.code, message.text)
    return PdfbloodError(f"pdfblood ended with status {status} and did not say why", "internal_error")


def _value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int)):
        return str(value)
    if isinstance(value, Iterable):
        return ",".join(_value(v) for v in value)
    try:
        return repr(float(cast(float, value)))
    except (TypeError, ValueError):
        raise UsageError(f"{value!r} is not a number", "usage") from None


def _settings(settings: Mapping[str, object]) -> Key:
    out: List[str] = []
    for name, value in settings.items():
        if value is not None:
            out += ["--set", f"{name}={_value(value)}"]
    return tuple(out)


class Page:
    """One page. It holds no content: each call reads what it gives, and the last result of each kind is kept."""

    def __init__(self, file: _File, number: int, crop: Optional[Box] = None) -> None:
        self._file = file
        self._crop = crop
        self.page_number = number

    def __repr__(self) -> str:
        return f"<Page:{self.page_number}>"

    def _get(self, command: str, *options: str) -> Any:
        crop = () if self._crop is None else ("--crop", _value(self._crop))
        record = self._file.page((command, *options, *crop), self.page_number)
        return self._result(record.value())

    def _result(self, value: Dict[str, Any]) -> Any:
        if value["result"] is None:
            raise error_of(value["error"]["code"], value["error"]["message"], self.page_number)
        return value["result"]

    def _size(self) -> Dict[str, Any]:
        return cast(Dict[str, Any], self._result(self._file.page(("info",), self.page_number).value()))

    @property
    def bbox(self) -> Box:
        """x0, top, x1, bottom."""
        if self._crop is not None:
            return self._crop
        size = self._size()
        return (0.0, 0.0, size["width"], size["height"])

    @property
    def width(self) -> float:
        box = self.bbox
        return box[2] - box[0]

    @property
    def height(self) -> float:
        box = self.bbox
        return box[3] - box[1]

    @property
    def rotation(self) -> int:
        return cast(int, self._size()["rotation"])

    def crop(self, bbox: Sequence[float]) -> "Page":
        """The part of the page inside x0, top, x1, bottom. Characters on its edge belong to it."""
        x0, top, x1, bottom = (float(v) for v in bbox)
        return Page(self._file, self.page_number, (x0, top, x1, bottom))

    def extract_text(
        self,
        x_tolerance: Optional[float] = None,
        y_tolerance: Optional[float] = None,
        layout: bool = False,
        x_density: Optional[float] = None,
        y_density: Optional[float] = None,
        *,
        x_tolerance_ratio: Optional[float] = None,
        keep_blank_chars: Optional[bool] = None,
        use_text_flow: Optional[bool] = None,
        split_at_punctuation: Union[bool, str, None] = None,
        expand_ligatures: Optional[bool] = None,
    ) -> str:
        """The text of the page, in reading order; with `layout`, laid out as on the page."""
        settings = {
            "x_tolerance": x_tolerance,
            "y_tolerance": y_tolerance,
            "x_density": x_density,
            "y_density": y_density,
            "x_tolerance_ratio": x_tolerance_ratio,
            "keep_blank_chars": keep_blank_chars,
            "use_text_flow": use_text_flow,
            "split_at_punctuation": split_at_punctuation,
            "expand_ligatures": expand_ligatures,
        }
        return cast(str, self._get("text", *(["--layout"] if layout else []), *_settings(settings)))

    def extract_words(
        self,
        x_tolerance: Optional[float] = None,
        y_tolerance: Optional[float] = None,
        keep_blank_chars: Optional[bool] = None,
        use_text_flow: Optional[bool] = None,
        *,
        x_tolerance_ratio: Optional[float] = None,
        split_at_punctuation: Union[bool, str, None] = None,
        expand_ligatures: Optional[bool] = None,
    ) -> List[Word]:
        """The words of the page with their boxes."""
        settings = {
            "x_tolerance": x_tolerance,
            "y_tolerance": y_tolerance,
            "keep_blank_chars": keep_blank_chars,
            "use_text_flow": use_text_flow,
            "x_tolerance_ratio": x_tolerance_ratio,
            "split_at_punctuation": split_at_punctuation,
            "expand_ligatures": expand_ligatures,
        }
        return cast(List[Word], self._get("words", *_settings(settings)))

    def extract_tables(self, table_settings: Optional[TableSettings] = None) -> List[Table]:
        """The tables of the page, each a list of rows."""
        return cast(List[Table], self._get("tables", *_settings(table_settings or {})))

    def extract_table(self, table_settings: Optional[TableSettings] = None) -> Optional[Table]:
        """The table with the most cells, the first of them when several have as many; None when there is none."""
        tables = self.extract_tables(table_settings)
        return max(tables, key=lambda table: sum(cell is not None for row in table for cell in row), default=None)

    @property
    def continues_page(self) -> Optional[int]:
        """The number of the page before, when the first table of this one goes on from its last."""
        return cast(Optional[int], self._file.page(("tables",), self.page_number, after_previous=True).value().get("continues_page"))

    def extract_markdown(self, table_settings: Optional[TableSettings] = None) -> str:
        """Headings, paragraphs, lists and tables as Markdown."""
        return cast(str, self._get("markdown", *_settings(table_settings or {})))

    @property
    def chars(self) -> List[Char]:
        """The characters of the page with their boxes."""
        return cast(List[Char], self._get("chars"))

    def inspect(self, look: bool = False) -> PageInspection:
        """What the page holds: text, a scan, both or nothing, and what needs OCR. `look` looks into the pictures too.
        It is about the whole page, also when that is cropped."""
        value = self._file.page(("inspect", "--look") if look else ("inspect",), self.page_number).value()
        found = {"page": self.page_number, **self._result(value)}
        if value["error"]:
            found["error"] = value["error"]
        return cast(PageInspection, found)

    def flush_cache(self) -> None:
        """Forgets the results that are kept of this page."""
        self._file.forget(self.page_number)

    close = flush_cache


class Pages(Sequence[Page]):
    """The pages of a file, or those that `open` was asked for."""

    def __init__(self, file: _File) -> None:
        self._file = file

    def __len__(self) -> int:
        return len(self._file.numbers)

    @overload
    def __getitem__(self, index: int) -> Page: ...

    @overload
    def __getitem__(self, index: slice) -> List[Page]: ...

    def __getitem__(self, index: Union[int, slice]) -> Union[Page, List[Page]]:
        if isinstance(index, slice):
            return [Page(self._file, n) for n in self._file.numbers[index]]
        return Page(self._file, self._file.numbers[index])

    def __repr__(self) -> str:
        return f"<Pages: {len(self)}>"


class PDF:
    """An open PDF. Close it, or use it in a `with` statement, so that nothing reads on in the background."""

    def __init__(self, file: _File, info: Info) -> None:
        self._file = file
        self.page_count: int = info["page_count"]
        """The pages of the file, whatever `open` was asked for."""
        self.encrypted: bool = info["encrypted"]
        self.pages = Pages(file)

    def __repr__(self) -> str:
        return f"<PDF: {'bytes' if self._file.path is None else self._file.path}, {self.page_count} pages>"

    def __enter__(self) -> "PDF":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._file.close()

    @property
    def messages(self) -> List[Message]:
        """All that was said about the file so far, in order; each was a warning too."""
        return list(self._file.messages)

    def _command(self, *command: str) -> bytes:
        pages: List[str] = []
        if len(self._file.numbers) != self.page_count:
            spec, held = spec_of(self._file.numbers)
            if len(held) != len(self._file.numbers):
                raise UsageError("too many separate pages for one call; ask page by page", "usage")
            pages = ["--pages", spec]
        return self._file.whole([*command, *pages])

    def info(self) -> Info:
        """The size and rotation of every page, and whether it has text."""
        return cast(Info, json.loads(self._command("info", "--json")))

    def inspect(self, look: bool = False) -> Inspection:
        """What every page holds, and which need OCR. `look` looks into the pictures too, which is slower."""
        return cast(Inspection, json.loads(self._command("inspect", "--json", *(["--look"] if look else []))))

    def extract_markdown(self, table_settings: Optional[TableSettings] = None) -> str:
        """All pages as one Markdown text, with a `<!-- page 2 -->` before each page after the first."""
        return self._command("markdown", *_settings(table_settings or {})).decode("utf-8")


def read_source(source: Source) -> Tuple[Optional[str], Optional[bytes]]:
    """The full path of a file that can be read, or the bytes."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        return None, bytes(source)
    if isinstance(source, (str, os.PathLike)):
        # later calls read the file again, wherever the caller has gone meanwhile
        path = os.path.abspath(source)
        with io.open(path, "rb") as file:
            # a pipe can be read only once
            if stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                return path, None
            return None, file.read()
    if source.seekable():
        source.seek(0)
    data = source.read()
    if not isinstance(data, bytes):
        raise TypeError("the file object gives text; open it in binary mode")
    return None, data


def open(  # noqa: A001 - the name that callers know
    path_or_fp: Source,
    *,
    pages: Optional[Iterable[int]] = None,
    password: Optional[str] = None,
    compat: Optional[str] = None,
    max_memory: Union[int, str, None] = None,
) -> PDF:
    """Opens a PDF: a path, the bytes of a file, or a file object opened in binary mode.

    `pages`       numbers of the pages to read, from 1; all of them without it.
    `password`    for encrypted files. The environment variable of the command, PDFBLOOD_PASSWORD, is not looked at.
    `compat`      `"pdfplumber"` gives what pdfplumber gives, or rule names, comma separated.
    `max_memory`  the most memory to use for this file, such as `"512M"`.
    """
    path, data = read_source(path_or_fp)
    options: List[str] = []
    if compat is not None:
        options += ["--compat", compat]
    if max_memory is not None:
        options += ["--max-memory", str(max_memory)]
    opened = _File(path, data, password, options)
    try:
        wanted = None if pages is None else sorted(set(pages))
        if wanted is not None and (not wanted or wanted[0] < 1):
            raise UsageError("pages takes the numbers of one or more pages, from 1", "bad_page_range")
        first = wanted[0] if wanted else 1
        info = cast(Info, json.loads(opened.whole(["info", "--json", "--pages", str(first)])))
        if info["page_count"] is None:
            # `info` only says that it is encrypted; the others say why they cannot open it
            opened.page(("text",), first)
            raise PasswordError("the document cannot be opened", "encrypted")
        if not info["pages"]:
            why = info.get("error")
            raise error_of(why["code"], why["message"]) if why else PdfbloodError("no page could be read")
        if wanted and wanted[-1] > info["page_count"]:
            raise UsageError(f"there is no page {wanted[-1]}: the document has {info['page_count']} pages", "bad_page_range")
        opened.numbers = range(1, info["page_count"] + 1) if wanted is None else wanted
        # the first page is known now
        result: Dict[str, Any] = dict(info["pages"][0])
        problem = result.pop("error", None)
        value = {"page": result.pop("page"), "result": result or None, "error": problem}
        slot = opened.slots.setdefault(("info",), _Slot())
        slot.record, slot.last = _Record(first, json.dumps(value).encode(), value, False), first
    except BaseException:
        opened.close()
        raise
    return PDF(opened, info)
