# Reference

Every command, its output, and how pdfblood decides. The [README](../README.md) is the short version.

- [Installing](#installing)
- [Commands](#commands)
- [On Windows](#on-windows)
- [read](#read)
- [Output](#output) and exit status
- [Behaviour, and `--compat pdfplumber`](#behaviour-and---compat-pdfplumber)
- [tables](#tables)
- [inspect](#inspect)
- [markdown](#markdown)
- [images](#images)
- [form](#form)
- [merge, split, rotate, pages](#merge-split-rotate-pages)

What pdfblood does with damaged and hostile files is in [robustness.md](robustness.md).

## Installing

Every way gives the same program, and none has to be run as administrator.

| | Install | Remove |
|---|---|---|
| Linux, macOS | `curl -fsSL https://github.com/ohernandezdev/pdfblood/releases/latest/download/install.sh \| sh` | `rm ~/.local/bin/pdfblood` |
| Windows | `irm https://github.com/ohernandezdev/pdfblood/releases/latest/download/install.ps1 \| iex` | `Remove-Item -Recurse $env:LOCALAPPDATA\Programs\pdfblood` |
| Python | `pip install pdfblood` or `uv tool install pdfblood`; without installing, `uvx pdfblood read report.pdf` | `pip uninstall pdfblood`, `uv tool uninstall pdfblood` |
| Homebrew | `brew install ohernandezdev/tap/pdfblood` | `brew uninstall pdfblood` |
| npm | `npm install -g pdfblood`; without installing, `npx -y pdfblood read report.pdf` | `npm uninstall -g pdfblood` |

- **The installers** take the archive for the computer from the release on GitHub, compare it with the release's `SHA256SUMS`, and put
  one file in `~/.local/bin` (on Windows in `%LOCALAPPDATA%\Programs\pdfblood`), or in the folder that `PDFBLOOD_INSTALL_DIR` names. Run
  them again to update. `... | sh -s -- 0.2.0` takes that version. When something goes wrong, nothing is changed.
- **pip** also gives `import pdfblood`: see [python.md](python.md). It needs Python 3.9 or later.
- **npm** downloads a small package and the one with the program for the computer. That one is an optional dependency, so with
  `--omit=optional` it is missing, and `pdfblood` says so. Where `npm install -g` asks for administrator rights,
  `npm install -g --prefix ~/.local pdfblood` puts it in `~/.local/bin`.
- **By hand:** the archives are on the [releases page](https://github.com/ohernandezdev/pdfblood/releases).

It runs on:

- Linux, x86-64 and arm64: static binaries that need no particular distribution or C library.
- macOS 15 or later on Apple silicon: the binary uses nothing but the system library. It is not notarized. All the ways above install
  it so that it runs, but Gatekeeper stops a copy that was downloaded with a browser, until
  `xattr -d com.apple.quarantine pdfblood` takes off the mark that the browser left.
- Windows 10 or later, x86-64, tested on Windows 11: the program needs nothing installed. It is not signed. All the ways above install it so that it runs,
  but SmartScreen stops a copy that was downloaded with a browser when it is opened with a double click; from a terminal it runs.

## Commands

```
pdfblood read     FILE [--pages SPEC] [--find WORDS] [--max-bytes N]
pdfblood text     FILE... [--pages SPEC] [--json|--jsonl] [--layout] [--crop BOX] [--set name=value]...
pdfblood words    FILE... [--pages SPEC] [--json|--jsonl] [--crop BOX] [--set name=value]...
pdfblood tables   FILE... [--pages SPEC] [--json|--jsonl|--csv] [--strategy NAME] [--crop BOX] [--set name=value]...
pdfblood chars    FILE... [--pages SPEC] [--json|--jsonl] [--crop BOX]
pdfblood markdown FILE... [--pages SPEC] [--json|--jsonl] [--crop BOX] [--set name=value]...
pdfblood inspect  FILE... [--pages SPEC] [--json|--jsonl] [--look]
pdfblood info     FILE... [--jsonl]
pdfblood images   FILE... -o DIR [--pages SPEC] [--min-size N|WxH] [--force] [--json|--jsonl]
pdfblood form     FILE [--json]
pdfblood form     FILE [--set NAME=VALUE]... [--fill DATA.json] [--font FILE.ttf] [--flatten] -o OUT [--force] [--json]
pdfblood merge    FILE [--pages SPEC] FILE [--pages SPEC]... -o OUT [--force] [--json]
pdfblood split    FILE -o DIR [--every N|--ranges SPEC|--bookmarks] [--pages SPEC] [--force] [--json]
pdfblood rotate   FILE --by 90|180|270 [--pages SPEC] -o OUT [--force] [--json]
pdfblood pages    FILE --keep SPEC|--drop SPEC -o OUT [--force] [--json]
pdfblood --licenses | --version | --help
```

- `FILE` is a PDF, a directory (its `.pdf` files by name; `--recursive` goes further down) or `-` for standard input,
  which can be named once. In a directory, a `.pdf` name that is not a regular file is reported, not opened, and links
  to directories are not followed (which is said).
- In output and messages, control characters and bytes that are not UTF-8 in a file name are written `\xHH`, and a
  backslash is doubled (not on Windows), so that two files never look alike.
- `--jobs N` reads several files at the same time (default: the CPU count, at most 8). The output is always in input
  order and does not depend on `N`.
- `SPEC` is `1,3-5,8-`; `z` or `end` is the last page. `BOX` is `x0,top,x1,bottom` in output coordinates.
- `--set` takes pdfplumber's setting names (`x_tolerance`, `snap_tolerance`, `vertical_strategy`, `text_layout`, ...).
- A password is read only from the environment variable `PDFBLOOD_PASSWORD`.

## On Windows

Commands, output and exit statuses are the same as on the other systems, to the byte: UTF-8, and lines that end with a line feed.

- `cmd` and PowerShell hand patterns on as they are, so `FILE` can be one: `*` stands for any characters and `?` for one, in every
  part of the path (`reports\*\q?.pdf`). Large and small letters are the same.
- A path can have `\` or `/`, start with a drive, `\\server\share` or `\\?\`, and be longer than 260 characters. In output it is
  written as it was given; a backslash is not doubled, because no name can hold one.
- The names of devices (`CON`, `NUL`, `COM1`, ...) are reported, not read. A file that another program keeps for itself cannot be
  read: status 3.
- On a console text appears whole whatever its code page is. Windows PowerShell 5.1 decodes what it *captures* (`$x = pdfblood ...`,
  `pdfblood ... > file`) by the console's code page. For letters beyond ASCII say this first, once in a session:
  `[Console]::OutputEncoding = [Text.Encoding]::UTF8`. Even then its `>` writes UTF-16; `cmd` writes the bytes as they are.
- The commands that pdfblood offers give the same in `cmd`, PowerShell and the bash of Git. No command is given for a name with
  `%`, `$`, `!`, a backtick or typographic double quotes, which some of these take for their own.
- A new file cannot have a name that Windows does not take (`a:b.pdf`, `con.pdf`, one that ends with a dot), and one that another
  program has open is not replaced: both are said, and nothing is written.
- After Ctrl+C the status is that of Windows, 0xC000013A. A file that was being written is removed.

## read

`read` is made for a reader with little room, such as a coding agent. It prints one file as Markdown, with a mark before
each page, and at most 25,000 bytes (`--max-bytes` changes that; 0 is no limit). A file that does not fit gives an
outline by page, the first pages, and the exact command that prints the following ones.

`--find` looks for words, in any case and with or without accents; `'a|b'` finds either. It prints the lines that hold
them with their pages, and the pages that say most about them whole when they are short. When no line has the words as
given, the closest lines are shown and said to be that. Matches in text that cannot be seen on the page are counted, not shown.

Pages that need OCR are named in the first lines and where they stand. The pictures of the pages that are printed are
looked into, as with `inspect --look`; pages of a long file that are not printed, and all of them with `--find`, are judged
as by `inspect` alone. Those of them that hold pictures and no text are named too, whatever the pictures look like.

What pdfblood says itself in Markdown is always a whole line `<!-- ... -->`; the first one of `read` names the file and its
number of pages. Those that start with `next:` can be run as they are: they are pdfblood again, on the same file, and give the
same in sh, dash, bash and zsh ([on Windows](#on-windows) in the shells there). After an error standard error has such a command as a plain line, `next: ...`, or a suggestion,
`try: ...`. For a file whose name cannot be quoted safely
in all of these (control or invisible characters, bytes that are not UTF-8, `\`, `<`, `>`), no command is given, and that is
said.

Nothing from the file can pass for such a line: in `read` and `markdown` every `<` of the text is written `&lt;`, which
Markdown shows as `<`. Characters that show nothing or change the direction of others are left out, other control characters
are written `\xHH`, and what was left out is said.

## Output

`--json` prints one object per file (`{"pages":[{"page":1,"text":"..."}]}`); with several files, one line each with a
`file` field. `--jsonl` prints one record per page, `{"file", "page", "result", "error"}`, as soon as it is ready. A file
that cannot be read gives a record with `"page": null` and does not stop the others.

In the plain forms, the lines that pdfblood adds (`==> FILE <==` between the texts of several files, `# page 1 table 1` over
a table) cannot come from the file either: a line of the file that starts so gets a backslash in front, and control
characters are written `\xHH`. The JSON forms give the text as it is, and so does CSV but for line breaks inside cells, which
become spaces (`--compat csv-lines` keeps them).

Nothing is dropped silently: a page that could not be read completely carries an `error` and the run ends with status 6.
That covers a page using anything that cannot be read (a font or a part of it, a form, an image, resources), a stream the
file ends in or whose checksum does not match, objects, character maps or content that no PDF writer would write that way,
fewer pages than the file says it has, and a file cut in the middle of an object or an update. A change that leaves the
file well formed, such as a letter lost inside a string, cannot be told from the original.

What is odd but complete is not reported as damage: an annotation that the file names and does not have, padding between
the parts of a page, or a character map with wrong counts whose characters are all there. Zeros in a string and operands to
spare are only damage where no checksum says that they were written so. Notes that a reader should know, such as text on
layers that are switched off, go to standard error and leave the status at 0. Each kind of note is said once for a file,
with its pages and how often. A name from the file, such as that of a font, stands in quotes there, short and without blanks.

| Status | Meaning |
|---|---|
| 0 | ok (a closed output pipe also ends quietly with 0) |
| 1 | the output could not be written, or there is a file in its place and no `--force` |
| 2 | wrong usage |
| 3 | a file cannot be read |
| 4 | not a readable PDF, or too big |
| 5 | encrypted and not opened |
| 6 | the run finished but something is missing |
| 7 | pdfblood itself failed on a file: a fault to report; the other files were read |

With several files the status is 0 if all went well, 6 if something failed but something was produced, and the first
failure's status if nothing was.

## Behaviour, and `--compat pdfplumber`

`--compat pdfplumber` gives what pdfplumber 0.11.11 gives with default settings. Without it, the following rules apply
where pdfplumber differs from what a reader of the page would expect. `--compat NAME[,NAME]` turns single rules off.

| Rule | Default behaviour |
|---|---|
| `gap` | the gap that splits words follows the size and letter spacing of each line, not a fixed 3 pt; beside Chinese and Japanese characters it is wider, and labels set half a size apart stay whole |
| `columns` | `text` reads columns one after another |
| `direction` | rotated, upside-down and mirrored text reads in its own direction |
| `right-to-left` | Hebrew and Arabic words are given in reading order, whichever way the file draws them |
| `baseline` | subscripts and superscripts join their line; a superscript over a subscript stays apart; a footnote mark is a word of its own |
| `fake-bold` | glyphs drawn twice almost in place count once |
| `empty-glyph` | glyphs without text make no empty words |
| `exact-gap` | a gap equal to the tolerance does not depend on rounding |
| `char-spacing`, `quote-line`, `form-state`, `vertical-metrics`, `string-escapes`, `odd-hex`, `fill-F`, `cmap4` | as ISO 32000 and OpenType say (`Tc` after every glyph, `"` moves to the next line, forms inherit the text state, ...) |
| `base14-widths`, `symbol-encoding`, `missing-widths`, `missing-font`, `embedded-cmap`, `winansi-bullet`, `cid-fallback` | widths and characters from the file (or a stated estimate) where pdfplumber ignores them or has none |
| `page-origin`, `box-order` | the top left corner of the page is (0, 0), whatever the MediaBox |
| `crop-box` | `text`, `words` and `markdown` leave out what lies outside the CropBox and say so on standard error; `chars` keeps it |
| `slanted-lines`, `thin-rects`, `invisible-shapes`, `open-border` | tables: no slanted rules, thick rules are one line, white shapes are not rules, rules without outer borders close |
| `auto-tables` | tables are found from rules, shading and the alignment of the text together (see [tables](#tables)); off, only ruled cells are, which is pdfplumber's `lines` |
| `prose-tables` | the text strategy does not cut words or turn prose into a table |
| `csv-lines` | with `--csv` a line break inside a cell is written as a space, so each row is one line; JSON keeps the breaks |
| `layout-rows` | `--layout` gives exactly as many lines as the page has |
| `annotations` | text that filled form fields, notes, stamps and signatures show is read in its place, once (see below) |
| `scan-trailer`, `offset-recovery`, `stream-length`, `untyped-page` | damaged files: the newest revision wins, wrong offsets and lengths are recovered, untyped pages are kept, and a page listed twice is read twice |
| `cmap-resync` | a byte that breaks a multibyte code starts the next one instead of being dropped with it |
| `one-byte-maps` | character maps that write one byte for a character, or the ends of a range in different lengths, are read |
| `inline-images` | an image inside the content ends where its size or its filter says, so what follows is not lost |
| `broken-flate` | of a page whose compressed content breaks off, the part before the break is read; it is still reported |
| `state-font` | a font set through a graphics state (`gs`) counts |
| `layers` | what is on a layer that is switched off when the file is opened is left out, and standard error says how much |

### Form fields and annotations

What a reader sees through an annotation is read as part of the page: its appearance is drawn like any other form, in the
state it is in (`/AS`), unless it is hidden or not for the screen. Pop-ups and the comments kept in them stay out, and
so do highlights and other marks over the page's own words. The borders of fields are not rules of tables. What the page
already reads in the same place, as in a flattened form, is not repeated.

- A field or note with a value and no text in its appearance (none at all, an empty one, or a picture) is laid out in
  Helvetica where a viewer would put it, and standard error says so. Values of password fields are left out.
- Characters that lie wholly outside the box of their annotation are hidden by it; they are left out, which is said.
- Where the appearance and the stored value differ (`1.460.289` for `1460289`), the appearance counts, and standard error
  says so when more than the way of writing differs. If the file asks viewers to draw its values anew (`/NeedAppearances`),
  the value is laid out and counts.
- A stamp, a note or a signature that lies over text of the page is read after that text, not mixed into its lines. A field,
  or a note in a gap, is part of the line it stands in.

### Known differences under `--compat pdfplumber`

- CID to Unicode for the Chinese, Japanese and Korean collections comes from the publisher's `cid2code.txt`. For a few
  rare CIDs it gives another radical or compatibility character than pdfplumber's tables, or a character where
  pdfplumber prints `(cid:N)`; the obsolete WP-Symbol CMaps differ too.
- A file with damaged cross-reference data is rebuilt by scanning it, and fonts that pdfplumber then fails to read
  (`(cid:N)`) may be decoded.
- With the text strategy for tables, rotated cells holding glyphs without text can differ.
- A form's own `cm` no longer moves what is drawn after the form, which can change which tables are found.
- A damaged page is reported (exit 6) even where the text is the same as pdfplumber's.

## tables

By default (`--strategy auto`) rules, shaded areas and the alignment of the text decide together where a table is and
what its columns and rows are:

- Tables with all, some or none of their rules are found. A ruled cell that holds several rows is cut where the labels
  and figures show them; lines of one text stay in one cell, joined by a line break.
- A heading over several columns fills the first of them; the others are `null` in JSON and empty in CSV. Rows with
  only a label are kept as rows.
- A currency sign goes with its amount, and the dots that lead from a label to its figure are left out.
- Paragraphs in columns, lists of contents, numbered lists set in columns, charts, frames around text and grids of one
  column are not tables. Blank rows and columns of a drawn form are not all kept.
- Tables on a page whose text runs up or down are read as the page is meant to be held.
- A table that goes on from the last one of the page before is a table of its own that says so: `(continues page 1
  table 1)` in plain output, `"continues_page"` in JSON, a note on standard error with `--csv`. Nothing is joined.
- What lies wholly beyond the edges of the page is not looked at; `text` still gives it.

`--strategy lines` finds only what rules enclose, and `lines_strict`, `text` and `explicit` work as in pdfplumber, as
do `vertical_strategy` and `horizontal_strategy` with `--set`. A page with more rules, words or cells than `auto` can
weigh in bounded time is read with `lines`.

Rules of thumb do not read meaning. On 56 pages with tables from price lists, accounts, policies, forms and public
fee schedules that were not used in writing the rules, every table of 36 pages had the right rows, columns and text; on
27 pages without one, 2 had something taken for a table. Most of the others were nearly right. The usual faults: a title or a banner joined to the
table under it, the first row joined to its headings, two tables with a small title between them given as one, items of
a price list with several figures at different heights, and forms made of loose boxes. Check what matters.

## inspect

Each page is one of:

- `text`: 10 or more readable characters (or any, with images covering under half the page), or only text that cannot
  be decoded;
- `mixed`: readable text and images over half the page or more;
- `scan`: no readable text and images over 5 % of the page or more, or text drawn as shapes;
- `empty`: none of these.

`needs_ocr` is true when a reader would lose a real part of the visible text without OCR. `ocr_areas` lists the parts to
send, each with a `box` (as `--crop` takes it) and a `reason`:

- `undecodable`: a font does not say what its letters are;
- `poor_layer`: the text layer of a scan is mostly noise;
- `drawn_text`: letters are drawn as shapes;
- `annotation_text`: only with the `annotations` rule off: a note, stamp or filled form field shows text;
- `damaged`: part of the page could not be read, and there is no text in the rest;
- `unread_picture`: a picture that looks like an unread page: black and white, grey or nearly as large as the page,
  covering a fifth of it or more, with fewer than one readable character per 1000 square points over it (so a fax header
  or a stamp does not hide a scan);
- `picture_text`: with `--look`, rows of writing in a picture that the text does not have.

`text_layer` is `usable` or `poor` when a scan carries hidden text, else `null`; `large_images` lists the large pictures.

Without `--look` no picture is decoded: charts, screenshots and captions in smaller colour pictures go unnoticed. `--look`
decodes them (JPEG, JPEG 2000, JBIG2, fax and plain samples), finds rows of letters in any script and drops those the
text already has. It takes about 10 ms a page, some 35 times as long as `inspect` alone. Pictures it cannot decode, and
those beyond a file's limit of work, are judged as without it.

Measured once on 265 pages from as many documents, none used for tuning, labelled by an AI that looked at them; 121 need OCR:

| | needs OCR and missed | false alarms |
|---|---|---|
| `inspect` | 43 of 121 (36 %) | 16 of 144 (11 %) |
| `inspect --look` | 17 of 121 (14 %) | 11 of 144 (8 %) |

Of the 93 pages that clearly need it, `--look` missed 5; no full-page scan of text was among them. Three of the five led
to corrections made after that measurement. The other misses lose little: a letterhead, the numbers on a map, a few
labels of a drawing. False alarms are logos, book covers and signs in photographs, and sheet music. Lowering the
thresholds by half still misses 4 % and doubles the false alarms.

## markdown

The page is taken apart into columns, framed boxes, tables, running headers and footers, and notes, and read in that
order. Three questions are answered by a score each instead of by rules: whether the text on both sides of a gutter is read
one side after the other or across, whether a line goes on in the paragraph above it, and whether a block is a title.
A score weighs 16 to 26 measures, such as how many lines stand level, how far apart they are, their size and weight against
what follows, and what the other blocks of the same style in the document look like. The weights were fitted to the tags of
public documents of governments and to pages whose titles an AI marked (`tools/fit_weights.py`). The levels of headings follow size,
weight, colour, capitals and section numbers over the whole document, of which up to 24 pages are read first, so a page
reads the same alone and with the others. Footnotes go to the end of the page, a paragraph goes on across columns, and text
in a typewriter face that is not prose is a code block. Right-to-left scripts, vertical writing and pages printed sideways
are read as written. Running headers and footers are kept, at the start and the end of the page.

No word of the page is left out, except text that nobody can see, a word drawn again as its own shadow, text outside the crop box, which is said on standard error, and the dots that lead across a table.

Files hide words in white on paper, without any paint, or too small to read. Such text is left out only when that is
certain, and how much is said. White letters are kept wherever anything but paper or white paint was put on their place, by a
fill, an outline, a gradient, a pattern, a picture or a larger letter; letters without paint over pictures (the text layer
of a scan), gradients, patterns and curves; and small letters on a page whose text is small. So now and then hidden words
come through. `text`, `words`, `chars` and `tables` give all of them.

A page can hold text that runs across and text that runs down, as Japanese newsletters do: each is read by itself, whether
or not the font says it is for vertical writing, and the parts of one are put in their place among the other.

Where it falls short: raised and lowered figures lose their place, so 10²⁰ comes out as `1020` (in `text` and `tables` too).
Formulas are linearised, and the labels of charts and drawings are listed as they lie. The parts of a
dense form, a poster or an advertisement can come in another order than a person would read them, and slanted text comes in
the order it was drawn. Names and headings of letters in large or bold type can be taken for headings, and titles set like
the text around them, or in capitals or bold in a document that is all bold, are missed.

How often it is right depends on the page. With weights fitted to other documents, the headings of newsletters, manuals and
reports from chosen publishers score 0.88 (F1), and those of pages drawn at random from the public web, with many forms,
advertisements and slides, 0.74. Of 56 such random pages, read whole by an AI against the image of the page, 22 were right, 30 had a fault such as a
missed heading or a paragraph cut in two, and 4 were poor. That includes tables. Small changes were made afterwards, and the
count was not repeated.

## images

```sh
pdfblood images report.pdf -o pictures               # pictures/p001-01.jpg, pictures/p003-01.png, ...
pdfblood images report.pdf -o pictures --pages 2-5 --min-size 100 --json
pdfblood images a.pdf b.pdf -o pictures              # pictures/a-p001-01.jpg, pictures/b-p001-01.png, ...
```

Writes every picture that the pages draw: also those inside the content of a page, in forms, patterns, soft masks and the
appearances of annotations. A picture in a layer that is switched off is left out. One that is drawn many times is written once.

**Names.** `p003-02` is the second picture of page 3, where it is drawn first. The number does not depend on `--pages`,
and with `--min-size` the others keep their names. Nothing in the file has a say in the names, and nothing is written outside the directory: a
link in it that has the name of a picture is not followed. Files that are there already are replaced only with `--force`, and
then a link is replaced itself.

**Format.** A JPEG or JPEG 2000 picture is written as it is in the file, byte for byte, when any program shows it right
that way (`"original": true`). Everything else becomes PNG without loss, with the number of bits it has: pictures of 1 to
16 bits, fax, JBIG2, palettes, and also JPEG with a mask or turned values. A JPEG of four inks (CMYK) stays one where its
numbers stand for light, as programs take them; if it lacks the marker of Adobe that says so, that is put in and the rest is as it was. Masks become the transparency of the picture;
a stencil is written in the colour that it is painted with. RGB profiles stay in the PNG.

Grey and RGB with exponents of their own (`CalGray`, `CalRGB`) are converted to sRGB. Colours for printing (CMYK, spot colours) are brought to RGB by formula, without the profile of the press. They can differ from
what a viewer shows, and `"approximate": true` says so.

**`--json`** gives one object with `images`; with several files one for each, with `file`:

| Field | |
|---|---|
| `path`, `format`, `bytes` | the file written; `format` is `png`, `jpeg` or `jpeg2000` |
| `width`, `height`, `color` | in pixels, and the kind of colour |
| `original` | the bytes are those in the PDF |
| `approximate` | colours for printing were brought to RGB by formula |
| `drawn` | how many times the pages that were read draw it |
| `places` | the page, `box` (`x0, top, x1, bottom`) and `dpi` across and down of each, at most 1,000 |
| `error` | why it was not written, or what is damaged in it |

A picture that cannot be read is listed with its error, and the status is 6. Brotli data is not read.

## form

```sh
pdfblood form form.pdf                               # the fields as a table, tabs between columns
pdfblood form form.pdf --json > data.json            # the same with boxes; "value" can be changed and given back
pdfblood form form.pdf --fill data.json -o out.pdf
pdfblood form form.pdf --set 'name=Ada Lovelace' --set agree=On -o out.pdf
pdfblood form form.pdf --set name=Ada --flatten -o out.pdf
```

**Listing** gives for each field its full name, `type` (`text`, `checkbox`, `radio`, `combo`, `list`, `button`, `signature`),
`value`, the values that it takes (`allowed`, and `shown_as` where the reader sees other words), `max_length`, `required`,
`read_only`, a `label` and its `places`: page and box. The label is the one the file gives. Where it gives none, the words
nearest to the field are taken, or the question over a group of radio buttons; then `label_guessed` is true. Where it is not clear
which words belong to a field, there is no label. The places of a radio group have the `value` that each button stands for, and
the `words` beside it.

**Filling** takes `--set 'NAME=VALUE'`, any number of times, and `--fill` with a JSON file or `-`: `{"name": "value"}`, or what
`--json` printed. A list that takes several values is given an array. The last value for a name counts. Either all values are accepted or nothing is written. A
field that is not there, is read-only, takes other values or fewer letters is named, with what it does take or the names that come close.

A check box takes its own value, or `yes`, `true` and `on`; `Off`, `no`, `false` and nothing leave it empty. A group of radio buttons, and
a check box with several choices, takes only what is `allowed`; `Off` or nothing leaves it empty. Required fields that are empty after filling are named.

pdfblood draws the fields itself, with the font, size, colour, alignment, border and cells that the form asks for. Letters which that font does not have
are drawn with one of the standard fonts. Otherwise the value is refused; `--font FILE.ttf` gives a TrueType font for them, and the
letters used are put into the output. Writing systems that need shaping, such as Arabic and Indic ones, are not drawn.

Fields that are not named keep their look. Some files ask viewers to draw all fields anew (`/NeedAppearances`), as their own
drawings may be old; that wish stays in the output.

`--flatten` makes the fields part of the page. Other annotations stay. Buttons that are for the screen, such as "Print" or "Clear form", are
left out, which is said; one that is printed and only shows something, or holds a picture, stays. Fields without a drawing, and all fields of a file that
asks for new ones, are drawn from their values and signs, much as viewers do; colours of lists and heights of a line can differ a little.

What is drawn for one file has a limit, far above what forms need: 20 MB and 200 bytes for each of the file's own. A file made to go
beyond that, by one long value in thousands of places for instance, is refused with status 4, and nothing is written.

**What is not done**, and is said when the file has it:

- scripts are not run: not those that calculate a field, nor those that check or format a value;
- XFA, a second description of a form, is not read or written. It is left out of the output, which would show old values
  otherwise. A form that is XFA alone is refused;
- the output of an encrypted file is not encrypted.

**Signed files.** The new values are appended and the bytes that were signed stay as they are, so the signature can still be
checked; a note says whether its rules allow the change. `--flatten` rewrites the file, and its signatures are gone.

A file whose list of pages is damaged is listed but not filled; `pdfblood pages FILE --keep 1-z -o copy.pdf` makes a sound copy first.

## merge, split, rotate, pages

```sh
pdfblood merge cover.pdf report.pdf --pages 2-9 annex.pdf -o all.pdf
pdfblood split all.pdf -o parts                  # one file for each page: parts/all-01.pdf, parts/all-02.pdf, ...
pdfblood split all.pdf --bookmarks -o chapters   # one for each bookmark at the top: chapters/all-01-07.pdf, ...
pdfblood split all.pdf --ranges 1-3,4-9,10- -o parts
pdfblood rotate scan.pdf --by 90 --pages 2,5- -o upright.pdf
pdfblood pages all.pdf --keep 3,1-2 -o some.pdf  # these pages in this order; z-1 is all of them backwards
pdfblood pages all.pdf --drop 4 -o rest.pdf
```

These commands write new files and never change the ones they read. An output that is also an input, under any name or link,
is refused, also when it is the file behind standard input or standard output. A file that is there already is replaced only
with `--force`. The new file gets its name when it is complete: until then it is `.pdfblood-....tmp` beside it, and nothing
is left of it when something goes wrong. When `split` is stopped or fails on the way, the parts that are complete by then
stay. A link in the directory that has the name of a part is never followed; `--force` replaces the link itself. `--pages` of
`merge` is for the file named before it. `--by` adds to the turn a page has. The parts of `split` are named after the file
and their pages. `-o -` writes to standard output, once the file is complete: until then all of it is in memory.
`pdfblood merge --help` and the like tell the options of one command.

`--json` prints what was written, its size and all notes. `output` is the name of the file as it is, not as messages show it;
for a name that is not UTF-8 there is also `output_hex`, its bytes.

A file that is replaced keeps its permissions, and a link to it stays a link. Its owner, its extended attributes and access
lists, and other hard links to it are not carried over: the new file is another one with the same name. It is on the disk
before it takes the place of the old one, so that a power cut leaves one of the two.

Files over 1 GiB are refused, for editing as for reading. So is an output that would be more than 100 times as large as its input and
100 MB: that comes only of files that are made to fill a disk.

**What is kept.** Pages look the same and give the same text. They keep the size, turn and resources they take over from
the document. Links, bookmarks, named destinations, page labels, annotations, form fields and layers go along, and lead to
the same pages as before. When files are merged, or a page is taken twice, names that are in use already (destinations, form
fields, fonts of the form, attachments) get a `-2` in the second, and everything that uses
them follows, but for scripts, which are not changed. Title, author,
metadata, language and viewer settings are those of the first file. Tags for accessibility stay when all pages of a
document are there, in a merged file too.

The metadata may claim PDF/A or PDF/UA. When the claim no longer holds, because tags are left out or a file without that claim
is added, a note says so; the metadata is not changed.

Bookmarks and named destinations that lead to none of the pages taken are left out with those pages; a bookmark that stands
over one that stays is kept.

**What else is left out**, and always said on standard error:

- a link to a page that is not in the output keeps its place on the page and leads nowhere;
- tags, article threads, document scripts and the XFA description of a form, when only some pages are taken; XFA also when
  files are merged. The fields of the form stay;
- private data of programs, when only some pages are taken: `/PieceInfo`, keys that no page has by the standard, and those of
  notes, fields, bookmarks, destinations, layers and page labels that lead to other objects;
- alternative settings of the layers, unless the document is alone and whole;
- with `split`, attachments of the document and the colour profile for printing (a PDF/A keeps the profile). `pages` and
  `merge --pages` keep both; a note says so for attachments, since these can belong to other pages.

When a page is taken alone, fonts, images and layers whose names its content does not use stay behind, and so do the form fields of
other pages. That holds also where the file lists them for every page, or for a drawing, a pattern, a note, a font or a form on it: all
their content is searched for names. A name counts wherever it stands, so an image can come along because a font or a word on the page is
called the same. Where content cannot be read, or the lists would grow out of proportion, all that is listed there is kept, and a note
says so. Without a note, what a drawing or an action names under a key that is not in the standard also comes along.

What a page uses comes whole: a font with all its letters, a form field with the value it shares with its other places, a note with
the one that it answers. What describes the document as a whole also stays: title, author and metadata, and the titles of bookmarks over
one that is kept.

**Encryption and signatures.** An encrypted file opens with `PDFBLOOD_PASSWORD`; the output is not encrypted, which is said.
One password serves all files of a `merge`. Signatures hold for the bytes of the original only: they are kept as they are, no
viewer will take them for valid, and that is said.

**Damaged files.** What can be read is written into a sound file, the damage is reported and the status is 6. A file whose
pages cannot be found is refused, and then nothing is written. The data of fonts and images is copied without being looked
into: damage inside it goes along unnoticed. That of the content of pages is noticed when only some of them are taken.
Wrong lengths of streams are corrected, with a note. `split` looks at all names first and writes nothing when one of them is
taken.

**Size and speed.** Streams that are compressed already are copied as they are; others are compressed when that makes them
smaller. Objects go into object streams (PDF 1.5), but for PDF/A-1, which does not allow them. The same input always gives the
same bytes. Only one document is held in memory at a time, and the data of large images goes from file to file.

Checked on 1,616 PDFs from public test collections, many of them odd or damaged: 82 were refused with a reason. The pages of
the others look the same to the pixel and give the same text after they were merged, split, turned and put in another order,
as far as Poppler can draw them (it cannot in 17), but for 28 damaged files.
