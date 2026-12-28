"""Feeds damaged and hostile files to the binary.

A run passes when every command ends with a documented exit status (never a trap or a signal), within 20 s and 400 MB of
peak memory beyond the size of the file. Inputs: the `from-oss-fuzz` files of the corpus, seeded truncations and
mutations of the corpus, and hand-built bombs.

Also: every /Encrypt entry given wrong values; a large file truncated, and one that grows, while it is being read; files
near and over the size limit; damage that loses text and has to be said; and all the bombs at once with several jobs,
which must stay under 1 GB together and give the same output as one job.

  hostile.py                 everything
  hostile.py --mutants 40    more mutations per file
  hostile.py --part bombs    one part: oss-fuzz, bombs, small, pictures, annotations, cuts
  hostile.py --part bombs --share 1/4   the first of four shares of the bombs, which take the longest
  hostile.py --files 100     cut and mutate a seeded sample of that many files
"""

import argparse
import hashlib
import itertools
import os
import pathlib
import random
import signal
import struct
import subprocess
import sys
import threading
import time
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from processes import BIN, ROOT, WINDOWS, measured

if not WINDOWS:
    import resource

# ru_maxrss is in KiB, on macOS in bytes
RSS_UNIT = 1024 if sys.platform == "darwin" else 1
ALLOWED = {0, 2, 3, 4, 5, 6}
# of the processor, on the computer where the limits were set; `slowdown` tells how much longer this one may take
SECONDS = 20.0
PACE = 0.108
# the memory functions of macOS give less back to the system
RSS_KB = (800 if sys.platform == "darwin" else 400) << 10
TOGETHER_KB = (1536 << 10) if sys.platform == "darwin" else 1 << 20
COMMANDS = [
    ["text"],
    ["markdown"],
    ["words", "--json"],
    ["tables", "--json"],
    ["tables", "--strategy", "text", "--json"],
    ["info", "--json"],
    ["inspect", "--look", "--json"],
    ["text", "--layout"],
    ["words", "--crop", "0,0,300,300", "--set", "x_tolerance_ratio=0.2", "--json"],
    ["tables", "--set", "vertical_strategy=text", "--set", "text_layout=true", "--set", "snap_tolerance=0", "--json"],
    ["tables", "--set", "intersection_tolerance=1000000", "--set", "join_tolerance=1000000", "--json"],
    ["text", "--layout", "--set", "x_density=0.02", "--set", "y_density=0.02"],
    ["read"],
    ["read", "--find", "a|line 3"],
]
# damage has to be said by each way of reading a file
SAY_COMMANDS = [["text"], ["words", "--json"], ["markdown"], ["inspect"], ["read"]]


def pdf(objects: list[bytes], root: int = 1, xref: bool = True) -> bytes:
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    if xref:
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
        for o in offsets:
            out += b"%010d 00000 n \n" % o
        out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, root, start)
    return bytes(out)


def stream(data: bytes, extra: bytes = b"", flate: bool = True) -> bytes:
    if flate:
        data = zlib.compress(data, 9)
        extra += b" /Filter /FlateDecode"
    return b"<< /Length %d%s >>\nstream\n%s\nendstream" % (len(data), extra, data)


def one_page(content: bytes, resources: bytes = b"<< /Font << /F1 4 0 R >> >>", more: list[bytes] = [], flate: bool = True, **kw) -> bytes:
    return pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 5 0 R /Resources %s >>" % resources,
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            stream(content, flate=flate),
            *more,
        ],
        **kw,
    )


def bombs() -> dict[str, bytes]:
    out = {}
    out["flate-bomb"] = one_page(b" " * (400 << 20))
    out["many-chars"] = one_page(b"BT /F1 12 Tf 72 700 Td " + b"(" + b"a" * 1000 + b") Tj " * 1 + b"(aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa) Tj " * 200_000 + b"ET")
    out["many-lines"] = one_page(b"".join(b"%d 0 m %d 800 l S 0 %d m 800 %d l S " % (i, i, i, i) for i in range(0, 20000)))
    out["grid"] = one_page(b"".join(b"%d 0 m %d 790 l S 0 %d m 600 %d l S " % (i, i, i, i) for i in range(0, 790, 4)))
    out["deep-arrays"] = one_page(b"[" * 2_000_000 + b"]" * 2_000_000 + b" TJ")
    out["deep-dicts"] = one_page(b"<< /a " * 1_000_000 + b">> " * 1_000_000 + b"BDC")
    out["many-operands"] = one_page(b"1 " * 3_000_000 + b"re f")
    out["many-q"] = one_page(b"q " * 3_000_000 + b"Q " * 3_000_000)
    out["huge-path"] = one_page(b"0 0 m " + b"1 1 l " * 3_000_000 + b"S")
    out["many-subpaths"] = one_page(b"0 0 m 1 1 l " * 1_000_000 + b"S")
    out["curves"] = one_page(b"0 0 m " + b"1 1 2 2 3 3 c " * 500_000 + b"S")
    out["self-form"] = one_page(b"/X Do", b"<< /XObject << /X 6 0 R >> >>", [stream(b"/X Do /X Do", b" /Type /XObject /Subtype /Form /BBox [0 0 1 1] /Resources << /XObject << /X 6 0 R >> >>")])
    chain = []
    for i in range(40):
        chain.append(stream(b"/X Do " * 8, b" /Type /XObject /Subtype /Form /BBox [0 0 1 1] /Resources << /XObject << /X %d 0 R >> >>" % (7 + i)))
    chain.append(stream(b"BT ET", b" /Type /XObject /Subtype /Form /BBox [0 0 1 1]"))
    out["form-fanout"] = one_page(b"/X Do", b"<< /XObject << /X 6 0 R >> >>", chain)
    out["page-cycle"] = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [2 0 R 3 0 R] /Count 9 >>", b"<< /Type /Pages /Kids [2 0 R 3 0 R] >>"])
    out["many-pages-one-object"] = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [%s] >>" % (b"3 0 R " * 200_000), b"<< /Type /Page >>"])
    out["ref-cycle"] = one_page(b"BT /F1 12 Tf (x) Tj ET", b"5 0 R", [b"6 0 R"])
    out["length-lies"] = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] >>", b"<< /Type /Page /Contents 4 0 R >>", b"<< /Length 99999999999 >>\nstream\nBT ET\nendstream"])
    cmap = b"begincmap\n" + b"100 beginbfrange\n" + b"<0000> <ffff> <0041>\n" * 100 + b"endbfrange\n" * 1 + b"endcmap"
    out["cmap-bomb"] = one_page(b"BT /F1 12 Tf (ab) Tj ET", b"<< /Font << /F1 6 0 R >> >>", [b"<< /Type /Font /Subtype /Type0 /BaseFont /A /Encoding /Identity-H /DescendantFonts [7 0 R] /ToUnicode 8 0 R >>", b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /A /W [%s] >>" % (b"0 65535 500 " * 5000), stream(cmap)])
    # many fonts, each with large tables: the budgets must hold across the whole document
    wide = b"begincmap\n100 beginbfrange\n" + b"".join(b"<%04x> <%04x> <0041>\n" % (i * 600, i * 600 + 599) for i in range(100)) + b"endbfrange\nendcmap"
    again = b"begincmap\n" + (b"100 beginbfrange\n" + b"<0000> <ffff> <0041>\n" * 100 + b"endbfrange\n") * 300 + b"endcmap"
    type0 = b"<< /Type /Font /Subtype /Type0 /Encoding /%s %s/DescendantFonts [<< /Subtype /CIDFontType0 /CIDSystemInfo << /Registry (Adobe) /Ordering (%s) >> /W [0 60000 500] >>] >>"
    simple = b"<< /Type /Font /Subtype /Type1 /BaseFont /A /ToUnicode 5 0 R >>"
    for name, font, count, cmap_stream in [
        ("fonts-shared-tounicode", type0 % (b"Identity-H", b"/ToUnicode 5 0 R ", b"Identity"), 1000, wide),
        ("fonts-collection", type0 % (b"UniCNS-UCS2-H", b"", b"CNS1"), 3000, wide),
        ("simple-fonts-shared-tounicode", simple, 3000, wide),
        ("tounicode-repeated-ranges", simple, 3, again),
    ]:
        content = b"BT " + b"".join(b"/F%d 9 Tf (ab) Tj " % i for i in range(count)) + b"ET"
        names = b" ".join(b"/F%d %d 0 R" % (i, 6 + i) for i in range(count))
        out[name] = pdf(
            [
                b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                b"<< /Type /Page /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << %s >> >> >>" % names,
                stream(content),
                stream(cmap_stream),
                *[font] * count,
            ]
        )
    out["widths-bomb"] = one_page(b"BT /F1 12 Tf (ab) Tj ET", b"<< /Font << /F1 6 0 R >> >>", [b"<< /Type /Font /Subtype /TrueType /BaseFont /A /FirstChar -2000000000 /Widths [%s] >>" % (b"1 " * 500_000)])
    out["huge-numbers"] = one_page(b"BT /F1 " + b"9" * 400 + b" Tf " + b"-" + b"9" * 400 + b" 1e999 Td (abc) Tj ET " + b"9" * 500 + b" 0 m 1 1 l S")
    out["huge-mediabox"] = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] >>", b"<< /Type /Page /MediaBox [%s %s %s %s] /Rotate 99999999999999999999 >>" % (b"9" * 400, b"-" + b"9" * 400, b"9" * 400, b"9" * 400)])
    out["xref-size"] = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [] >>"], xref=False) + b"xref\n0 2000000000\ntrailer\n<< /Size 2000000000 /Root 1 0 R >>\nstartxref\n20\n%%EOF\n"
    out["objstm-lies"] = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", stream(b"9 0 10 5 " * 3, b" /Type /ObjStm /N 500000000 /First 4000000000")], xref=False)
    out["predictor"] = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] >>", b"<< /Type /Page /Contents 4 0 R >>", stream(b"x" * 1000, b" /DecodeParms << /Predictor 12 /Columns 999999999 /Colors 999999 /BitsPerComponent 77 >>")])
    out["lzw"] = one_page(b"", more=[]).replace(b"/FlateDecode", b"/LZWDecode  ")
    out["inline-image-unterminated"] = one_page(b"BI /W 1 /H 1 ID " + b"E" * 3_000_000)
    out["unterminated"] = one_page(b"(" * 3_000_000)
    # hostile encryption dictionaries
    base = one_page(b"BT /F1 12 Tf (x) Tj ET")
    for name, entry in {
        "r6-empty-strings": b"/V 5 /R 6 /CF << /StdCF << /CFM /AESV3 >> >> /StmF /StdCF /StrF /StdCF",
        "r6-short-strings": b"/V 5 /R 6 /CF << /StdCF << /CFM /AESV3 >> >> /StmF /StdCF /StrF /StdCF /O <00> /U <00> /OE <00> /UE <00>",
        "r3-huge-length": b"/V 2 /R 3 /Length 99999999999 /O <00> /U <00> /P 99999999999999999999",
        "r4-no-filters": b"/V 4 /R 4 /StmF /Missing /StrF /Missing",
    }.items():
        trailer = b"/Encrypt << /Filter /Standard %s >> /ID [<00>] /Root" % entry
        out[f"encrypt-{name}"] = base.replace(b"/Root", trailer, 1)
    # text placed far out, for layout padding
    out["far-text"] = one_page(b"".join(b"BT /F1 12 Tf %d %d Td (x) Tj ET " % (10 ** (i % 9), 10 ** (i % 7)) for i in range(5000)))
    deep = [stream(b"/X Do", b" /Type /XObject /Subtype /Form /BBox [0 0 1 1] /Resources << /XObject << /X %d 0 R >> >>" % (7 + i)) for i in range(20_000)]
    out["forms-20000-deep"] = one_page(b"/X Do", b"<< /XObject << /X 6 0 R >> >>", deep)
    nodes = [b"<< /Type /Pages /Kids [%d 0 R] >>" % (i + 3) for i in range(20_000)]
    out["page-tree-20000-deep"] = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", *nodes, b"<< /Type /Page >>"])
    # 2,000 pages sharing one stream that inflates to 60 MB: the work limit, not the page count, sets the time
    shared = stream(b" " * 60_000_000 + b"BT /F1 12 Tf 72 700 Td (x) Tj ET")
    pages = [b"<< /Type /Page /Parent 2 0 R /Contents 3 0 R >>"] * 2000
    kids = b" ".join(b"%d 0 R" % (4 + i) for i in range(len(pages)))
    out["shared-content-pages"] = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [%s] >>" % kids, shared, *pages])
    # inline images that each send the search for their end to the end of the content, or unpack to much
    picture = b"BI /W 9 /H 9 /BPC 8 /CS /G /F /%s ID %s EI Q\n"
    packed = zlib.compress(bytes(4_000_000), 9)
    for name, code, data in (("hex", b"AHx", b"00"), ("runs", b"RL", b"\x7e"), ("jpeg", b"DCT", b"x"), ("flate", b"Fl", packed), ("broken-flate", b"Fl", packed[:-40] + b"\xff" * 40)):
        one = picture % (code, data)
        out[f"inline-ends-{name}"] = one_page(one * (40_000_000 // len(one)))
    # a page of many parts, all one stream that breaks off near its end
    broken = bytearray(zlib.compress(b" " * 200_000_000, 9))
    broken[-3000:-2900] = b"\xff" * 100
    parts = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents [%s] >>" % (b"4 0 R " * 400)
    out["contents-that-break"] = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", parts, b"<< /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream" % (len(broken), broken)])
    # memberships that share one long list of layers, each asked for over and over
    count = 20_000
    names = b" ".join(b"/L%d << /Type /OCMD /OCGs 6 0 R /P /AllOn >>" % i for i in range(count))
    marked = b"".join(b"/OC /L%d BDC EMC " % i for i in range(count))
    out["layers-that-share-a-list"] = one_page(marked * 20, b"<< /Properties << %s >> >>" % names, [b"[" + b"7 0 R " * 100_000 + b"]", b"<< /Type /OCG >>"])
    out["empty"] = b""
    out["header-only"] = b"%PDF-1.7\n"
    out["garbage"] = bytes(random.Random(7).randbytes(1 << 20))
    out["obj-lines"] = b"%PDF-1.4\n" + b"1 0 obj\n" * 300_000
    out["huge-obj-number"] = b"%PDF-1.4\n99999999999999999999 99999999999 obj\n<</Type/Catalog>>\nendobj\ntrailer<</Root 99999999999999999999 0 R>>\n"
    return out


def annotation_bombs(rng: random.Random, each: int) -> dict[str, bytes]:
    """The annotation cases with changed bytes, and pages whose annotations ask for far too much."""
    out = {}
    for path in sorted((ROOT / "tests" / "cases").glob("N*.pdf")):
        data = path.read_bytes()
        for i in range(each):
            damaged = bytearray(data)
            for _ in range(rng.choice([1, 2, 5, 20])):
                damaged[rng.randrange(len(data))] = rng.choice([0, 32, 47, 60, 62, 91, 93, 255, rng.randrange(256)])
            out[f"{path.stem}:{i}"] = bytes(damaged)

    def noted(annots: bytes, more: list[bytes]) -> bytes:
        page = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 5 0 R /Resources << /Font << /F1 4 0 R >> >> /Annots %s >>" % annots
        return pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", page, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", stream(b"BT /F1 12 Tf 72 700 Td (x) Tj ET"), *more])

    def shared(annots: bytes, more: list[bytes]) -> bytes:
        page = b"<< /Type /Page /Contents 3 0 R /Annots %s >>" % annots
        return pages_with(300, page, [stream(b" "), *more])

    form = b"/Subtype /Form /BBox [0 0 100 20] /Resources << /Font << /F1 4 0 R >> >>"
    note = b"<< /Subtype /Widget /FT /Tx /Rect [72 %d 172 %d] /V (value %d) %s >>"
    heavy = stream(b"BT /F1 1 Tf (0123456789012345678901234567890123456789) Tj ET " * 20000, form)
    out["a thousand boxes with one long appearance"] = noted(b"[" + b" ".join(note % (i % 700, i % 700 + 20, i, b"/AP << /N 6 0 R >>") for i in range(1000)) + b"]", [heavy])
    out["fifty thousand values in one place"] = noted(b"[" + b" ".join(note % (600, 620, i, b"/DA (/F1 0 Tf)") for i in range(50000)) + b"]", [])
    out["a value of a million letters"] = noted(b"[<< /Subtype /Widget /FT /Tx /Ff 4096 /DA (/F1 0 Tf) /Rect [72 72 100 100] /V 6 0 R >>]", [stream(b"word " * 200000)])
    out["ten thousand appearances of another long value"] = noted(b"[" + b"<< /Subtype /Widget /FT /Tx /Rect [72 72 172 92] /AP << /N 6 0 R >> /V 7 0 R >> " * 10_000 + b"]", [stream(b"BT /F1 9 Tf (shown) Tj ET", form), stream(b"word " * 200000)])
    sizes = b" ".join(b"<< /Subtype /Stamp /Rect [72 700 172 720] /AP << /N %d 0 R >> >>" % (6 + i) for i in range(300))
    out["stamps of every size"] = noted(b"[" + sizes + b"]", [stream(b"BT /F1 %.9f Tf %s ET" % (1.06 ** (i - 150), b"(xxxxxxxxxxxxxxxxxxxx) Tj " * 200), form) for i in range(300)])
    out["300 pages with a hundred thousand links"] = shared(b"4 0 R", [b"[" + b"<< /Subtype /Link /AP 0 >> " * 100_000 + b"]"])
    out["300 pages with fifty thousand values"] = shared(b"4 0 R", [b"[" + b" ".join(note % (600, 620, i, b"/DA (/F1 0 Tf)") for i in range(50000)) + b"]"])
    out["300 pages with a value of a million letters"] = shared(b"[<< /Subtype /Widget /FT /Tx /Ff 4096 /DA (/F1 0 Tf) /Rect [72 72 100 100] /V 4 0 R >>]", [stream(b"word " * 200000)])
    out["300 pages with choices of many"] = shared(b"5 0 R", [b"[" + b"[(a) (b)] " * 10000 + b"]", b"[" + b"<< /Subtype /Widget /FT /Ch /Rect [72 72 172 92] /V (z) /Opt 4 0 R >> " * 3000 + b"]"])
    out["parents in a ring"] = noted(b"[<< /Subtype /Widget /Rect [72 72 172 92] /Parent 6 0 R >>]", [b"<< /Parent 7 0 R >>", b"<< /Parent 6 0 R >>"])
    out["a choice of many"] = noted(b"[" + b"<< /Subtype /Widget /FT /Ch /Rect [72 72 172 92] /V (z) /Opt 6 0 R >> " * 3000 + b"]", [b"[" + b"[(a) (b)] " * 10000 + b"]"])
    return out


def pages_with(count: int, page: bytes, more: list[bytes]) -> bytes:
    """`count` pages, all the same dictionary; `more` are the objects from 3 on."""
    first = 3 + len(more)
    kids = b" ".join(b"%d 0 R" % (first + i) for i in range(count))
    return pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /MediaBox [0 0 612 792] /Kids [%s] >>" % kids, *more, *[page] * count])


def repeated_work() -> dict[str, bytes]:
    """Small files that have the same thing read, searched or stored again and again."""
    out = {}
    catalog = b"<< /Type /Catalog /Pages 2 0 R >>"
    helvetica = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    # scanning: every object looks for the next one, or for an `endstream`, up to the end of the file
    out["one-line-objects"] = b"%PDF-1.4\n" + b"1 0 obj<</a 1>>endobj " * 400_000
    out["scan-without-endstream"] = b"%PDF-1.4\n" + b"1 0 obj<<>>stream\n" * 300_000
    n = 60_000
    parts = b" ".join(b"%d 0 R" % (4 + i) for i in range(n))
    out["load-without-endstream"] = pdf([catalog, b"<< /Type /Pages /Kids [3 0 R] >>", b"<< /Type /Page /Contents [%s] >>" % parts, *[b"<< /Length 99999999 >>\nstream\nq"] * n])
    # pages that share their content
    chars = stream(b"BT /F1 12 Tf 1 0 0 1 72 700 Tm " + b"(aaaa aaaa aaaa aaaa aaaa aaaa) Tj " * 50_000 + b"ET")
    out["pages-share-many-chars"] = pages_with(2000, b"<< /Type /Page /Contents 3 0 R /Resources << /Font << /F1 4 0 R >> >> >>", [chars, helvetica])
    lines = stream(b"".join(b"%d 0 m %d 800 l S 0 %d m 800 %d l S " % (i % 600, i % 600, i % 790, i % 790) for i in range(5000)))
    out["pages-share-many-lines"] = pages_with(2000, b"<< /Type /Page /Contents 3 0 R >>", [lines])
    # and pages crowded with what the searches for tables and columns compare
    rng = random.Random(3)
    plain = b"<< /Type /Page /Contents 3 0 R /Resources << /Font << /F1 4 0 R >> >> >>"

    def words(spots, size: int) -> bytes:
        return b"BT /F1 %d Tf " % size + b"".join(b"1 0 0 1 %.1f %.1f Tm (%d) Tj " % (x, y, i % 997) for i, (x, y) in enumerate(spots)) + b"ET "

    grid = b"".join(b"10 %d m 590 %d l S " % (i * 6, i * 6) for i in range(130)) + b"".join(b"%d 0 m %d 790 l S " % (i * 9, i * 9) for i in range(66))
    shades = b"".join(b"%.2f g %.1f %.1f %.1f %.1f re f " % (rng.random(), rng.uniform(0, 600), rng.uniform(0, 790), rng.uniform(1, 90), rng.uniform(1, 40)) for _ in range(8000)) + b"0 g "
    out["crowded-figures"] = pages_with(40, plain, [stream(words([(6 * (i % 100) + 1, 3 * (i // 100) + 1) for i in range(26_000)], 2)), helvetica])
    out["crowded-grid"] = pages_with(60, plain, [stream(grid + words([(9 * (i % 66) + 1, 6 * (i // 66) + 1) for i in range(8500)], 3)), helvetica])
    out["crowded-shades"] = pages_with(60, plain, [stream(shades + words([(rng.uniform(0, 600), rng.uniform(0, 790)) for _ in range(8000)], 5)), helvetica])
    # and the same crowd again and again, four times what may be arranged
    out["crowded-pages"] = pages_with(200, plain, [stream(words([(rng.uniform(0, 600), rng.uniform(0, 790)) for _ in range(60_000)], 9)), helvetica])
    # the pages sampled for Markdown are held until they are written
    out["crowded-curves"] = pages_with(30, plain, [stream(b"".join(b"%d %d m %d %d %d %d %d %d c f " % (i % 600, i * 7 % 790, i % 50, i % 60, i % 70, i % 80, i % 90, i % 99) for i in range(300_000))), helvetica])
    cut = zlib.compress(b" " * 50_000_000, 9)[:-20]
    out["pages-share-damaged-content"] = pages_with(2000, b"<< /Type /Page /Contents 3 0 R >>", [b"<< /Filter /FlateDecode /Length %d >>\nstream\n%s\nendstream" % (len(cut), cut)])
    rows = stream(b"\0" * 10, b" /DecodeParms << /Predictor 12 /Columns 16000000 /Colors 4 >>")
    out["predictor-with-huge-rows"] = pages_with(2000, b"<< /Type /Page /Contents 3 0 R >>", [rows])
    # an object that unpacks to millions of small values
    for name, unit in {"nulls": b"[null null null null]", "empty-keys": b"<<//////////////>>", "keys-of-null": b"<</ null/ null/ null>>", "numbers": b"0 ", "names": b"/a"}.items():
        packed = stream(b"9 0 [" + unit * (60_000_000 // len(unit)) + b"]", b" /Type /ObjStm /N 1 /First 4")
        out[f"packed-{name}"] = pdf([catalog, b"<< /Type /Pages /Kids [3 0 R] >>", b"<< /Type /Page /Contents 9 0 R /Resources 9 0 R >>", packed], xref=False)
    # fonts that share a stream which unpacks to 60 MB
    count = 2000
    content = stream(b"BT " + b"".join(b"/F%d 9 Tf (ab) Tj " % i for i in range(count)) + b"ET")
    names = b" ".join(b"/F%d %d 0 R" % (i, 6 + i) for i in range(count))
    type0 = b"<< /Type /Font /Subtype /Type0 /Encoding /Identity-H /ToUnicode 5 0 R /DescendantFonts [<< /Subtype /CIDFontType0 >>] >>"
    long = b"1 beginbfchar " + b"".join(b"<%04x> <%s> " % (i, b"0041" * 32000) for i in range(300)) + b"endbfchar"
    blank = b" " * 60_000_000
    for name, font, shared in [
        ("tounicode", type0, blank),
        ("font-program", b"<< /Type /Font /Subtype /Type1 /BaseFont /X /FontDescriptor << /FontFile 5 0 R >> >>", blank),
        ("long-text", type0, long),
    ]:
        page = b"<< /Type /Page /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << %s >> >> >>" % names
        out[f"fonts-share-{name}"] = pdf([catalog, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", page, content, stream(shared), *[font] * count])
    out["one-string-of-long-texts"] = one_page(b"BT /F1 9 Tf <" + b"0001" * 200_000 + b"> Tj ET", b"<< /Font << /F1 6 0 R >> >>", [type0.replace(b"5 0 R", b"7 0 R"), stream(long)])
    # each page has a font of its own with a name of 20,000 letters, and each page looks at all the fonts so far
    count = 2000
    fonts = [b"<< /Type /Font /Subtype /Type1 /BaseFont /F%d%s >>" % (i, b"A" * 20_000) for i in range(count)]
    offsets = b" ".join(b"%d %d" % (5 + count + i, at) for i, at in enumerate(itertools.accumulate([0, *(len(f) + 1 for f in fonts[:-1])])))
    held = stream(offsets + b" " + b" ".join(fonts), b" /Type /ObjStm /N %d /First %d" % (count, len(offsets) + 1))
    pages = [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 3 0 R /Resources << /Font << /F1 %d 0 R >> >> >>" % (5 + count + i) for i in range(count)]
    out["long-font-names"] = pdf([catalog, b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % (5 + i) for i in range(count)), count), stream(b"BT /F1 9 Tf 9 700 Td (ab) Tj ET"), held, *pages], xref=False)
    # a name looked for among 200,000, a million times
    image = stream(b"", b" /Type /XObject /Subtype /Image /Width 1 /Height 1")
    many = b"<< /XObject << %s /X 6 0 R >> >>" % b" ".join(b"/Y%d 6 0 R" % i for i in range(200_000))
    out["resource-lookups"] = one_page(b"/Y0 Do " * 1_000_000, many, [image])
    draws = [b"<< /Type /Page /Contents [%s] /Resources << /XObject << /X 5 0 R >> >> >>" % (b"4 0 R " * 90_000 + b"6 0 R"), stream(b" "), image, stream(b"/X Do " * 1_000_000)]
    out["many-parts-many-draws"] = pdf([catalog, b"<< /Type /Pages /Kids [3 0 R] >>", *draws])
    # 128 cross-reference streams, each naming the one before
    chain = bytearray(b"%PDF-1.4\n1 0 obj\n<</Type/Catalog/Pages 2 0 R>>\nendobj\n2 0 obj\n<</Type/Pages/Kids[]>>\nendobj\n")
    table, before = zlib.compress(b"\1\0\0\0\x09\0" * 400_000, 9), 0
    for i in range(128):
        start = len(chain)
        chain += b"%d 0 obj\n<</Type/XRef/W[1 4 1]/Size 400000/Root 1 0 R/Prev %d/Length %d/Filter/FlateDecode>>\nstream\n%s\nendstream\nendobj\n" % (3 + i, before, len(table), table)
        before = start
    out["xref-chain"] = bytes(chain) + b"startxref\n%d\n%%%%EOF\n" % before
    # integers no index can be added to
    far = b"9" * 40 + b".0"
    out["far-first-char"] = one_page(b"BT /F1 9 Tf (ab) Tj ET", b"<< /Font << /F1 6 0 R >> >>", [b"<< /Type /Font /Subtype /TrueType /BaseFont /A /FirstChar %s /Widths [1 2 3] /Encoding << /Differences [%s /a /b] >> >>" % (far, far)])
    out["far-cid-widths"] = one_page(b"BT /F1 9 Tf (ab) Tj ET", b"<< /Font << /F1 6 0 R >> >>", [type0.replace(b"/ToUnicode 5 0 R ", b"").replace(b"CIDFontType0", b"CIDFontType0 /W [%s [1 2 3] %s %s 4]" % (far, far, far))])
    return out


def said_losses() -> dict[str, bytes]:
    """Good one-page files with one change each that loses text: every one must end with status 6."""
    text = b"BT /F1 12 Tf 72 700 Td (kept) Tj ET\n"
    fonts = b"<< /Font << /F1 4 0 R /F2 6 0 R >> >>"
    wide = b"<< /Type /Font /Subtype /Type0 /BaseFont /W /Encoding /Identity-H /ToUnicode 7 0 R /DescendantFonts [<< /Type /Font /Subtype /CIDFontType2 >>] >>"
    cmap = b"begincmap 1 begincodespacerange <0000> <ffff> endcodespacerange\n3 beginbfchar <0001> <0041> <0002> <0042> <0003> <0043> endbfchar endcmap"
    two = text + b"BT /F2 12 Tf 72 600 Td <000100020003> Tj ET"

    def document(content: bytes = two, font: bytes = wide, unicode: bytes = cmap, flate: bool = False) -> bytes:
        # what changes after it was written does so in bytes that no checksum covers
        return one_page(content, fonts, [font, stream(unicode, flate=flate)], flate=False)

    good = document()
    helvetica = b"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >>"
    plain = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R %s >>" % helvetica, stream(text, flate=False)])
    form = stream(b"BT /F1 12 Tf (value) Tj ET", b" /Subtype /Form /BBox [0 0 100 20] /Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >>", flate=False)
    noted = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Annots [6 0 R] %s >>" % helvetica, stream(text, flate=False), form, b"<< /Type /Annot /Subtype /Widget /FT /Tx /Rect [72 600 172 620] /AP << /N 5 0 R >> >>"])
    out = {
        "good": good,
        "good with a form": noted,
        "good and plain": plain,
        "contents-key": plain.replace(b"/Contents", b"/Contemts"),
        "annotations-key": noted.replace(b"/Annots", b"/Annott"),
        "appearance-cut": noted.replace(b"(value) Tj ET", b"(value  Tj ET"),
        "appearance-lost": noted.replace(b"/N 5 0 R", b"/N 9 0 R"),
        "good, an annotation that is not in the file": noted.replace(b"[6 0 R]", b"[8 0 R]"),
        "contents-key-non-ascii": plain.replace(b"/Contents", b"/Conten\xe9s"),
        "count-above-pages": plain.replace(b"/Count 1", b"/Count 2"),
        "font-key": document(font=wide.replace(b"/ToUnicode", b"/ToUnicodf")),
        "font-subtype": document(font=wide.replace(b"CIDFontType2", b"CIDFintType2")),
        "map-entry-lost": document(unicode=cmap.replace(b"<0002> <0042>", b"")),
        "map-digit": document(unicode=cmap.replace(b"<0002>", b"<00\0\x012>")),
        "map-section-open": document(unicode=cmap.replace(b"<0042>", b"(042>")),
        "map-without-filter": document().replace(cmap, zlib.compress(cmap).ljust(len(cmap))),
        "map-not-a-stream": good.replace(b"stream\nbegincmap", b"strdam\nbegincmap"),
        "hex-digit": document(two.replace(b"<0001", b"<00z1")),
        "half-a-code": document(two.replace(b"<0001", b"<01")),
        "zeros-between-operators": document(two.replace(b"Td <", b"\0\0 <")),
        "zeros-in-a-string": document(two.replace(b"kept", b"k\0\0\0\0pt")),
        "zero-in-a-number": document(two.replace(b"600", b"6\x000")),
        "operand-lost": document(two.replace(b"72 600 Td", b"600 Td")),
        "operand-kind": document(two.replace(b"> Tj", b"> TJ")),
        "font-name-lost": document(two.replace(b"/F2 12", b"2 12")),
        "do-swallowed": document(two + b" q /F1Do Q"),
        "string-never-closed": document(two.replace(b"(kept)", b"(kept")),
        "operators-in-a-dictionary": document(b"/P << /MCI Tj ET /P << /MCID 3 >> BDC EMC " + two),
    }
    # without a cross-reference table, so that the file is scanned
    objects = plain[: plain.index(b"xref\n")]
    tail = b"trailer\n<< /Root 1 0 R >>\n"
    out["good, scanned"] = objects + tail
    newer = objects + objects[objects.index(b"4 0 obj") :].replace(b"kept", b"new ")
    out["good, newer object, scanned"] = newer + tail
    out["object-header-lost"] = (newer[: newer.rindex(b"4 0 obj")] + b"\0" * 7 + newer[newer.rindex(b"4 0 obj") + 7 :]) + tail
    out["file-ends-in-an-object"] = objects + b"9 0 obj\n<< /Type /Font /Widths [ 1 2"
    out["update-cut"] = plain + b"4 0 obj\n<< /Length 9 >>\nstream\nBT"
    return out


def beside(action):
    """Does something while the program reads; what comes back waits for its end. A process of its own, but on Windows, which
    cannot copy one: a thread and the fork of `run` would not go together."""
    if WINDOWS:
        other = threading.Thread(target=action)
        other.start()
        return other.join
    pid = os.fork()
    if pid == 0:
        action()
        os._exit(0)
    return lambda: os.waitpid(pid, 0)


def grows_while_read(work: pathlib.Path, check_one) -> None:
    """Appends to a file from another process while the command reads it."""
    target = work / "growing.pdf"
    whole = one_page(b"BT /F1 12 Tf 72 700 Td (x) Tj ET") + b"\n" * (30 << 20)
    for i in range(6):
        target.write_bytes(whole)

        def grow() -> None:
            with target.open("ab") as f:
                for _ in range(200):
                    f.write(b"9 0 obj\n<< /Growing true >>\nendobj\n" * 5000)

        done = beside(grow)
        check_one(f"growing-{i}", target)
        done()
    target.unlink()


def near_the_limit(work: pathlib.Path) -> list[tuple[str, pathlib.Path, int]]:
    """A readable file just under 1 GiB and one over it, both sparse: name, path and the status to expect."""
    under, over = work / "under-1-gib.pdf", work / "over-1-gib.pdf"
    size = 1 << 30
    image = b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /Length %d >>\nstream\n" % (size - 5000)
    start = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>", stream(b"BT /F1 12 Tf 72 700 Td (x) Tj ET")], xref=False)
    with under.open("wb") as f:
        f.write(start + b"5 0 obj\n" + image)
        f.seek(size - 5000, 1)
        f.write(b"\nendstream\nendobj\ntrailer\n<< /Root 1 0 R >>\n")
    with over.open("wb") as f:
        f.truncate(size + 1)
    return [("under-1-gib", under, 6), ("over-1-gib", over, 4)]


def all_at_once(binary: str, paths: list[pathlib.Path], jobs: int, out: pathlib.Path, command: tuple[str, ...] = ("text",)) -> tuple[int, int, bytes]:
    """Status, peak memory and a digest of what one run over many files gives."""
    if WINDOWS:
        with out.open("wb") as f:
            code, _, _, peak = measured([binary, *command, "--jsonl", "--jobs", str(jobs), *map(str, paths)], 600, f, subprocess.DEVNULL)
        with out.open("rb") as f:
            return code, peak, hashlib.file_digest(f, "sha256").digest()
    pid = os.fork()
    if pid == 0:
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.dup2(fd, 1)
        os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
        os.execv(binary, [binary, *command, "--jsonl", "--jobs", str(jobs), *map(str, paths)])
    _, status, usage = os.wait4(pid, 0)
    with out.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").digest()
    return os.waitstatus_to_exitcode(status), usage.ru_maxrss // RSS_UNIT, digest


def picture_fuzz(rng: random.Random, each: int) -> dict[str, bytes]:
    """The picture cases with damaged pictures, and pictures that ask for far too much."""
    out = {}
    for path in sorted((ROOT / "tests" / "cases").glob("S*.pdf")):
        data = path.read_bytes()
        start = data.rfind(b"/Subtype /Image")
        if start < 0:
            continue
        start = data.index(b"stream\n", start) + 7
        end = data.index(b"\nendstream", start)
        for i in range(each):
            damaged = bytearray(data)
            reach = min(end - start, rng.choice([64, 400, end - start]))
            for _ in range(rng.choice([1, 3, 20, 200])):
                damaged[start + rng.randrange(reach)] = rng.choice([0, 255, 127, rng.randrange(256)])
            out[f"{path.stem}:{i}"] = bytes(damaged)
    image = b"/Type /XObject /Subtype /Image /ColorSpace /DeviceGray /BitsPerComponent %d /Width %d /Height %d"
    place = b"q 612 0 0 792 0 0 cm /I Do Q "
    use = b"<< /XObject << /I 6 0 R >> >>"
    out["thousands of whole-page pictures"] = one_page(place * 20000, use, [stream(b"\x80" * 10000, image % (8, 100, 100))])
    out["a picture of 65535 by 65535"] = one_page(place, use, [stream(bytes(1000), image % (1, 65535, 65535))])
    out["a picture of 120 million samples"] = one_page(place, use, [stream(bytes(15_000_000), image % (1, 12000, 10000))])
    many = b" ".join(b"/I%d %d 0 R" % (k, 6 + k) for k in range(300))
    out["many large pictures"] = one_page(b" ".join(b"q 612 0 0 792 0 0 cm /I%d Do Q" % k for k in range(300)), b"<< /XObject << %s >> >>" % many, [stream(bytes(4_000_000), image % (1, 8000, 4000))] * 300)
    return out


def large_pictures() -> dict[str, bytes]:
    """Rows of dots the size of letters, in pictures of 9 to 100 million samples: every codec that can say it shortly."""
    out = {}
    for width, height in ((2600, 3500), (5000, 7000), (8600, 11600)):
        row = b"\xff" * (width // 80) + (b"\x00\x00\xff" * (width // 24))[: width // 8 - 2 * (width // 80)] + b"\xff" * (width // 80)
        data = b"".join((row if y % (height // 50) < height // 110 and 5 < y // (height // 50) < 45 else b"\xff" * len(row)) for y in range(height))
        entries = b" /Type /XObject /Subtype /Image /ColorSpace /DeviceGray /BitsPerComponent 1 /Width %d /Height %d" % (8 * len(row), height)
        out[f"dots-{width}"] = one_page(b"q 612 0 0 792 0 0 cm /I Do Q", b"<< /XObject << /I 6 0 R >> >>", [stream(data, entries)])
    return out


def picture_bombs() -> dict[str, bytes]:
    """Small pictures that ask for far more room or work than the PDF says they have."""

    def image(width: int, height: int, data: bytes, codec: bytes, extra: bytes = b"") -> bytes:
        return stream(data, b" /Type /XObject /Subtype /Image /ColorSpace /DeviceGray /BitsPerComponent 8 /Width %d /Height %d /Filter /%s %s" % (width, height, codec, extra), flate=False)

    def many(count: int, picture: bytes, side: int = 612) -> bytes:
        content = b"".join(b"q %d 0 0 792 0 0 cm /I%d Do Q " % (side, i) for i in range(count))
        return one_page(content, b"<< /XObject << %s >> >>" % b" ".join(b"/I%d %d 0 R" % (i, 6 + i) for i in range(count)), [picture] * count)

    def marker(kind: int, body: bytes) -> bytes:
        return b"\xff" + bytes([kind]) + struct.pack(">H", len(body) + 2) + body

    out = {}
    # JPEG 2000: sizes, coding style, step sizes, tile parts
    def sizes(width: int, height: int, tile: int, parts: int = 1) -> bytes:
        return marker(0x51, struct.pack(">HIIIIIIIIH", 0, width, height, 0, 0, tile, tile, 0, 0, parts) + b"\x07\x01\x01" * parts)

    def style(layers: int = 1, blocks: int = 0) -> bytes:
        return marker(0x52, b"\0\0" + struct.pack(">H", layers) + bytes([0, 0, 4, 4, blocks, 1]))

    def tile(number: int, length: int) -> bytes:
        return b"\xff\x90" + struct.pack(">HHIBB", 10, number, length, 0, 1)

    steps = marker(0x5C, b"\x40\x40")
    out["jpx sizes said 4000 times"] = many(1, image(100, 100, b"\xff\x4f" + sizes(255, 255, 1) * 4000 + style() + steps + tile(0, 0) + b"\xff\x93", b"JPXDecode"))
    out["jpx 65000 tiles of 65535 layers"] = many(1, image(255, 255, b"\xff\x4f" + sizes(255, 255, 1) + style(65535) + steps + b"".join(tile(i, 16) + b"\xff\x93\0\0" for i in range(65000)), b"JPXDecode"))
    out["jpx rules in every tile"] = many(1, image(255, 255, b"\xff\x4f" + sizes(255, 255, 1, 60) + style() + steps + b"".join(tile(i, 28) + style() + b"\xff\x93" for i in range(60000)), b"JPXDecode"))
    out["jpx a segment for every pass"] = many(4, image(64, 64, b"\xff\x4f" + sizes(64, 64, 64) + style(65535, 4) + steps + tile(0, 0) + b"\xff\x93\xe0" + b"\xf0\0" * 600_000, b"JPXDecode"))
    out["jpx without a coding style"] = many(1, image(64, 64, b"\xff\x4f" + sizes(64, 64, 64) + steps + tile(0, 0) + b"\xff\x93\0\0", b"JPXDecode"))
    # fax: a line takes one bit
    out["fax with lines of 65535"] = many(4, image(1, 65535, b"\xff" * 20000, b"CCITTFaxDecode", b"/DecodeParms << /K -1 /Columns 65535 >>"), 14000)
    # JBIG2 and JPEG that are larger inside than outside
    region = struct.pack(">IIII", 8900, 8900, 0, 0)
    segments = b"".join(struct.pack(">IBBBI", i, kind, 0, 1, len(body)) + body for i, (kind, body) in enumerate([(48, region + b"\0\0\0"), (38, region + b"\0\x06\x05\xf0" + b"\x55\xaa" * 50)]))
    out["jbig2 larger inside"] = many(200, image(8, 8, segments, b"JBIG2Decode"))
    codes = marker(0xC4, b"\0\1" + bytes(16)) + marker(0xC4, b"\x10\1" + bytes(16)) + marker(0xDB, b"\0" + b"\1" * 64)
    scans = (marker(0xDA, b"\1\1\0\0\x3f\0") + bytes(10)) * 60
    for name, kind, width, height in (("jpeg larger inside", 0xC0, 65500, 1800), ("progressive jpeg larger inside", 0xC2, 6300, 6300)):
        frame = marker(kind, struct.pack(">BHHB", 8, height, width, 1) + b"\1\x11\0")
        out[name] = many(200, image(8, 8, b"\xff\xd8" + codes + frame + scans + b"\xff\xd9", b"DCTDecode"))
    out["forty large pictures"] = many(40, stream(b"\x80" * 16_000_000, b" /Type /XObject /Subtype /Image /ColorSpace /DeviceGray /BitsPerComponent 8 /Width 4000 /Height 4000"), 14000)
    return out


def encrypt_fuzz() -> dict[str, bytes]:
    """Every entry of an /Encrypt dictionary replaced by every kind of wrong value."""
    base = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
                stream(b"BT /F1 12 Tf 72 700 Td (x) Tj ET")])
    hex32 = b"<" + b"00112233445566778899aabbccddeeff" * 2 + b">"
    hex48 = b"<" + b"00112233445566778899aabbccddeeff" * 3 + b">"
    usual = {
        "V": b"4", "R": b"4", "Length": b"128", "P": b"-4", "O": hex32, "U": hex32, "OE": hex32, "UE": hex32,
        "CF": b"<< /StdCF << /CFM /AESV2 >> >>", "StmF": b"/StdCF", "StrF": b"/StdCF", "Filter": b"/Standard", "EncryptMetadata": b"true",
    }
    newest = {**usual, "V": b"5", "R": b"6", "Length": b"256", "O": hex48, "U": hex48, "CF": b"<< /StdCF << /CFM /AESV3 >> >>"}
    wrong = {
        "empty": b"", "zero": b"0", "minus": b"-1", "huge": b"99999999999999999999", "float": b"1.5e30", "nostring": b"()",
        "nul": b"<00>", "long": b"(" + b"a" * 4000 + b")", "array": b"[]", "dict": b"<<>>", "name": b"/Nothing", "dangling": b"999 0 R",
    }
    out = {}
    for label, entries in (("r4", usual), ("r6", newest)):
        for key in entries:
            for kind, value in wrong.items():
                body = b" ".join(b"/%s %s" % (k.encode(), value if k == key else v) for k, v in entries.items())
                trailer = b"/Encrypt << %s >> /ID [<00> <00>] /Root" % body
                out[f"{label}-{key}-{kind}"] = base.replace(b"/Root", trailer, 1)
    return out


def truncated_while_read(binary: str, work: pathlib.Path, check_one) -> None:
    """Shortens a large file 0 to 160 ms after the command starts on it."""
    big = work / "big.pdf"
    whole = pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                 b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
                 stream(b"BT /F1 12 Tf 72 700 Td (x) Tj ET"), stream(os.urandom(200 << 20), flate=False)])
    for i, delay in enumerate(range(0, 170, 8)):
        big.write_bytes(whole)

        def cut() -> None:
            time.sleep(delay / 1000)
            os.truncate(big, len(whole) // (2 + i % 5))

        done = beside(cut)
        check_one(f"truncated-after-{delay}ms", big)
        done()
    big.unlink()


def mutate(data: bytes, rng: random.Random) -> bytes:
    b = bytearray(data)
    for _ in range(rng.choice([1, 1, 2, 5, 20])):
        if not b:
            break
        kind = rng.randrange(6)
        at = rng.randrange(len(b))
        if kind == 0:
            b[at] ^= 1 << rng.randrange(8)
        elif kind == 1:
            del b[at : at + rng.choice([1, 4, 64, 1000])]
        elif kind == 2:
            b[at:at] = b[rng.randrange(len(b)) :][: rng.choice([4, 64, 500])]
        elif kind == 3:
            digits = [i for i in range(at, min(len(b), at + 3000)) if 48 <= b[i] <= 57]
            if digits:
                i = rng.choice(digits)
                b[i : i + 1] = rng.choice([b"0", b"-1", b"99999999999", b"18446744073709551616", b"2147483647", b"."])
        elif kind == 4:
            names = [b"/Length", b"/Kids", b"/Contents", b"/Font", b"/Filter", b"/Root", b"/W", b"/Widths", b"/N", b"/First"]
            old = rng.choice(names)
            i = b.find(old, at)
            if i >= 0:
                b[i : i + len(old)] = rng.choice(names)
        else:
            b[at:at] = rng.choice([b"<<", b"[", b"(", b" 0 R ", b"endobj\n", b"stream\n", b"\x00" * 50])
    return bytes(b)


def slowdown() -> float:
    """How many times longer than there a fixed piece of work takes here and now, at least 1. It has nothing to do with the
    program, so a program that got slower does not get more time. A shared core counts too: neighbours can halve its pace."""
    best = float("inf")
    for _ in range(3):
        before, seen = time.process_time(), {}
        for i in range(3_000_000):
            seen[i * 7 % 100_003] = i
        best = min(best, time.process_time() - before)
    return max(1.0, best / PACE)


def run(binary: str, args: list[str], path: str, slower: float = 1.0) -> tuple[int, float, int, bytes]:
    """Exit status (negative for a signal), seconds of work, peak RSS in KiB and stderr. On a busy machine a run waits
    long for its turn, so what counts is the time it was given; one that never ends or only sleeps is stopped all the same."""
    if WINDOWS:
        said = pathlib.Path(path).with_suffix(".err")
        with said.open("wb") as f:
            code, _, seconds, peak = measured([binary, *args, path], 20 * SECONDS * slower, subprocess.DEVNULL, f)
        err = said.read_bytes()[:2000]
        said.unlink()
        return code, seconds, peak, err
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(r)
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, 1)
        os.dup2(w, 2)
        if sys.platform != "darwin":  # macOS has no such limit
            resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
        most = int(4 * SECONDS * slower)
        signal.alarm(5 * most)
        resource.setrlimit(resource.RLIMIT_CPU, (most, most))
        os.execv(binary, [binary, *args, path])
    os.close(w)
    err = b""
    while chunk := os.read(r, 65536):
        err = (err + chunk)[:2000]
    os.close(r)
    _, status, usage = os.wait4(pid, 0)
    code = os.waitstatus_to_exitcode(status)
    return code, usage.ru_utime + usage.ru_stime, usage.ru_maxrss // RSS_UNIT, err


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default=BIN)
    parser.add_argument("--corpus", default=str(ROOT / "corpus"))
    parser.add_argument("--work", default=str(ROOT / "build" / "hostile"))
    parser.add_argument("--mutants", type=int, default=8)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--files", type=int, default=0, help="how many corpus files to cut and mutate; 0 is all")
    parser.add_argument("--part", choices=["oss-fuzz", "bombs", "small", "pictures", "annotations", "cuts"], help="only this part")
    parser.add_argument("--share", default="1/1", help="K/N: with --part bombs, only the K-th of N shares; all at once with the last")
    args = parser.parse_args()
    share, shares = map(int, args.share.split("/"))

    corpus = pathlib.Path(args.corpus)
    work = pathlib.Path(args.work) / f"{args.part or 'all'}-{share}"
    work.mkdir(parents=True, exist_ok=True)
    fails = []
    count = 0
    worst_time = (0.0, "")
    worst_rss = (0, "")
    slower = slowdown()
    print(f"this computer takes {slower:.1f} times as long as the one of the limits: {SECONDS * slower:.0f} s for each run", flush=True)

    def check(name: str, path: pathlib.Path, commands=COMMANDS) -> None:
        nonlocal count, worst_time, worst_rss, slower
        for command in commands:
            code, seconds, rss, err = run(args.binary, command, str(path), slower)
            for _ in range(2):
                if code not in ALLOWED or seconds <= SECONDS * slower:
                    break
                # the computer may have become busy since; one that is slow by itself stays slow
                slower = max(slower, slowdown())
                again = run(args.binary, command, str(path), slower)
                print(f"{name} [{' '.join(command)}] took {seconds:.1f} s, and {again[1]:.1f} s again; the limit is {SECONDS * slower:.0f} s now", flush=True)
                code, seconds, rss, err = min((code, seconds, rss, err), again, key=lambda one: one[1]) if again[0] in ALLOWED else again
            count += 1
            label = f"{name} [{' '.join(command)}]"
            worst_time = max(worst_time, (seconds, label))
            worst_rss = max(worst_rss, (rss, label))
            if code not in ALLOWED or seconds > SECONDS * slower or rss > RSS_KB + path.stat().st_size // 1024:
                first = err.decode("utf-8", "replace").strip().split("\n")[0][:300]
                fails.append(f"{label}: exit {code}, {seconds:.1f} s, {rss // 1024} MB: {first}")
                keep = work / f"fail-{len(fails)}.pdf"
                keep.write_bytes(path.read_bytes())

    def wanted(part: str) -> bool:
        return args.part in (None, part)

    if wanted("oss-fuzz"):
        for p in sorted(p for p in corpus.rglob("*.pdf") if "from-oss-fuzz" in p.parts):
            check(str(p.relative_to(corpus)), p)
        print(f"oss-fuzz done: {count} runs, {len(fails)} failures", flush=True)

    scratch = work / "input.pdf"
    if wanted("bombs"):
        paths = []
        for name, data in {**bombs(), **repeated_work()}.items():
            paths.append(work / f"{name}.pdf")
            paths[-1].write_bytes(data)
        del data
        for path in paths[share - 1 :: shares]:
            # the ones that take the whole budget of work need not take it ten times
            check(f"bomb:{path.stem}", path, COMMANDS[:1] + COMMANDS[2:3] if path.stem.startswith("pages-share") else COMMANDS[:2] + COMMANDS[3:4] if path.stem.startswith("crowded") else COMMANDS)
        print(f"bombs done: {count} runs, {len(fails)} failures", flush=True)
        whole = [p for p in paths if p.stem != "pages-share-many-chars"]
        last = share == shares
        alone = all_at_once(args.binary, whole, 1, work / "one-job.out") if last else None
        for jobs in (8, 16) if last else ():
            together = all_at_once(args.binary, whole, jobs, work / "jobs.out")
            count += 1
            print(f"all bombs with {jobs} jobs: {together[1] >> 10} MB")
            if together[1] > TOGETHER_KB or together[0] != alone[0] or together[2] != alone[2]:
                fails.append(f"all bombs with {jobs} jobs: {together[1] >> 10} MB, status {together[0]} and {alone[0]}, same output: {together[2] == alone[2]}")
        for path in [*paths, work / "one-job.out", work / "jobs.out"]:
            path.unlink(missing_ok=True)

    if wanted("small"):
        for name, data in said_losses().items():
            scratch.write_bytes(data)
            for command in SAY_COMMANDS:
                code, _, _, err = run(args.binary, command, str(scratch))
                count += 1
                if code != (0 if name.startswith("good") else 6):
                    fails.append(f"loss:{name} [{' '.join(command)}]: exit {code}: {err[:200]!r}")
        for name, data in encrypt_fuzz().items():
            scratch.write_bytes(data)
            check(f"encrypt:{name}", scratch, [["text"]])
        truncated_while_read(args.binary, work, lambda name, path: check(name, path, [["text"]]))
        grows_while_read(work, lambda name, path: check(name, path, [["text"]]))
        for name, path, status in near_the_limit(work):
            check(name, path, [["text"]])
            code = run(args.binary, ["text"], str(path))[0]
            if code != status:
                fails.append(f"{name}: exit {code}, expected {status}")
            path.unlink()
        print(f"losses, encryption entries, sizes and changes while reading done: {count} runs, {len(fails)} failures", flush=True)

    if wanted("pictures"):
        for name, data in {**picture_fuzz(random.Random(args.seed), 5 * args.mutants), **picture_bombs()}.items():
            scratch.write_bytes(data)
            check(f"picture:{name}", scratch, [["inspect", "--look", "--json"], ["read"]])
        # pictures too large for a share of the memory: one job or several, the answer is the same
        paths = sorted((ROOT / "tests" / "cases").glob("S*.pdf"))
        for name, data in large_pictures().items():
            paths.append(work / f"{name}.pdf")
            paths[-1].write_bytes(data)
        look = ("inspect", "--look")
        alone = all_at_once(args.binary, paths * 3, 1, work / "one-job.out", look)
        for jobs in (8, 16):
            together = all_at_once(args.binary, paths * 3, jobs, work / "jobs.out", look)
            count += 1
            print(f"pictures with {jobs} jobs: {together[1] >> 10} MB")
            if together[1] > TOGETHER_KB or together[0] != alone[0] or together[2] != alone[2]:
                fails.append(f"pictures with {jobs} jobs: {together[1] >> 10} MB, same output: {together[2] == alone[2]}")
        print(f"pictures done: {count} runs, {len(fails)} failures", flush=True)

    if wanted("annotations"):
        for name, data in annotation_bombs(random.Random(args.seed), 5 * args.mutants).items():
            scratch.write_bytes(data)
            check(f"annotations:{name}", scratch, [["text"], ["markdown"], ["inspect", "--json"], ["read"]])
        print(f"annotations done: {count} runs, {len(fails)} failures", flush=True)

    chosen = sorted(corpus.rglob("*.pdf")) if wanted("cuts") else []
    if args.files and args.files < len(chosen):
        chosen = sorted(random.Random(args.seed).sample(chosen, args.files))
    for p in chosen:
        data = p.read_bytes()
        rng = random.Random(f"{args.seed}:{p.name}")
        rel = str(p.relative_to(corpus))
        for cut in [len(data) // 100, len(data) // 10, len(data) // 3, len(data) // 2, len(data) * 9 // 10, max(0, len(data) - 20)]:
            scratch.write_bytes(data[:cut])
            check(f"cut:{rel}:{cut}", scratch, [["words", "--json"], ["tables", "--json"]])
        for i in range(args.mutants):
            scratch.write_bytes(mutate(data, rng))
            check(f"mutant:{rel}:{i}", scratch, [["markdown"], ["words", "--json"], ["tables", "--json"]])

    print(f"{count} runs, {len(fails)} failures")
    print(f"worst time {worst_time[0]:.2f} s ({worst_time[1]})")
    print(f"worst peak RSS {worst_rss[0] // 1024} MB ({worst_rss[1]})")
    for f in fails[:60]:
        print("FAIL", f)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
