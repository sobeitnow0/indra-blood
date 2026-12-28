# Benchmark

Two tests: the quality of what is read, and speed, memory and size. The best of each row or group is bold.

## Quality

The figures in brackets are 95 % intervals.

<!-- numbers: quality-full -->
| | pdfblood | PyMuPDF4LLM | opendataloader | pdfplumber |
|---|---|---|---|---|
| Tables, `tables` command: every table of the page exact (97 pages) | **58 %** (47–67) | – | – | 25 % (15–34) |
| Tables, Markdown: every table of the page exact (97 pages) | **59 %** (49–68) | 41 % (31–52) | 37 % (27–49) | – |
| Whole page usable as it is (80 pages) | **76 %** (66–85) | 65 % (54–75) | 59 % (48–68) | – |
| Headings (F1) (80 pages) | 0.83 (0.73–0.91) | **0.92** (0.88–0.96) | – | – |
<!-- end -->

<!-- numbers: quality-source -->
Measured on 27 December 2026, default settings, against pdfplumber 0.11.11; opendataloader 2.7.0, local mode; PyMuPDF4LLM 2.3, default layout mode, OCR off. The tables of pdfblood are those of `355973c`; the whole pages and their headings were read on `f10ff1b`, an earlier build of the same day. 0.2.0 reads the same, byte for byte. On whole pages the difference to PyMuPDF4LLM may be chance; the one to opendataloader is not.
<!-- end -->

- **Tables**: 97 pages with tables from real business documents, one page per publisher, most of them in Spanish and
  English. A page counts when every table on it has the right rows, columns and text. Few of the pages are invoices.
- **Whole pages and headings**: 80 random pages. The examiner judged them without seeing the names of the tools.
- It is our own test. One AI examiner chose the reference answers and gave the verdicts. The pages are not published, so
  these figures cannot be repeated from this repository. The table pages were scored again on the later build, where
  Markdown went from 57 % to 59 %; nobody read the whole pages again.

pdfplumber has no Markdown output, so it is compared by its tables alone, with the `tables` command.

### New files

Merging, splitting, turning and choosing pages:

<!-- numbers: making-edits -->
| | Of | pdfblood | qpdf | pypdf | pdf-lib |
|---|---|---|---|---|---|
| Edits that came out right | 268 | **268** | 240 | 230 | 166 |
| Pages and text | 268 | **268** | 262 | 262 | 232 |
| Links | 103 | **103** | 87 | 98 | 67 |
| Bookmarks | 57 | **57** | 34 | **57** | 16 |
| Page labels | 41 | **41** | **41** | 13 | 12 |
| Form fields | 25 | **25** | 24 | 24 | 6 |
| Damaged files: edits that came out right | 61 | **61** | 47 | 47 | 50 |
<!-- end -->

Forms:

<!-- numbers: making-forms -->
| | Of | pdfblood | pypdf | pdf-lib |
|---|---|---|---|---|
| Forms filled and flattened without a fault | 48 | **48** | 19 | 22 |
| Values shown in their box | 1,512 | **1,512** | 96.4 % | 63.6 % |
| Values still shown after flattening | 1,512 | **1,512** | 94.7 % | 57.6 % |
<!-- end -->

Pictures:

<!-- numbers: making-pictures -->
| | Of | pdfblood | pdfimages | PyMuPDF | pypdf |
|---|---|---|---|---|---|
| Kinds of picture with the right pixels | 55 | **55** | 48 | 47 | 41 |
<!-- end -->

<!-- numbers: making-source -->
Measured on 28 December 2026, pdfblood at `9c1d077`, against qpdf 12.4.4, pypdf 7.4.2, pdf-lib 1.17.1; pictures also against pdfimages (`-png`) and PyMuPDF.
<!-- end -->

- **Edits**: 93 PDF files. An edit counts when `qpdf --check` accepts the new file and all of this is right: the pages, to the pixel, their
  text, and their links, bookmarks, page labels and form fields. An edit without an output counts as wrong in every row. The rows from
  links down count only the edits whose pages have such a thing. qpdf merges with the first file as the base, the way that keeps most.
- **Pages and text alone** are no reason to choose between these tools: there the difference to qpdf and pypdf is small.
- **Damaged files**: 61 edits of 21 files. Right is a page that looks as before the damage, or as MuPDF shows the damaged file.
  The others were refused or came out wrong. pdfblood said that it had repaired something in 47 of 47 outputs where it had to.
- **Forms**: 48 public forms of 26 publishers, with 1,512 values. A form counts when each value is stored, shown in its box, and still
  there when the fields are made part of the page. pdfblood found all 2,803 fields of these forms, and refused wrong data by the name of the field
  in 101 of 101 trials.
- **Pictures**: 55 ways to keep a picture in a PDF: depths, colours, masks and compressions. They were chosen to be hard, not drawn at
  random. On 32 real files the tools are level: pdfblood and `pdfimages` 32 of 32, pypdf 31 of 32, PyMuPDF 29 of 30.
- It is our own test, and its files are not published. The set was kept apart from development. The first run gave 266 of 268
  edits; the fault behind the two was mended, and this is the run after it.

## Speed, memory and size

<!-- numbers: speed-full -->
| | | 364 pages | Peak memory | On disk | Pages per second | Version |
|---|---|---|---|---|---|---|
| Plain text | pdfblood | **0.25 s** | **16 MB** | **7.7 MB** | 1444 | 0.2.0 |
|  | PyMuPDF | 0.61 s | 64 MB | 257 MB | 593 | 2.3 |
|  | pdftotext | 0.78 s | 22 MB | part of Poppler | 467 | 26.01.0 |
|  | pdfplumber | 13 s | 124 MB | 56 MB | 27 | 0.11.11 |
| Tables | pdfblood | **0.31 s** | **17 MB** | **7.7 MB** | 1170 | 0.2.0 |
|  | pdfplumber | 14 s | 140 MB | 56 MB | 27 | 0.11.11 |
| Markdown with tables | pdfblood | **0.44 s** | **19 MB** | **7.7 MB** | 837 | 0.2.0 |
|  | opendataloader | 9.6 s | 1298 MB | 25 MB and Java | 38 | 2.7.0 |
|  | MarkItDown | 15 s | 192 MB | 192 MB | 25 | 0.1.10 |
|  | PyMuPDF4LLM | 51 s | 431 MB | 257 MB | 7 | 2.3 |
<!-- end -->

<!-- numbers: load -->
In the rounds of 2026-12-28 other programs kept 1.9 of the 16 threads busy in the median and 3.9 at most; the load of the system was 4.1 to 6.4. 21 rounds with more were repeated. Those of MarkItDown (markdown), PyMuPDF4LLM (markdown), opendataloader (markdown), pdfplumber (tables), pdfplumber (text) are from 2026-12-27, from the same computer when it was idle.
<!-- end -->

<!-- numbers: conditions -->
17 public PDFs, 364 pages, one process per file, medians of 3 to 10 runs, AMD Ryzen 7 9800X3D 8-Core Processor, 2026-12-27 and 2026-12-28, pdfblood at `9c1d077`.
<!-- end -->

Editing and pictures, on the same files:

<!-- numbers: written-full -->
| | | Time | Peak memory | Files written | Size of them | Version |
|---|---|---|---|---|---|---|
| Merge into one | pdfblood | **64 ms** | **15 MB** | 1 | 15 MB | 0.2.0 |
|  | qpdf | 345 ms | 93 MB | 1 | 16 MB | 12.4.4 |
|  | pdf-lib | 937 ms | 267 MB | 1 | 15 MB | 1.17.1 |
|  | pypdf | 1.27 s | 135 MB | 1 | 16 MB | 7.4.2 |
| Split into pages | pdfblood | **157 ms** | **16 MB** | 364 | 40 MB | 0.2.0 |
|  | qpdf | 391 ms | 32 MB | 364 | 43 MB | 12.4.4 |
|  | pdf-lib | 1.65 s | 155 MB | 364 | 43 MB | 1.17.1 |
|  | pypdf | 2.6 s | 57 MB | 364 | 48 MB | 7.4.2 |
| Turn all pages | pdfblood | **82 ms** | **12 MB** | 17 | 15 MB | 0.2.0 |
|  | qpdf | 387 ms | 27 MB | 17 | 16 MB | 12.4.4 |
|  | pdf-lib | 1.20 s | 159 MB | 17 | 16 MB | 1.17.1 |
|  | pypdf | 2.0 s | 70 MB | 17 | 18 MB | 7.4.2 |
| Pictures | pdfblood | **541 ms** | 56 MB | 106 | 11 MB | 0.2.0 |
|  | PyMuPDF | 1.11 s | 114 MB | 134 | 9.5 MB | 2.3 |
|  | pdfimages | 3.3 s | **21 MB** | 579 | 7.8 MB | 26.01.0 |
<!-- end -->

- **Files**: `benchmark/files.txt` lists them with address and digest. They were picked by one rule, not by their results:
  documents of 15 to 60 pages from the test files of five PDF projects (not all there are), and five papers from arXiv.
- **Time**: the sum over all files of the median time of each. For the native programs (pdfblood, pdftotext, qpdf and
  pdfimages) it is the whole process, start included. For the others the clock starts after imports, models and a first
  small file. opendataloader starts Java for every file: the time of a file of one page is taken off. What is read is
  thrown away; new files are written to the disk.
- **Editing**: *merge* makes one file of all, in one run. *Split* writes a file for each page and *turn* rotates all pages by
  90 degrees, file by file. After each run the pages of the new files are counted, and too few make it a failure.
- **Pictures**: all that the pages of a file show, written to a folder: `pdfblood images`, `pdfimages -all`, and in PyMuPDF
  `extract_image`. They do not write the same number of files. pdfblood writes each picture once, with its mask in it;
  PyMuPDF each object once, without its mask; pdfimages a picture again each time it is drawn, and masks by themselves.
- **Memory**: the most that any of the files needed, all processes of the tool added up.
- **On disk**: the pdfblood binary; for the Python tools all that `pip install` brings, without Python itself. For
  opendataloader Java comes on top.
- **Settings**: defaults, one file at a time. OCR is off in PyMuPDF4LLM and picture output in opendataloader, which makes
  both faster. qpdf runs without options
  for the size of the output. A tool may use several threads for one file; pdfblood uses one.
- **Computer**: one process at a time, the tools by turns: in each round every tool goes over all files once, the native ones
  twice. A round in which other programs were too busy is repeated. `benchmark/results.json` notes for each round how
  many threads they used, and the load of the system. The slow readers were not measured again on the second day. pdftotext and
  PyMuPDF, which were, took a little longer on it than on the first, so mixing the two days does not favour pdfblood.
- The numbers say nothing about scans, or about files of hundreds of pages.

To run it (Linux, with [uv](https://docs.astral.sh/uv/); Java for opendataloader, npm for pdf-lib, and qpdf and Poppler if you want them in it):

```sh
scripts/build.sh
python3 benchmark/run.py          # or only a part: --tasks edit
python3 benchmark/render.py
```

Every single time is in `benchmark/results.json`.
