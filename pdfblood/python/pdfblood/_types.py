"""The shapes of what comes out. All of them are plain dictionaries and lists, as the program's JSON has them."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Sequence, TypedDict, Union

Table = List[List[Optional[str]]]
"""Rows of cells. `None` is a cell that is not there, such as those a heading over several columns covers."""


class Word(TypedDict):
    text: str
    x0: float
    x1: float
    top: float
    bottom: float


class Char(TypedDict):
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    upright: bool


class Problem(TypedDict):
    """Why a page, or a file, is not complete."""

    code: str
    message: str


class _PageInfo(TypedDict):
    page: int
    width: float
    height: float
    rotation: int
    has_text: bool


class PageInfo(_PageInfo, total=False):
    error: Problem


class _Info(TypedDict):
    encrypted: bool
    page_count: int
    pages: List[PageInfo]


class Info(_Info, total=False):
    error: Problem


class OcrArea(TypedDict):
    reason: str
    box: List[float]


class LargeImage(TypedDict):
    coverage: float
    characters: int
    type: str


class _PageInspection(TypedDict):
    page: int
    width: float
    height: float
    kind: str
    has_text: bool
    needs_ocr: bool
    ocr_areas: List[OcrArea]
    text_layer: Optional[str]
    characters: int
    unreadable_characters: int
    images: int
    image_coverage: float
    large_images: List[LargeImage]


class PageInspection(_PageInspection, total=False):
    error: Problem


class _Inspection(TypedDict):
    encrypted: bool
    page_count: int
    file_size: int
    producer: str
    pages: List[PageInspection]


class Inspection(_Inspection, total=False):
    error: Problem


class _Part(TypedDict):
    first_page: int
    last_page: int
    bytes: int


class _TitledPart(_Part, total=False):
    title: str


class PartFile(_TitledPart):
    """A part that `split` wrote. `title` is that of its bookmark."""

    output: Path


class PartData(_TitledPart):
    """A part that `split` made."""

    data: "bytes"


class _ImagePlace(TypedDict):
    page: int
    box: List[float]
    dpi: List[float]


class ImagePlace(_ImagePlace, total=False):
    tiled: bool
    mask: bool


class _Image(TypedDict):
    drawn: int
    places: List[ImagePlace]
    error: Optional[Problem]


class _MadeImage(_Image, total=False):
    """A picture that could not be read has none of these."""

    format: str
    width: int
    height: int
    bytes: int
    color: str
    original: bool
    approximate: bool


class ImageFile(_MadeImage):
    """A picture that `extract_images` wrote."""

    path: Optional[Path]


class ImageData(_MadeImage):
    """A picture that `extract_images` took out."""

    data: "Optional[bytes]"


class _FieldPlace(TypedDict):
    page: Optional[int]
    box: List[float]


class FieldPlace(_FieldPlace, total=False):
    """Of a radio button: the value that it stands for, and what the page says beside it."""

    value: str
    words: str


class _Field(TypedDict):
    name: str
    type: str
    value: Union[str, List[str], None]
    required: bool
    read_only: bool
    label: Optional[str]
    places: List[FieldPlace]


class Field(_Field, total=False):
    allowed: List[str]
    shown_as: List[str]
    other_values: bool
    multiline: bool
    max_length: int
    default: str
    hidden: bool
    scripts: bool
    label_guessed: bool


class Form(TypedDict):
    """`xfa`: there is a second description of the form, which was not read. `signed`: it has a signature."""

    fields: List[Field]
    xfa: bool
    signed: bool


class TableSettings(TypedDict, total=False):
    """pdfplumber's names. A strategy is `auto` (the default here), `lines`, `lines_strict`, `text` or `explicit`."""

    vertical_strategy: str
    horizontal_strategy: str
    explicit_vertical_lines: Sequence[float]
    explicit_horizontal_lines: Sequence[float]
    snap_tolerance: float
    snap_x_tolerance: float
    snap_y_tolerance: float
    join_tolerance: float
    join_x_tolerance: float
    join_y_tolerance: float
    edge_min_length: float
    edge_min_length_prefilter: float
    min_words_vertical: int
    min_words_horizontal: int
    intersection_tolerance: float
    intersection_x_tolerance: float
    intersection_y_tolerance: float
    text_tolerance: float
    text_x_tolerance: float
    text_y_tolerance: float
    text_x_tolerance_ratio: float
    text_keep_blank_chars: bool
    text_use_text_flow: bool
    text_split_at_punctuation: Union[bool, str]
    text_expand_ligatures: bool
