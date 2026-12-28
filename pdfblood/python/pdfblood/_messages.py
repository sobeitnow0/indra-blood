"""What the program says on standard error, as exceptions and warnings."""

from __future__ import annotations

import re
import sys
import warnings
from typing import List, NamedTuple, Optional, Type


class PdfbloodError(Exception):
    """A file or a page that cannot be read.

    `code` is the program's name for the reason: `invalid_pdf`, `limit_exceeded`, `unsupported_feature`, `damaged_stream`,
    `io_error`, `encrypted`, `usage`, `bad_page_range`, `bad_crop`, `bad_value`, `output_exists`, or `internal_error` for a fault
    of pdfblood itself.
    `page` is the number of the page, or None when it is about the whole file.
    """

    def __init__(self, message: str, code: str = "internal_error", page: Optional[int] = None) -> None:
        super().__init__(message if page is None else f"page {page}: {message}")
        self.message = message
        self.code = code
        self.page = page

    def __reduce__(self) -> "tuple[Type[PdfbloodError], tuple[str, str, Optional[int]]]":
        return type(self), (self.message, self.code, self.page)


class PasswordError(PdfbloodError):
    """The file is encrypted, and there is no password or not the right one."""


class UsageError(PdfbloodError, ValueError):
    """A setting, a page number, a crop box or the value of a field that does not fit."""


class OutputExistsError(PdfbloodError, FileExistsError):
    """There is a file already where the output is to go; `overwrite=True` replaces it."""


class PdfbloodWarning(UserWarning):
    """Something to know about a file that was read completely."""


class PartialWarning(PdfbloodWarning):
    """Something is missing from what was read."""


class Message(NamedTuple):
    """One thing the program said about a file. `kind` is `error`, `warning` or `note`; `code` is empty but for errors."""

    kind: str
    code: str
    text: str


# the program writes one line for each, and nothing from a file can start one
LINE = re.compile(r"pdfblood: (error|warning|note)(?:\[([a-z0-9_]+)\])?: (.*)")
ABOUT_PAGES = re.compile(r"pages? [0-9][^:]*: ")

PASSWORD_WORDS = {
    "the document needs a password (set PDFBLOOD_PASSWORD)": "the document needs a password",
    "the password in PDFBLOOD_PASSWORD does not open the document": "the password does not open the document",
}


def parse(errors: bytes) -> List[Message]:
    found = []
    for line in errors.decode("utf-8", "replace").split("\n"):
        match = LINE.fullmatch(line.rstrip("\r"))
        if match:
            found.append(Message(match[1], match[2] or "", match[3]))
    return found


def is_about_pages(message: Message) -> bool:
    return ABOUT_PAGES.match(message.text) is not None


def error_of(code: str, text: str, page: Optional[int] = None) -> PdfbloodError:
    if code == "encrypted":
        for words, better in PASSWORD_WORDS.items():
            text = text.replace(words, better)
        return PasswordError(text, code, page)
    if code == "output_exists":
        return OutputExistsError(text.replace("--force replaces it", "overwrite=True replaces it"), code, page)
    if code in ("usage", "bad_page_range", "bad_crop", "bad_value"):
        return UsageError(text, code, page)
    return PdfbloodError(text, code, page)


def error_of_all(messages: List[Message], status: int) -> PdfbloodError:
    """One exception for a run that gave nothing, with all its reasons, such as each value of a form that was not accepted."""
    errors = [m for m in messages if m.kind == "error"]
    if not errors:
        return PdfbloodError(f"pdfblood ended with status {status} and did not say why")
    return error_of(errors[0].code, "; ".join(m.text for m in errors))


def warn(message: Message) -> None:
    """A Python warning that names the line of the caller, not one of this package."""
    level = 1
    frame = sys._getframe()
    inside = __name__.rpartition(".")[0]
    while frame.f_back is not None and frame.f_globals.get("__name__", "").rpartition(".")[0] == inside:
        frame = frame.f_back
        level += 1
    warnings.warn(message.text, PartialWarning if message.kind == "error" else PdfbloodWarning, stacklevel=level)
