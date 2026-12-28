![pdfblood turns 364 PDF pages into Markdown in 0.435 s, 118 times faster than PyMuPDF4LLM, in 19.4 MB of memory, 22 times less. Every table is exact on 59 % of the pages, against 41 %. One 7.7 MB binary](https://raw.githubusercontent.com/ohernandezdev/pdfblood/main/docs/demo.gif)

# pdfblood

[![npm version](https://img.shields.io/npm/v/pdfblood?style=for-the-badge&labelColor=1a1a1a&color=8a0303&logo=npm&logoColor=white)](https://www.npmjs.com/package/pdfblood)
[![Written in Blood](https://img.shields.io/badge/written_in-Blood-8a0303?style=for-the-badge&labelColor=1a1a1a&logo=data:image/svg%2bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0iI2U1MzgzYiI%2BPHBhdGggZD0iTTEyIDEuNVM0LjUgMTAgNC41IDE1LjJhNy41IDcuNSAwIDAgMCAxNSAwQzE5LjUwMCAxMCAxMiAxLjUwMCAxMiAxLjUwMHoiLz48L3N2Zz4%3D)](https://github.com/anomalyco/blood)
[![830 pages a second to Markdown](https://img.shields.io/badge/speed-830_pages%2Fs-c1121f?style=for-the-badge&labelColor=1a1a1a)](docs/benchmark.md)
[![One 7.7 MB binary](https://img.shields.io/badge/binary-7.7_MB-c1121f?style=for-the-badge&labelColor=1a1a1a)](docs/benchmark.md#speed-memory-and-size)
[![Linux, macOS and Windows](https://img.shields.io/badge/runs_on-Linux_%7C_macOS_%7C_Windows-444?style=for-the-badge&labelColor=1a1a1a)](#limits)
[![Agent skill](https://img.shields.io/badge/AI_agents-skill_included-444?style=for-the-badge&labelColor=1a1a1a)](skills/pdfblood/SKILL.md)
[![MIT licence](https://img.shields.io/badge/licence-MIT-444?style=for-the-badge&labelColor=1a1a1a)](LICENSE)

**Read, edit and fill PDFs: one small program instead of several packages.**

Tables and clean Markdown come out of a PDF. Merged, split, turned and filled PDFs come out too. For people, pipelines and
AI agents. Written in [Blood](https://github.com/anomalyco/blood), our own code, MIT.

<!-- numbers: top -->
- **Better.** Every table is exact on 59 % of the business pages; the next tool measured gets 41 %.
- **Faster.** 364 pages to Markdown in 0.44 s, 22 times as fast as the next one. Merges, splits and turns pages 2 to 5 times as fast.
- **Lighter.** One binary of 7.7 MB: no Python, no Java, no models. That Markdown takes 19 MB of memory; the next lightest takes 192 MB.
<!-- end -->

## Install

**With your agent.** Copy this and paste it to Claude Code, Codex, Cursor or the one you use:

```
Install pdfblood and use it whenever you work with PDFs: to read them, get tables or pictures
out, merge, split, turn or reorder pages, and fill forms.
1. Install it with the first of these that this computer has:
   npm:             npm install -g pdfblood
   pip:             pip install pdfblood
   Homebrew:        brew install ohernandezdev/tap/pdfblood
   Linux or macOS:  curl -fsSL https://github.com/ohernandezdev/pdfblood/releases/latest/download/install.sh | sh
   Windows:         irm https://github.com/ohernandezdev/pdfblood/releases/latest/download/install.ps1 | iex
2. If there is npx, add the skill: npx -y skills add ohernandezdev/pdfblood -g -y
Then check it with: pdfblood --version
```

**Linux and macOS:**

```sh
curl -fsSL https://github.com/ohernandezdev/pdfblood/releases/latest/download/install.sh | sh
```

**Windows**, in PowerShell:

```powershell
irm https://github.com/ohernandezdev/pdfblood/releases/latest/download/install.ps1 | iex
```

**Or with what you have:** `pip install pdfblood`, `brew install ohernandezdev/tap/pdfblood` or `npm install -g pdfblood`.
To try it first: `uvx pdfblood read report.pdf` or `npx -y pdfblood read report.pdf`.

## Read

![On the left, a page of a PDF: a report to the US Congress with a table of the energy that servers use, in three scenarios over five years. On the right, a terminal with the command "pdfblood markdown server-energy.pdf" and the same table as Markdown, number by number](https://raw.githubusercontent.com/ohernandezdev/pdfblood/main/docs/example.png)

| `pdfblood` ... | What it gives |
|---|---|
| `read` | Markdown within a size limit, for agents: start here. `--find WORDS` searches |
| `markdown` | headings, paragraphs, lists and tables, in reading order |
| `tables` | tables, with lines or without; `--csv`, `--json` |
| `text` | text, page by page; `--layout` keeps the places |
| `words`, `chars` | words or characters with their boxes |
| `inspect` | which pages are text, a scan or empty, and what needs OCR |
| `info` | encryption, page count and sizes |

Each takes a file or `-` for standard input, and all but `read` many files or a folder. Most give JSON. A damaged file is read as
far as it goes, and what is missing is said.

**A 16-page report as one CSV**

```console
$ pdfblood tables --csv warn-report.pdf > notices.csv
pdfblood: note: pages 2-16: the first table continues the last one of the page before
$ head -3 notices.csv
Notice Date,Effective,Received,Company,City,No. Of,Layoff/Closure
06/22/2015,03/25/2016,07/01/2015,Maxim Integrated Product,San Jose,150,Closure Permanent
06/30/2015,08/29/2015,07/01/2015,McGraw-Hill Education,Monterey,137,Layoff Unknown at this time
```

**The lines you need from a long file, with their pages**

```console
$ pdfblood read warn-report.pdf --find 'Motorola|NetApp'
<!-- warn-report.pdf, 16 pages -->
<!-- page 3, lines with matches -->
| 08/13/2015 | 10/23/2015 | 08/13/2015 | Motorola Mobility LLC | Sunnyvale | 213 | Layoff Permanent |
<!-- page 14, lines with matches -->
| 03/01/2016 | 04/30/2016 | 03/03/2016 | NetApp, Inc. | Sunnyvale | 376 | Layoff Permanent |

<!-- next: pdfblood read warn-report.pdf --pages 3,14 -->
```

## Edit

| `pdfblood` ... | What it makes |
|---|---|
| `merge` | one file of several, or of some of their pages |
| `split` | a file for each page, every N pages, each range or each bookmark |
| `pages` | pages in a new order, or without some |
| `rotate` | turned pages |
| `form` | a filled form, from JSON or one value at a time; `--flatten` fixes it; alone it lists the fields |
| `images` | the pictures of the pages, as files |

`-o` names the new file or folder, and the file you start from is never changed. Links, bookmarks, form fields and layers go
along, and what cannot is named.

**Two files into one, and one into its chapters**

```console
$ pdfblood merge server-energy.pdf warn-report.pdf --pages 1-2 -o both.pdf
pdfblood: note: left out: the tags for accessibility, which describe the whole document
both.pdf: 3 pages, 62761 bytes
$ pdfblood split attention-paper.pdf --bookmarks -o chapters
pdfblood: note: 67 links to pages in other parts lead nowhere now
pdfblood: note: left out: private data of programs, which can lead to other pages
chapters/attention-paper-01.pdf: page 1, 89899 bytes
chapters/attention-paper-02-05.pdf: pages 2-5, 396932 bytes, 'Introduction'
chapters/attention-paper-06.pdf: page 6, 111939 bytes, 'Why Self-Attention'
[...]
```

**A form filled from JSON**

```console
$ echo '{"City 1": "Bergen", "State 1": "ND", "RadioButton6": "Off", "RadioButton7": "Female"}' > patient.json
$ pdfblood form medicare-forms.pdf --fill patient.json -o filled.pdf
filled.pdf: 4 fields filled, 185961 bytes
```

**The pictures of a paper**

```console
$ pdfblood images attention-paper.pdf -o pictures
pictures/p003-01.png	page 3	1520x2239	500 dpi
pictures/p004-01.png	page 4	445x884	500 dpi
pictures/p004-02.png	page 4	835x1282	500 dpi
```

**From Python**, after `pip install pdfblood`

```python
import pdfblood

with pdfblood.open("warn-report.pdf") as pdf:
    table = pdf.pages[0].extract_table()
print(len(table), "rows, the first company is", table[1][3])
```

```text
37 rows, the first company is Maxim Integrated Product
```

`merge`, `split`, `fill_form` and `extract_images` are there too: [Python](docs/python.md).

The files of all examples are public: `python3 benchmark/files.py` downloads them, and a test compares every output on this
page with what the program prints.

## Benchmark

**Tables**, on 97 pages from real business documents. The quality test is our own:
[how it was done, and the full comparison](docs/benchmark.md).

<!-- numbers: exact-tables -->
| | pdfblood | PyMuPDF4LLM | opendataloader | pdfplumber |
|---|---|---|---|---|
| Pages with every table exact | **59 %** (`tables`: **58 %**) | 41 % | 37 % | 25 % (against `tables`) |
<!-- end -->

**New files**, in a test of our own as well: [what counts as right](docs/benchmark.md#new-files).

<!-- numbers: making -->
| | pdfblood | Next best |
|---|---|---|
| Edits that came out right | **268 of 268** | 240 (qpdf) |
| Forms filled and flattened without a fault | **48 of 48** | 22 (pdf-lib) |
| Kinds of picture with the right pixels | **55 of 55** | 48 (pdfimages) |
<!-- end -->

**Speed and memory** you can measure yourself: `python3 benchmark/run.py`. For the native programs (pdfblood, pdftotext, qpdf,
pdfimages) the start is counted; for the tools in Python, Java and JavaScript it is not.

<!-- numbers: chart -->
![Time and peak memory to turn 364 pages into Markdown: pdfblood 0.44 s and 19 MB; opendataloader 9.6 s and 1298 MB; MarkItDown 15 s and 192 MB; PyMuPDF4LLM 51 s and 431 MB](https://raw.githubusercontent.com/ohernandezdev/pdfblood/main/docs/speed.svg)
<!-- end -->

<!-- numbers: speed -->
| | | 364 pages | Peak memory | On disk |
|---|---|---|---|---|
| Plain text | pdfblood | **0.25 s** | **16 MB** | **7.7 MB** |
|  | PyMuPDF | 0.61 s | 64 MB | 257 MB |
|  | pdftotext | 0.78 s | 22 MB | part of Poppler |
|  | pdfplumber | 13 s | 124 MB | 56 MB |
| Tables | pdfblood | **0.31 s** | **17 MB** | **7.7 MB** |
|  | pdfplumber | 14 s | 140 MB | 56 MB |
| Markdown with tables | pdfblood | **0.44 s** | **19 MB** | **7.7 MB** |
|  | opendataloader | 9.6 s | 1298 MB | 25 MB and Java |
|  | MarkItDown | 15 s | 192 MB | 192 MB |
|  | PyMuPDF4LLM | 51 s | 431 MB | 257 MB |
<!-- end -->

**Editing** the same files:

<!-- numbers: edit -->
| | Merge into one | Split into pages | Turn all pages | Peak memory |
|---|---|---|---|---|
| pdfblood | **64 ms** | **157 ms** | **82 ms** | **16 MB** |
| qpdf | 345 ms | 391 ms | 387 ms | 93 MB |
| pdf-lib | 937 ms | 1.65 s | 1.20 s | 267 MB |
| pypdf | 1.27 s | 2.6 s | 2.0 s | 135 MB |
<!-- end -->

**Pictures** of the same files:

<!-- numbers: pictures -->
| | All pictures of 17 files |
|---|---|
| pdfblood | **541 ms** |
| PyMuPDF | 1.11 s |
| pdfimages | 3.3 s |
<!-- end -->

<!-- numbers: conditions -->
17 public PDFs, 364 pages, one process per file, medians of 3 to 10 runs, AMD Ryzen 7 9800X3D 8-Core Processor, 2026-12-27 and 2026-12-28, pdfblood at `9c1d077`.
<!-- end -->

[How it was measured, with versions](docs/benchmark.md#speed-memory-and-size)

## Limits

- No OCR: it names the pages that need it.
- It does not change the text or the pictures on a page.
- New files are not encrypted. Files over 1 GiB are not taken.
- Forms: no XFA, and scripts are not run.
- Linux (x86-64, arm64), macOS 15 or later on Apple silicon, Windows 10 or later (x86-64, tested on 11).
- It is version 0.2.0, written in a language that is still pre-alpha.

Everything else is in the [reference](docs/reference.md), and what happens with damaged and hostile files in
[robustness](docs/robustness.md).

## Build it yourself

You need git, curl and Clang 16 or later (`sudo apt install git curl clang`, or `xcode-select --install` on macOS). The rest
is the [Blood](https://github.com/anomalyco/blood) compiler, which goes in `~/.blood`:

```sh
git clone https://github.com/ohernandezdev/pdfblood
cd pdfblood
curl -fsSL https://blood-lang.org/install.sh | sh -s -- --version "$(cat .blood-version)"
scripts/build.sh
./pdfblood read report.pdf
```

The build takes some seconds and writes one file, `./pdfblood`. To have the command everywhere, copy it to a folder of your
`PATH`: `mkdir -p ~/.local/bin && cp pdfblood ~/.local/bin/`.

Tests, benchmark and packaging: [development](docs/development.md).

## Licence

MIT, see [LICENSE](LICENSE). The notices of the data and libraries inside the binary are in
[THIRD_PARTY.md](THIRD_PARTY.md) and `pdfblood --licenses`.
