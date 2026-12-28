# Python

`pip install pdfblood` gives the command `pdfblood` and a small package to use it from Python 3.9 or later. It has no
dependencies.

```python
import pdfblood

with pdfblood.open("warn-report.pdf") as pdf:
    for page in pdf.pages[:2]:
        for table in page.extract_tables():
            print(page.page_number, len(table), "rows, the first:", table[0][:4])
```

```text
1 37 rows, the first: ['Notice Date', 'Effective', 'Received', 'Company']
2 43 rows, the first: ['07/17/2015', '09/18/2015', '07/21/2015', 'Boeing Company']
```

- [Opening](#opening)
- [Pages](#pages), and large files
- [Text, words and characters](#text-words-and-characters)
- [Tables](#tables)
- [Markdown](#markdown)
- [What needs OCR](#what-needs-ocr)
- [New files: merge, split, rotate, select pages](#new-files)
- [Images](#images)
- [Forms](#forms)
- [Errors and warnings](#errors-and-warnings)
- [Coming from pdfplumber](#coming-from-pdfplumber)
- [How it works](#how-it-works)

What each result holds, and how pdfblood decides, is in the [reference](reference.md): the package gives what the command
gives.

## Opening

`pdfblood.open` takes a path, the bytes of a file, or a file object opened in binary mode.

```python
import pathlib
import pdfblood

data = pathlib.Path("server-energy.pdf").read_bytes()
with pdfblood.open(data) as pdf:
    print(pdf.page_count, pdf.encrypted)
```

```text
1 False
```

| Argument | |
|---|---|
| `pages=[1, 5]` | only these pages, numbered from 1 |
| `password="..."` | for an encrypted file; the command's `PDFBLOOD_PASSWORD` is not looked at |
| `compat="pdfplumber"` | what pdfplumber gives, where pdfblood by default gives [something better](reference.md#behaviour-and---compat-pdfplumber) |
| `max_memory="512M"` | the most memory that reading this file may take |

Use it in a `with` statement, or call `pdf.close()`.

## Pages

`pdf.pages` has a length, takes indices and slices, and gives a `Page` for each. A `Page` is only a number until something is
asked of it: then its content is read, and only the last result of each kind is kept. So a file of thousands of pages takes no
more memory than a short one.

```python
import pdfblood

with pdfblood.open("warn-report.pdf") as pdf:
    last = pdf.pages[-1]
    print(last.page_number, last.width, last.height, last.rotation)
    words = sum(len(page.extract_words()) for page in pdf.pages)
    print(words, "words")
```

```text
16 792.0 612.0 0
7240 words
```

Going through the pages in order is fastest: one run of the program reads them all, some pages ahead of you.

`page.crop((x0, top, x1, bottom))` is the part of a page inside a box, and has the same methods. Coordinates are in points from
the top left corner.

```python
import pdfblood

with pdfblood.open("warn-report.pdf") as pdf:
    page = pdf.pages[0]
    print(page.crop((0, 0, page.width, 50)).extract_text())
```

```text
WARN Report*
Summary by Received Date
```

## Text, words and characters

```python
import pdfblood

with pdfblood.open("server-energy.pdf") as pdf:
    page = pdf.pages[0]
    print(page.extract_text()[:42])
    word = page.extract_words()[0]
    print(word["text"], round(word["x0"]), round(word["top"]), round(word["x1"]), round(word["bottom"]))
    print(len(page.chars), "characters")
```

```text
Table A4-12. Projected Average Volume Serv
Table 88 108 116 119
1726 characters
```

`extract_text(layout=True)` keeps the places of the words on the page. Both `extract_text` and `extract_words` take
`x_tolerance`, `y_tolerance`, `x_tolerance_ratio`, `keep_blank_chars`, `use_text_flow`, `split_at_punctuation` and
`expand_ligatures`, which mean what they mean in pdfplumber.

## Tables

`page.extract_tables()` gives the tables of a page, each a list of rows, each a list of cells. A cell is a string, or `None` where
there is none, such as under a heading that spans several columns. `page.extract_table()` gives the largest one, or `None`.

`page.continues_page` says that the first table of a page goes on from the last one of the page before. Nothing is joined for you:

```python
import csv
import sys
from typing import List

import pdfblood

with pdfblood.open("warn-report.pdf") as pdf:
    joined: List[pdfblood.Table] = []
    for page in pdf.pages:
        tables = page.extract_tables()
        if tables and page.continues_page:
            joined[-1] += tables.pop(0)
        joined += tables

print(len(joined), "tables, the first with", len(joined[0]), "rows")
csv.writer(sys.stdout, lineterminator="\n").writerows(joined[0][:3])
```

```text
2 tables, the first with 634 rows
Notice Date,Effective,Received,Company,City,No. Of,Layoff/Closure
06/22/2015,03/25/2016,07/01/2015,Maxim Integrated Product,San Jose,150,Closure Permanent
06/30/2015,08/29/2015,07/01/2015,McGraw-Hill Education,Monterey,137,Layoff Unknown at this time
```

Settings are given as in pdfplumber, in a dictionary:

```python
import pdfblood

with pdfblood.open("warn-report.pdf") as pdf:
    table = pdf.pages[0].extract_table({"vertical_strategy": "lines", "horizontal_strategy": "lines", "snap_tolerance": 4})
    print(len(table) if table else "no table")
```

```text
37
```

## Markdown

`pdf.extract_markdown()` gives the whole file, with a line `<!-- page 2 -->` before each page after the first;
`page.extract_markdown()` gives one page.

```python
import pdfblood

with pdfblood.open("server-energy.pdf") as pdf:
    print("\n".join(pdf.extract_markdown().splitlines()[2:6]))
```

```text
| Improved operation scenario |  |  |  |  |  |
| --- | --- | --- | --- | --- | --- |
| Volume servers in: | 2007 | 2008 | 2009 | 2010 | 2011 |
| Server closets | 1,505 | 1,580 | 1,643 | 1,673 | 1,689 |
```

## What needs OCR

pdfblood does no OCR; it says which pages need it. `pdf.inspect()` looks at every page, `page.inspect()` at one, and with `look=True`
also inside the pictures. `pdf.info()` has the sizes and rotations of all pages.

```python
import pdfblood

for name in ("inbox/invoice.pdf", "inbox/annual-report-scan.pdf"):
    with pdfblood.open(name) as pdf:
        for page in pdf.inspect()["pages"]:
            print(name, page["page"], page["kind"], [area["reason"] for area in page["ocr_areas"]])
```

```text
inbox/invoice.pdf 1 text []
inbox/annual-report-scan.pdf 1 scan ['unread_picture']
```

## New files

`merge`, `split`, `rotate` and `select_pages` make new PDFs. A source is a path, bytes or a file object, as for `open`, and is never
changed.

```python
import pdfblood

both = pdfblood.merge(["server-energy.pdf", ("warn-report.pdf", "1-2")], "both.pdf")
print(both)

turned = pdfblood.rotate(both, 90, pages=1)
last_first = pdfblood.select_pages(turned, keep=[3, 1])
with pdfblood.open(last_first) as pdf:
    print([page.rotation for page in pdf.pages])
```

```text
both.pdf
[0, 90]
```

With an output the file is written and its path comes back; without one the PDF comes back as bytes. A file that is there already
raises `FileExistsError` unless you say `overwrite=True`. Pages are a number, a list of numbers, or a string as the command takes it:
`"1-3,8-"`, and `"z-1"` for all of them backwards.

| Function | |
|---|---|
| `merge(sources, output)` | one PDF of several; a source with only some of its pages is a pair, `(source, pages)` |
| `rotate(source, by, output, pages=...)` | turns pages clockwise by 90, 180 or 270 degrees |
| `select_pages(source, output, keep=...)` | these pages, in this order; or `drop=...`, all but these |
| `split(source, directory)` | one file for each page; `every=4`, `ranges=["1-3", (4, 9)]` or `bookmarks=True` for other parts |

```python
import pdfblood

for part in pdfblood.split("attention-paper.pdf", "chapters", bookmarks=True)[1:4]:
    print(part["output"].name, part["first_page"], part["last_page"], part.get("title"))

pages = pdfblood.split("attention-paper.pdf")
print(len(pages), pages[0]["data"][:5])
```

```text
attention-paper-02-05.pdf 2 5 Introduction
attention-paper-06.pdf 6 6 Why Self-Attention
attention-paper-07.pdf 7 7 Training
15 b'%PDF-'
```

What goes along and what is left out, such as bookmarks to pages that are not taken, is in the
[reference](reference.md#merge-split-rotate-pages). What is left out is said with a warning: here, that tags for accessibility
were, and that links to pages in other parts lead nowhere now.

## Images

`extract_images(source, directory)` writes the pictures that the pages draw, each once, and tells where they stand. Without a directory
their bytes are in `data`. `pages` and `min_size` (`100`, or `(200, 50)`) leave some out.

```python
import pdfblood

for image in pdfblood.extract_images("attention-paper.pdf", "pictures"):
    if image["path"]:
        print(image["path"].name, image["format"], image["width"], image["height"], "on page", image["places"][0]["page"])
```

```text
p003-01.png png 1520 2239 on page 3
p004-01.png png 445 884 on page 4
p004-02.png png 835 1282 on page 4
```

A picture that cannot be read has `None` for its path or data, and its `error` says why; it is a `PartialWarning` too.

## Forms

`read_form` gives the fields of a form, and `fill_form` a copy with values in them.

```python
import pdfblood

form = pdfblood.read_form("medicare-forms.pdf")
for field in form["fields"][7:11]:
    print(field["name"], "|", field["type"], "|", field["value"], "|", field["label"])

answers = {"RadioButton6": "Off", "RadioButton7": "Female", "City 1": "Bergen"}
filled = pdfblood.fill_form("medicare-forms.pdf", answers, "filled.pdf")
print([field["value"] for field in pdfblood.read_form(filled)["fields"][7:11]])

try:
    pdfblood.fill_form("medicare-forms.pdf", {"City": "Bergen"})
except pdfblood.UsageError as error:
    print(error)
```

```text
RadioButton6 | radio | Male | Male
RadioButton7 | radio | Off | Female
Street Address 1 | text | None | Street address (or P.O. Box - include apartment number)
City 1 | text | None | City
['Off', 'Female', None, 'Bergen']
there is no field "City"; did you mean "City 1" or "City 2" or "City 3"?; nothing was written: a value was not accepted
```

- A checkbox takes `True` and `False` too, a list of several values a list. The form that `read_form` gave, with other values in it,
  is taken as well.
- All values are accepted, or nothing is written and the exception names each that was not.
- `flatten=True` makes the fields part of the page, with or without values. `font="font.ttf"` helps where the fonts of the form do not
  have a letter.
- Scripts of the form are not run, and signed files are only appended to: [reference](reference.md#form).

## Errors and warnings

A file or a page that cannot be read raises an exception.

| Exception | When |
|---|---|
| `pdfblood.PdfbloodError` | the file is not a PDF, too damaged or too big; `code` says which, `page` where |
| `pdfblood.PasswordError` | it is encrypted, and the password is missing or wrong |
| `pdfblood.UsageError` | a setting, a page number, a crop box or the value of a field does not fit; it is a `ValueError` too |
| `pdfblood.OutputExistsError` | there is a file already where the output is to go; it is a `FileExistsError` too |
| `FileNotFoundError`, `PermissionError`, ... | as for any file |

The first four are all `PdfbloodError`. What can be read of a damaged file is given, and what is missing is said with a Python
warning, once for each file and trouble: `pdfblood.PartialWarning` when something is missing, and its parent
`pdfblood.PdfbloodWarning` for what is good to know. `pdf.messages` lists them too.
When you turn warnings into exceptions, a file that was being written is there all the same.

```python
import warnings

import pdfblood

# half a file should stop this program instead of passing for a whole one
warnings.simplefilter("error", pdfblood.PartialWarning)

try:
    pdfblood.open(b"this is not a PDF")
except pdfblood.PdfbloodError as error:
    print(error.code, "-", error)

with pdfblood.open("warn-report.pdf") as pdf:
    text = "\n".join(page.extract_text() for page in pdf.pages)
    print(len(text), "characters,", len(pdf.messages), "messages")
```

```text
invalid_pdf - not a PDF: it has no objects
56674 characters, 0 messages
```

What is wrong with a page is said when the page is read. What is good to know about the pages read in one run comes with the last
of them, so it can be missed by who stops halfway.

## Coming from pdfplumber

Change the import, and these work as you know them:

```python
import pdfblood as pdfplumber

with pdfplumber.open("warn-report.pdf") as pdf:
    first = pdf.pages[0]
    print(first.page_number, first.width, first.bbox)
    print(first.extract_table({"vertical_strategy": "lines"})[1][3])  # type: ignore[index]
    print(first.crop((300, 0, 500, 60)).extract_words()[0]["text"])
```

```text
1 792.0 (0.0, 0.0, 792.0, 612.0)
Maxim Integrated Product
WARN
```

`open` (with `pages` and `password`), `pdf.pages`, `page.page_number`, `width`, `height`, `bbox`, `rotation`, `crop`, `chars`, `extract_text`,
`extract_words`, `extract_table`, `extract_tables`, `flush_cache` and `close`. What is different:

- Tables, columns, rotated text and more are read by [other rules](reference.md#behaviour-and---compat-pdfplumber) unless you say
  `compat="pdfplumber"`. Tables without lines are found by default.
- A word has `text`, `x0`, `x1`, `top` and `bottom`; a character has `size` and `upright` too. There is no `doctop`, `fontname` or colour.
- There are no lines, rectangles, curves, images, annotations or links, no `metadata`, no `find_tables`, `search`, `filter`, `within_bbox` or
  `to_image`.
- A setting that is not known is an error. `explicit_vertical_lines` takes numbers only.
- `open(pages=...)` with a page that the file does not have is an error; pdfplumber leaves it out.
- A crop box that is not inside the page is noticed when its content is read, not by `crop`.
- What is missing from a damaged file is said, as above.

## How it works

The package holds the pdfblood program and runs it for each file. That costs about a millisecond, and what a file does to the
program stays there: memory, time and faults are its own, and your process gets an exception. Bytes go through a pipe. Only `merge`
with several of them, `fill_form` with bytes, and `split` and `extract_images` without a directory use a private temporary folder,
which is gone when they return. Reading in several threads works, and threads do run side by side, because the work is done outside Python.

`pdfblood.find_program()` gives the path of the program, `python -m pdfblood` runs it, and the environment variable
`PDFBLOOD_BINARY` names another one to use.

The package is typed (`py.typed`): `pdfblood.Word`, `Char`, `Table`, `TableSettings`, `Info`, `Inspection`, `Form` and the others name what goes in
and comes out.
