# Robustness

What pdfblood does with damaged and hostile files, and how that is tested.

Input is treated as hostile: time, memory and recursion are bounded, a limit that leaves content out is reported, and a
file that changes while it is read gives a clean error. Files are read whole, up to 1 GiB. The work a file may take is
counted (512 MiB of content, or 100 times the file if that is more; a character counts as 16 bytes): one that asks for more
is read up to that point and each further page says it was not read. Putting text in the order of reading and looking for
tables have a budget apart (3 million words and shapes, and one more for each byte of the file): beyond it pages are given
line by line, which is said on standard error. The check allows each
hostile input of `tools/hostile.py` 20 seconds of the processor, and more on a computer that a fixed piece of work shows to be slower. Looking into pictures has a budget of its own, so it never costs the file any text: a file whose pictures
use it up has the rest of them judged by their size.

Memory: what is kept of one file is bounded by its size, 128 MB for a small one; the check fails if a hostile input takes
400 MB beyond the file itself. Should that ever not hold, the program has a ceiling of its own: 2 GB (more for files over
340 MB, never over three quarters of the machine's memory), or what `--max-memory` says. The file that reaches it ends
with an error and status 6, what was written of it stands and its JSON is closed, and the other files are read as usual.

The files are read by a second process whose output goes through the first. So a fault of pdfblood that ends it (status
7) costs the file that caused it and no other, and no line is lost or written twice. With `--json` and `--jsonl` a page
is written once it is complete, so the JSON is valid whenever that process ends; the first one holds one page at most.
Standard input, which cannot be read twice, is read by itself. With `--jobs N` the files share one limit: each has a
small part of it, a file that needs more waits for its turn and is then read alone, and at most 16 are worked on at
once. All the hostile inputs together take under 500 MB with 8 or with 16 jobs, and the check fails above 1 GB. On
macOS, whose memory functions give less back to the system, one takes up to 700 MB and all together 1.3 GB, and the
check allows 800 MB and 1.5 GB. On Windows a job object holds the second process: it ends with the first, however that
ends, and has a second limit of twice the ceiling and 256 MB on what it asks for, used or not. The cryptography used to open encrypted files is unaudited.

`tools/fuzz.py` builds PDFs from their objects, damages the objects and writes them out well formed; `tools/mutants.py`
damages bytes of good files and lists every run that loses text without saying so. `fuzz.py --drawn` makes pages crowded
with rules, shades and words, `fuzz.py --numbers` puts numbers of any size into content, matrices, boxes and fonts, and
`fuzz.py --pictures` damages pictures.

The picture decoders are tested sample by sample: `tests/pictures` holds small pictures in every codec beside the samples
they must give, which are the picture that went in or what libjpeg-turbo and OpenJPEG make of the file.
`tools/gen_decoder_cases.py` writes them, and with `--check` compares them with pdfium.

Not implemented: rendering, OCR, writing PDFs, the structure tree, certificate encryption.

