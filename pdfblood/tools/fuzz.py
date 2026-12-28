"""Structure-aware fuzzer: builds PDFs as objects, damages the objects, and writes them out well formed.

Random byte damage mostly ends in the recovery code or in a checksum. Here a document is a graph of Python values.
A case takes one, either built below to use every feature the reader has (each cross-reference layout, object
streams, every cipher, every filter and predictor, simple and composite fonts with their CMaps and font programs,
forms, inline images) or read from a real file, changes a few values, keys, operators or table fields, and writes it
with correct offsets, lengths and checksums, so that the damage reaches the code behind them. Some cases then damage
the cross-reference data or a few bytes as well.

With `--pictures` every case is a page of pictures instead: valid ones of each codec, from real files and from
tests/cases/, with their headers, sizes, tables and segments changed one at a time, and `inspect --look` or `read`
over them.

With `--drawn` every case is a page full of rules, shaded areas, curves and words set in columns, paragraphs, lists and
lines that run down, all a little out of place, for the searches for tables and for the order of reading.

With `--numbers` every case is a crowded page or a real one in which numbers of the content, the matrices, the boxes and the
fonts are replaced by others of any size, for what they do to places and to conversions.

A case fails on a trap, a signal, an exit status that is not documented, output that is not one valid JSON record per
line, a file without a record, more than 20 s or more than 512 MB beyond the file. Cases go through the program in batches; a batch
that fails is run again file by file. A case is found again from its seed: `--seed S --only N`.

  fuzz.py --cases 200000 --jobs 6            the release binary
  fuzz.py --binary B --cases 20000 --asan    a binary from `blood build --asan` (no memory limit)
  fuzz.py --corpus DIR                       real files to start from, besides the built ones
  fuzz.py --pictures --cases 60000           pictures only
  fuzz.py --drawn --cases 30000              crowded pages only
  fuzz.py --numbers --cases 30000            numbers of any size only
  fuzz.py --seconds 50                       stop starting batches after that long
"""

import argparse
import collections
import hashlib
import json
import multiprocessing
import os
import pathlib
import random
import re
import signal
import struct
import sys
import tempfile
import time
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from processes import BIN, ROOT, WINDOWS, measured

if not WINDOWS:
    import resource

# ru_maxrss is in KiB, on macOS in bytes
RSS_UNIT = 1024 if sys.platform == "darwin" else 1
ALLOWED = {0, 3, 4, 5, 6}
SECONDS = 20.0
RSS_KB = 512 << 10
BATCH = 40
COMMANDS = [
    ["text"],
    ["text", "--compat", "pdfplumber"],
    ["text", "--layout"],
    ["words"],
    ["words", "--compat", "pdfplumber"],
    ["words", "--set", "use_text_flow=true", "--set", "keep_blank_chars=true"],
    ["words", "--crop", "0,0,300,300", "--set", "x_tolerance_ratio=0.2"],
    ["chars"],
    ["tables"],
    ["tables", "--compat", "pdfplumber"],
    ["tables", "--strategy", "text"],
    ["tables", "--set", "vertical_strategy=text", "--set", "text_layout=true", "--set", "snap_tolerance=0"],
    ["markdown"],
    ["markdown"],
    ["inspect"],
    ["info"],
    ["read"],
    ["read", "--find", "word|line 3"],
]
PICTURE_COMMANDS = [["inspect", "--look"], ["inspect", "--look"], ["inspect", "--look"], ["read"], ["inspect"]]
DRAWN_COMMANDS = [
    ["tables"], ["tables"], ["markdown"], ["markdown"], ["text"],
    ["tables", "--strategy", "lines"],
    ["tables", "--strategy", "text"],
    ["tables", "--crop", "50,60,400,500"],
    ["markdown", "--crop", "50,60,400,500"],
    ["tables", "--set", "vertical_strategy=text", "--set", "horizontal_strategy=lines"],
    ["tables", "--strategy", "explicit", "--set", "explicit_vertical_lines=50,200,300", "--set", "explicit_horizontal_lines=100,300,500"],
    ["tables", "--compat", "pdfplumber"],
    ["read"],
]
# what `read` may give: its own limit
READ_BYTES = 25_000


# ---- Objects ----


class Name(bytes):
    pass


class Raw(bytes):
    """Written as it is."""


class Ref(int):
    pass


class Stream:
    def __init__(self, entries: dict, data: bytes, filters: list[str] | None = None, parms: dict | None = None):
        self.entries, self.data, self.filters, self.parms = entries, data, filters or [], parms

    globals = None  # of a JBIG2 picture: the stream it shares with others

    def copy(self) -> "Stream":
        return Stream(clone(self.entries), self.data, list(self.filters), clone(self.parms))


def clone(v):
    if isinstance(v, dict):
        return {k: clone(x) for k, x in v.items()}
    if isinstance(v, list):
        return [clone(x) for x in v]
    if isinstance(v, Stream):
        return v.copy()
    return v


def N(s: str) -> Name:
    return Name(s.encode("latin-1"))


def write(v, seal=None) -> bytes:
    """The bytes of a value; `seal` encrypts strings."""
    if isinstance(v, Name):
        return b"/" + b"".join(b"%c" % c if 33 <= c <= 126 and c not in b"()<>[]{}/%#" else b"#%02x" % c for c in v)
    if isinstance(v, Raw):
        return bytes(v)
    if isinstance(v, bytes):
        return b"<" + (seal(v) if seal else v).hex().encode() + b">"
    if v is None:
        return b"null"
    if isinstance(v, bool):
        return b"true" if v else b"false"
    if isinstance(v, Ref):
        return b"%d 0 R" % v
    if isinstance(v, int):
        return b"%d" % v
    if isinstance(v, float):
        return b"%.4f" % v
    if isinstance(v, list):
        return b"[" + b" ".join(write(x, seal) for x in v) + b"]"
    if isinstance(v, dict):
        return b"<<" + b" ".join(write(Name(k)) + b" " + write(x, seal) for k, x in v.items()) + b">>"
    raise TypeError(type(v))


# ---- Filters and ciphers ----


def png_rows(data: bytes, columns: int, rng: random.Random) -> bytes:
    out, above = bytearray(), bytes(columns)
    for i in range(0, len(data), columns):
        row = data[i : i + columns]
        kind = rng.randrange(3)
        out.append(kind)
        for k, x in enumerate(row):
            out.append((x - (row[k - 1] if kind == 1 and k else above[k] if kind == 2 else 0)) & 255)
        above = row + bytes(columns - len(row))
    return bytes(out)


def ascii85(data: bytes) -> bytes:
    out = bytearray()
    for i in range(0, len(data), 4):
        part = data[i : i + 4]
        v = int.from_bytes(part + bytes(4 - len(part)), "big")
        digits = []
        for _ in range(5):
            v, d = divmod(v, 85)
            digits.append(33 + d)
        out += b"z" if part == bytes(4) else bytes(reversed(digits))[: len(part) + 1]
    return bytes(out) + b"~>"


def lzw(data: bytes) -> bytes:
    """Codes of 9 bits only: the table is cleared before they grow. A clear and 199 bytes make 225 whole bytes."""
    out = bytearray()
    for at in range(0, len(data) + 1, 199):
        part = data[at : at + 199]
        codes = [256, *part] if len(part) == 199 else [256, *part, 257]
        bits = 0
        for c in codes:
            bits = (bits << 9) | c
        pad = -9 * len(codes) % 8
        out += (bits << pad).to_bytes((9 * len(codes) + pad) // 8, "big")
    return bytes(out)


def run_length(data: bytes) -> bytes:
    return b"".join(bytes([len(data[i : i + 128]) - 1]) + data[i : i + 128] for i in range(0, len(data), 128)) + b"\x80"


ENCODERS = {"FlateDecode": lambda d: zlib.compress(d, 1), "ASCII85Decode": ascii85, "ASCIIHexDecode": lambda d: d.hex().encode() + b">", "LZWDecode": lzw, "RunLengthDecode": run_length}


def rc4(key: bytes, data: bytes) -> bytes:
    s, j, out = list(range(256)), 0, bytearray()
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) % 256
        s[i], s[j] = s[j], s[i]
    a = b = 0
    for c in data:
        a = (a + 1) % 256
        b = (b + s[a]) % 256
        s[a], s[b] = s[b], s[a]
        out.append(c ^ s[(s[a] + s[b]) % 256])
    return bytes(out)


def xtime(a: int) -> int:
    return ((a << 1) ^ (0x11B if a & 128 else 0)) & 255


def make_sbox() -> list[int]:
    box, p, q = [0x63] * 256, 1, 1
    while True:
        p ^= xtime(p)
        q ^= (q << 1) & 255
        q ^= (q << 2) & 255
        q ^= (q << 4) & 255
        q ^= 0x09 if q & 128 else 0
        box[p] = q ^ ((q << 1 | q >> 7) & 255) ^ ((q << 2 | q >> 6) & 255) ^ ((q << 3 | q >> 5) & 255) ^ ((q << 4 | q >> 4) & 255) ^ 0x63
        if p == 1:
            return box


SBOX = make_sbox()


def aes_cbc(key: bytes, iv: bytes, data: bytes) -> bytes:
    """Encrypts whole blocks (FIPS 197)."""
    nk = len(key) // 4
    words = [list(key[4 * i : 4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nk + 7)):
        w = list(words[i - 1])
        if i % nk == 0:
            w = [SBOX[x] for x in w[1:] + w[:1]]
            w[0] ^= rcon
            rcon = xtime(rcon)
        elif nk > 6 and i % nk == 4:
            w = [SBOX[x] for x in w]
        words.append([a ^ b for a, b in zip(words[i - nk], w)])
    rounds = [sum(words[4 * r : 4 * r + 4], []) for r in range(nk + 7)]
    out, chain = bytearray(), iv
    for at in range(0, len(data), 16):
        s = [a ^ b ^ c for a, b, c in zip(data[at : at + 16], chain, rounds[0])]
        for r in range(1, nk + 7):
            s = [SBOX[s[(4 * (c + row) + row) % 16]] for c in range(4) for row in range(4)]
            if r < nk + 6:
                t = []
                for c in range(0, 16, 4):
                    a = s[c : c + 4]
                    every = a[0] ^ a[1] ^ a[2] ^ a[3]
                    t += [a[k] ^ every ^ xtime(a[k] ^ a[(k + 1) % 4]) for k in range(4)]
                s = t
            s = [a ^ b for a, b in zip(s, rounds[r])]
        chain = bytes(s)
        out += chain
    return bytes(out)


def padded(data: bytes) -> bytes:
    n = 16 - len(data) % 16
    return data + bytes([n]) * n


PAD = bytes.fromhex("28bf4e5e4e758a4164004e56fffa01082e2e00b6d0683e802f0ca9fe6453697a")
FILE_ID = b"0123456789abcdef"
IV = bytes(range(16))
KEY5 = hashlib.sha256(b"file key").digest()


def hash_r6(password: bytes, salt: bytes) -> bytes:
    k = hashlib.sha256(password + salt).digest()
    n = 0
    while True:
        e = aes_cbc(k[:16], k[16:32], (password + k) * 64)
        k = [hashlib.sha256, hashlib.sha384, hashlib.sha512][sum(e[:16]) % 3](e).digest()
        n += 1
        if n >= 64 and e[-1] <= n - 32:
            return k[:32]


R6_CHECK: dict[int, bytes] = {}


class Cipher:
    """The empty user password in each scheme: what /Encrypt says and how each object is sealed."""

    def __init__(self, kind: str):
        self.kind = kind
        owner = bytes(32)
        std = {b"Filter": N("Standard"), b"P": -4}
        if kind in ("rc4-40", "rc4-128", "rc4-v4", "aes-128"):
            v, r, n = {"rc4-40": (1, 2, 5), "rc4-128": (2, 3, 16), "rc4-v4": (4, 4, 16), "aes-128": (4, 4, 16)}[kind]
            key = hashlib.md5(PAD + owner + b"\xfc\xff\xff\xff" + FILE_ID).digest()
            if r >= 3:
                for _ in range(50):
                    key = hashlib.md5(key[:n]).digest()
            self.key = key[:n]
            if r == 2:
                user = rc4(self.key, PAD)
            else:
                user = hashlib.md5(PAD + FILE_ID).digest()
                for i in range(20):
                    user = rc4(bytes(b ^ i for b in self.key), user)
                user += bytes(16)
            self.dict = {**std, b"V": v, b"R": r, b"Length": 8 * n, b"O": owner, b"U": user}
            if v == 4:
                self.dict |= {b"CF": {b"StdCF": {b"CFM": N("AESV2" if kind == "aes-128" else "V2"), b"Length": 16}}, b"StmF": N("StdCF"), b"StrF": N("StdCF")}
        else:
            r = 5 if kind == "aes-256-r5" else 6
            self.key = KEY5
            if r not in R6_CHECK:
                make = hash_r6 if r == 6 else lambda p, s: hashlib.sha256(p + s).digest()
                check, wrap = make(b"", b"saltsalt"), make(b"", b"keysaltk")
                R6_CHECK[r] = check + b"saltsaltkeysaltk" + aes_cbc(wrap, bytes(16), KEY5)
            u = R6_CHECK[r]
            self.dict = {**std, b"V": 5, b"R": r, b"Length": 256, b"O": bytes(48), b"U": u[:48], b"OE": bytes(32), b"UE": u[48:],
                         b"CF": {b"StdCF": {b"CFM": N("AESV3"), b"Length": 32}}, b"StmF": N("StdCF"), b"StrF": N("StdCF")}

    def seal(self, num: int):
        if self.kind.startswith("aes-256"):
            return lambda d: IV + aes_cbc(self.key, IV, padded(d))
        salt = b"sAlT" if self.kind == "aes-128" else b""
        key = hashlib.md5(self.key + num.to_bytes(3, "little") + bytes(2) + salt).digest()[: min(16, len(self.key) + 5)]
        if self.kind == "aes-128":
            return lambda d: IV + aes_cbc(key, IV, padded(d))
        return lambda d: rc4(key, d)


CIPHERS = ["rc4-40", "rc4-128", "rc4-v4", "aes-128", "aes-256-r5", "aes-256-r6"]


# ---- Documents ----


class Doc:
    def __init__(self, objects: dict, root: int = 1):
        self.objects, self.root = objects, root


def table_font(tables: dict[bytes, bytes]) -> bytes:
    out, at = bytearray(struct.pack(">IHHHH", 0x10000, len(tables), 0, 0, 0)), 12 + 16 * len(tables)
    for tag, data in tables.items():
        out += struct.pack(">4sIII", tag, 0, at, len(data))
        at += len(data)
    return bytes(out) + b"".join(tables.values())


def cmap_table() -> bytes:
    """One subtable of each format the reader knows."""
    four = struct.pack(">HHHHHHH", 4, 0, 0, 4, 0, 0, 0) + struct.pack(">HHHHHHHHH", 0x5A, 0xFFFF, 0, 0x41, 0xFFFF, 0, 1, 4, 0) + struct.pack(">26H", *range(1, 27))
    keys = [0] * 256
    keys[0x81] = 8
    two = struct.pack(">HHH", 2, 0, 0) + struct.pack(">256H", *keys) + struct.pack(">HHhH", 0x40, 4, 0, 10) + struct.pack(">HHhH", 0x40, 4, 1, 2) + struct.pack(">6H", 1, 2, 3, 4, 5, 6)
    subs = [
        (0, 0, struct.pack(">HHH", 0, 262, 0) + bytes(range(256))),
        (0, 1, two),
        (3, 1, four),
        (0, 3, struct.pack(">HHHHH5H", 6, 20, 0, 0x61, 5, 1, 2, 3, 4, 5)),
        (0, 4, struct.pack(">HHIIII5H", 10, 0, 30, 0, 0x61, 5, 1, 2, 3, 4, 5)),
        (3, 10, struct.pack(">HHIIIIII", 12, 0, 28, 0, 1, 0x1F600, 0x1F640, 7)),
    ]
    head, body = struct.pack(">HH", 0, len(subs)), b""
    for platform, encoding, data in subs:
        head += struct.pack(">HHI", platform, encoding, 4 + 8 * len(subs) + len(body))
        body += data
    return head + body


TO_UNICODE = b"""/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def
1 begincodespacerange <0000> <ffff> endcodespacerange
2 beginbfchar <0003> <0041> <0004> <D83DDE00> endbfchar
3 beginbfrange <0010> <0020> <0061> <0030> <0032> [<0041> <00420043> /eacute] <0100> <01ff> <4e00> endbfrange
1 begincidrange <0040> <0050> 65 endcidrange endcmap end end"""
EMBEDDED = b"""/CIDInit /ProcSet findresource begin begincmap /UniJIS-UCS2-H usecmap /CMapName /Own-H def /WMode 0 def
2 begincodespacerange <00> <7f> <8000> <ffff> endcodespacerange
1 begincidchar <41> 34 endcidchar 2 begincidrange <42> <5a> 35 <8140> <817e> 633 endcidrange endcmap"""
TYPE1 = b"%!PS-AdobeFont-1.0: X\n/Encoding 256 array\n0 1 255 {1 index exch /.notdef put} for\ndup 65 /Aacute put\ndup 66 /uni0042 put\ndup 200 /f_f_i put\nreadonly def\ncurrentfile eexec\n" + bytes(range(256))


def feature_docs(rng: random.Random) -> list[Doc]:
    content = b"""q 1 0 0 1 10 10 cm BT /F1 12 Tf 14 TL 50 700 Td (Hello World) Tj T* [(Two) -250 (words) 20 (here)] TJ ET Q
BT /F2 10 Tf 1 0 0 1 50 600 Tm <000300040010001100300031> Tj 2 Tr 3 Ts 90 Tz 1 Tc 2 Tw (next) ' 1 2 (quoted) " ET
BT /F3 9 Tf 0 1 -1 0 300 300 Tm (\\101\\102 sideways) Tj ET BT /F4 8 Tf 60 500 Td <4142814081410041> Tj /F5 8 Tf 0 -20 Td <829f82a0> Tj
/F6 11 Tf 0 -20 Td (ABC) Tj /F7 1 Tf 12 0 0 12 60 420 Tm (ab) Tj /F8 9 Tf 0 -2 Td (A\\310B) Tj ET
0.5 g 1 0 0 RG 0 0 0 1 k /CS0 cs 1 1 1 sc /G0 gs 50 50 200 100 re S 50 100 m 250 100 l S 150 50 m 150 150 l S
60 60 m 70 80 90 90 100 60 c 80 50 60 50 v h B* 0 0 5 5 re f 50 150 200 .5 re f
/Im0 Do /Fm0 Do /Span << /MCID 0 /X [1 (a) <</B /C>>] >> BDC EMC BX odd EX
BI /W 4 /H 4 /BPC 8 /CS /G /F /AHx ID 00112233> EI BT /F1 10 Tf 72 72 Td (after) Tj ET"""
    table = b"0 0 0 RG " + b"".join(b"%d 100 m %d 300 l S " % (x, x) for x in (100, 200, 300, 400)) + b"".join(b"100 %d m 400 %d l S " % (y, y) for y in (100, 150, 200, 250, 300))
    table += b"BT /F1 9 Tf " + b"".join(b"1 0 0 1 %d %d Tm (cell %d) Tj " % (110 + 100 * c, 110 + 50 * r, r * c) for r in range(4) for c in range(3)) + b"ET"
    prose = b"BT /F1 10 Tf 12 TL 72 720 Td " + b"".join(b"(%s) Tj T* " % (b"some words of a line that goes on %d" % i) for i in range(40)) + b"1 0 0 1 330 720 Tm " + b"".join(b"(- item number %d of a list) Tj T* " % i for i in range(40)) + b"ET"
    fonts = {b"F%d" % i: Ref(9 + i) for i in range(1, 9)}
    resources = {b"Font": fonts, b"XObject": {b"Im0": Ref(30), b"Fm0": Ref(31)}, b"ColorSpace": {b"CS0": [N("ICCBased"), Ref(33)]}, b"ExtGState": {b"G0": {b"ca": 0.5, b"CA": 1}}}
    flate = ["FlateDecode"]
    objects = {
        1: {b"Type": N("Catalog"), b"Pages": Ref(2)},
        2: {b"Type": N("Pages"), b"Kids": [Ref(3), Ref(4)], b"Count": 4, b"MediaBox": [0, 0, 612, 792], b"Resources": Ref(8)},
        3: {b"Type": N("Page"), b"Parent": Ref(2), b"Contents": [Ref(5), Ref(6)], b"Rotate": 0},
        4: {b"Type": N("Pages"), b"Parent": Ref(2), b"Kids": [Ref(20), Ref(21), Ref(22)], b"Count": 3, b"Rotate": 90, b"CropBox": [10, 10, 600, 700]},
        5: Stream({}, content, flate),
        6: Stream({}, table, ["ASCII85Decode", "FlateDecode"]),
        8: resources,
        10: {b"Type": N("Font"), b"Subtype": N("Type1"), b"BaseFont": N("Helvetica"), b"Encoding": {b"BaseEncoding": N("WinAnsiEncoding"), b"Differences": [65, N("Aacute"), N("B"), 200, N("uni20AC")]}},
        11: {b"Type": N("Font"), b"Subtype": N("Type0"), b"BaseFont": N("ABCDEF+Wide"), b"Encoding": N("Identity-H"), b"DescendantFonts": [Ref(40)], b"ToUnicode": Ref(41)},
        12: {b"Type": N("Font"), b"Subtype": N("TrueType"), b"BaseFont": N("Arial,Bold"), b"FirstChar": 32, b"LastChar": 126, b"Widths": [500 + i for i in range(95)], b"FontDescriptor": Ref(42)},
        13: {b"Type": N("Font"), b"Subtype": N("Type0"), b"BaseFont": N("Own"), b"Encoding": Ref(43), b"DescendantFonts": Ref(44)},
        14: {b"Type": N("Font"), b"Subtype": N("Type0"), b"BaseFont": N("Tall"), b"Encoding": N("90ms-RKSJ-V"), b"DescendantFonts": [{b"Type": N("Font"), b"Subtype": N("CIDFontType0"), b"CIDSystemInfo": {b"Registry": b"Adobe", b"Ordering": b"Japan1", b"Supplement": 2}, b"DW": 1000, b"DW2": [880, -1000], b"W": [1, [500, 600], 10, 90, 400], b"W2": [1, [-900, 450, 800], 10, 90, -500, 200, 700]}]},
        15: {b"Type": N("Font"), b"Subtype": N("TrueType"), b"BaseFont": N("Sub"), b"ToUnicode": Ref(45), b"FirstChar": 65, b"Widths": [700, 710, 720]},
        16: {b"Type": N("Font"), b"Subtype": N("Type3"), b"FontBBox": [0, -200, 1000, 800], b"FontMatrix": [0.001, 0, 0, 0.001, 0, 0], b"CharProcs": {b"a": Ref(46), b"b": Ref(46)}, b"Encoding": {b"Differences": [97, N("a"), N("b")]}, b"FirstChar": 97, b"Widths": [600, 700]},
        17: {b"Type": N("Font"), b"Subtype": N("Type1"), b"BaseFont": N("Prog"), b"FontDescriptor": {b"Type": N("FontDescriptor"), b"FontFile": Ref(47), b"MissingWidth": 400, b"Descent": -210, b"Flags": 4}},
        20: {b"Type": N("Page"), b"Parent": Ref(4), b"Contents": Ref(23), b"Resources": {b"Font": {b"F1": Ref(10)}}},
        21: {b"Type": N("Page"), b"Parent": Ref(4), b"Contents": Ref(6), b"Rotate": 180, b"MediaBox": [100, 100, -300, 700]},
        22: {b"Type": N("Page"), b"Parent": Ref(4), b"Contents": Ref(24)},
        23: Stream({}, prose, ["LZWDecode"]),
        24: Stream({}, b"/Fm0 Do 2 0 0 2 0 0 cm /Fm0 Do", ["ASCIIHexDecode", "RunLengthDecode"]),
        30: Stream({b"Type": N("XObject"), b"Subtype": N("Image"), b"Width": 8, b"Height": 8, b"BitsPerComponent": 1, b"ColorSpace": N("DeviceGray")}, bytes(8), flate),
        31: Stream({b"Type": N("XObject"), b"Subtype": N("Form"), b"BBox": [0, 0, 200, 200], b"Matrix": [1, 0, 0, 1, 20, 20], b"Resources": {b"Font": {b"F1": Ref(12)}, b"XObject": {b"Fm1": Ref(32)}}}, b"BT /F1 7 Tf 5 5 Td (inner) Tj ET /Fm1 Do", flate),
        32: Stream({b"Type": N("XObject"), b"Subtype": N("Form"), b"BBox": [0, 0, 10, 10]}, b"BT /F1 7 Tf 5 25 Td (deep) Tj ET q q", flate),
        33: Stream({b"N": 3}, b"profile", flate),
        40: {b"Type": N("Font"), b"Subtype": N("CIDFontType2"), b"BaseFont": N("ABCDEF+Wide"), b"CIDSystemInfo": {b"Registry": b"Adobe", b"Ordering": b"Identity"}, b"W": [0, [500, 600, 700], 16, 32, 450], b"FontDescriptor": Ref(48)},
        41: Stream({}, TO_UNICODE, flate),
        42: {b"Type": N("FontDescriptor"), b"Flags": 32, b"Descent": -212, b"FontWeight": 700, b"ItalicAngle": 0},
        43: Stream({b"Type": N("CMap"), b"CMapName": N("Own-H"), b"WMode": 0}, EMBEDDED, flate),
        44: {b"Type": N("Font"), b"Subtype": N("CIDFontType0"), b"CIDSystemInfo": {b"Registry": b"Adobe", b"Ordering": b"Japan1"}, b"DW": 900},
        45: Stream({}, TO_UNICODE.replace(b"<00", b"<"), flate),
        46: Stream({}, b"600 0 0 0 600 700 d1 0 0 600 700 re f", flate),
        47: Stream({b"Length1": len(TYPE1) - 256}, TYPE1, flate),
        48: {b"Type": N("FontDescriptor"), b"FontFile2": Ref(49), b"Descent": -200},
        49: Stream({b"Length1": 900}, table_font({b"cmap": cmap_table(), b"head": bytes(54)}), flate),
    }
    # what a filled form shows: an appearance, states, values without one, a choice, a turned stamp, a shared parent
    appearance = {b"Type": N("XObject"), b"Subtype": N("Form"), b"BBox": [0, 0, 200, 20], b"Resources": {b"Font": {b"Helv": Ref(10)}}}
    says = lambda words, **more: Stream({**clone(appearance), **{k.encode(): v for k, v in more.items()}}, b"/Tx BMC q BT /Helv 12 Tf 0 g 2 6 Td (%s) Tj ET Q EMC" % words, flate)
    widget = lambda x, y, **more: {b"Type": N("Annot"), b"Subtype": N("Widget"), b"Rect": [x, y, x + 200, y + 20], b"F": 4, **{k.encode(): v for k, v in more.items()}}
    objects |= {
        60: widget(300, 700, FT=N("Tx"), T=b"name", V=b"filled value", AP={b"N": Ref(70)}, DA=b"/Helv 12 Tf 0 g"),
        61: widget(300, 670, FT=N("Btn"), AS=N("Yes"), AP={b"N": {b"Yes": Ref(71), b"Off": Ref(72)}}),
        62: widget(300, 640, Parent=Ref(66), DA=b"/Helv 0 Tf 0 g", MK={b"R": 90}, Q=1),
        63: {b"Type": N("Annot"), b"Subtype": N("FreeText"), b"Rect": [300, 500, 500, 630], b"Contents": b"\xfe\xff" + "a note\nof two lines \u05d0\u05d1".encode("utf-16-be"), b"DA": b"/Helv 9 Tf"},
        64: widget(300, 470, FT=N("Ch"), V=[b"b", b"c"], Opt=[[b"a", b"first"], [b"b", b"second"], [b"c", b"third"]], Ff=2097152),
        65: {b"Type": N("Annot"), b"Subtype": N("Stamp"), b"Rect": [100, 100, 300, 200], b"AP": {b"N": Ref(73)}, b"F": 4},
        66: {b"FT": N("Tx"), b"Ff": 4096, b"V": Ref(74), b"T": b"parent", b"Kids": [Ref(62)]},
        67: {b"Fields": [Ref(60), Ref(61), Ref(66), Ref(64)], b"DR": {b"Font": {b"Helv": Ref(10)}}, b"DA": b"/Helv 10 Tf 0 g"},
        70: says(b"filled value"),
        71: says(b"on", BBox=[0, 0, 40, 40]),
        72: says(b"off"),
        73: says(b"APPROVED", Matrix=[0.7, 0.7, -0.7, 0.7, 0, 0], BBox=[0, 0, 100, 20]),
        74: Stream({}, b"a long value kept in a stream " * 6, flate),
    }
    objects[3][b"Annots"] = [Ref(k) for k in range(60, 66)]
    objects[1][b"AcroForm"] = Ref(67)
    first = Doc(objects)
    # the composite font without its ToUnicode map reads the font program instead
    second = Doc(clone(objects))
    del second.objects[11][b"ToUnicode"]
    # and shows what its annotations hold on every page
    second.objects[2][b"Annots"] = [Ref(k) for k in range(60, 66)]
    for k in (20, 22):
        second.objects[k][b"Annots"] = Ref(75)
    second.objects[75] = [Ref(k) for k in range(60, 66)]
    second.objects[5].filters, second.objects[5].parms = ["FlateDecode"], {b"Predictor": 12, b"Columns": 20}
    return [first, second]


# ---- Real files ----


class Reader:
    """Enough of a parser to load ordinary files as values."""

    TOKEN = re.compile(rb"[\s\0]*(?:%[^\r\n]*[\s\0]*)*(<<|>>|\[|\]|\(|<|/[^\s\0()<>\[\]{}/%]*|[^\s\0()<>\[\]{}/%]+|.)", re.S)

    def __init__(self, data: bytes, at: int):
        self.d, self.at = data, at

    def token(self) -> bytes:
        m = self.TOKEN.match(self.d, self.at)
        if not m:
            raise ValueError
        self.at = m.end()
        return m[1]

    def value(self, t: bytes | None = None, depth: int = 0):
        t = self.token() if t is None else t
        if depth > 30:
            raise ValueError
        if t == b"<<":
            out = {}
            while (k := self.token()) != b">>":
                if k[:1] != b"/":
                    raise ValueError
                out[re.sub(rb"#([0-9a-fA-F]{2})", lambda m: bytes.fromhex(m[1].decode()), k[1:])] = self.value(None, depth + 1)
            return out
        if t == b"[":
            out = []
            while (k := self.token()) != b"]":
                out.append(self.value(k, depth + 1))
            return out
        if t == b"<":
            end = self.d.index(b">", self.at)
            digits = re.sub(rb"[^0-9a-fA-F]", b"", self.d[self.at : end])
            self.at = end + 1
            return bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode())
        if t == b"(":
            depth_, i = 1, self.at
            while depth_:
                c = self.d[i]
                depth_ += (c == 40) - (c == 41)
                i += 2 if c == 92 else 1
            text = self.d[self.at : i - 1]
            self.at = i
            return re.sub(rb"\\([()\\])", rb"\1", text)
        if t[:1] == b"/":
            return Name(re.sub(rb"#([0-9a-fA-F]{2})", lambda m: bytes.fromhex(m[1].decode()), t[1:]))
        if re.fullmatch(rb"[+-]?\d+", t):
            m = re.compile(rb"\s+\d+\s+R\b").match(self.d, self.at)
            if m:
                self.at = m.end()
                return Ref(int(t))
            return int(t)
        return {b"true": True, b"false": False, b"null": None}.get(t, Raw(t))


def load_real(data: bytes) -> Doc | None:
    """A real file as a Doc, streams inflated and object streams unpacked; None if it is beyond this reader."""
    if b"/Encrypt" in data:
        return None
    objects, packed = {}, []
    root = None
    for m in re.finditer(rb"(?:^|[\r\n ])(\d{1,6}) \d+ obj\b", data):
        r = Reader(data, m.end())
        try:
            v = r.value()
            s = re.compile(rb"\s*stream(\r\n|\n|\r)").match(data, r.at)
            if s and isinstance(v, dict):
                end = data.index(b"endstream", s.end())
                body = data[s.end() : end]
                f = v.get(b"Filter")
                parms = v.get(b"DecodeParms")
                if f in (Name(b"FlateDecode"), [Name(b"FlateDecode")]) and not parms:
                    body = zlib.decompressobj().decompress(body, 2_000_000)
                    v = Stream({k: x for k, x in v.items() if k not in (b"Filter", b"Length")}, body, ["FlateDecode"])
                else:
                    v = Stream({k: x for k, x in v.items() if k != b"Length"}, body)
                if v.entries.get(b"Type") == b"ObjStm":
                    packed.append(v)
                    continue
                if v.entries.get(b"Type") == b"XRef":
                    root = v.entries.get(b"Root", root)
                    continue
        except (ValueError, IndexError, zlib.error):
            continue
        objects[int(m[1])] = v
    for s in packed:
        try:
            first, n = s.entries[b"First"], s.entries[b"N"]
            head = [int(x) for x in s.data[:first].split()[: 2 * n]]
            for num, at in zip(head[::2], head[1::2]):
                objects.setdefault(num, Reader(s.data, first + at).value())
        except (ValueError, IndexError, KeyError, TypeError):
            continue
    m = re.search(rb"/Root\s+(\d+)\s+\d+\s+R", data)
    if root is None and m:
        root = Ref(int(m[1]))
    if not isinstance(root, Ref) or root not in objects or len(objects) > 400:
        return None
    return Doc(objects, int(root))


# ---- Damage ----

INTS = [0, 1, -1, 2, 3, 7, 8, 9, 15, 16, 17, 32, 63, 64, 65, 127, 128, 255, 256, 257, 1000, 4095, 4096, 4097, 32767, 32768, 65535, 65536, 0x10FFFF, 0x110000, 16777216, 2**31 - 1, 2**31, 2**32 - 1, 2**32, 2**53, 2**63 - 1, 2**63, 2**64 - 1, 2**64, 10**18, 10**18 + 1, 10**30]
INTS += [-x for x in INTS]
ODD = [b"9" * 60 + b".", b"-" + b"9" * 60 + b".0", b"9" * 300 + b".5", b"9" * 500 + b".", b"." + b"0" * 400 + b"1", b"1e400", b"--5", b"+-1", b"-", b".", b"0x10", b"1.2.3", b"99999999999999999999 0 R", b"0 0 R", b"1 99999999999 R", b"nul", b"()", b"<", b"(", b"]", b">>", b"endobj", b"[[[[[[[[[[" * 7 + b"]", b"<<" * 70, b"/", b"/#00", b"/#", b"%\n", b"\0" * 9, b"\xff"]
KEYS = [b"Type", b"Subtype", b"Kids", b"Count", b"Parent", b"Contents", b"Resources", b"MediaBox", b"CropBox", b"Rotate", b"Font", b"XObject", b"Filter", b"DecodeParms", b"F", b"DP", b"Predictor", b"Colors", b"Columns", b"BitsPerComponent", b"EarlyChange", b"FirstChar", b"Widths", b"W", b"W2", b"DW", b"DW2", b"FontMatrix", b"FontBBox", b"Encoding", b"Differences", b"BaseEncoding", b"ToUnicode", b"DescendantFonts", b"FontDescriptor", b"MissingWidth", b"Descent", b"FontFile", b"FontFile2", b"Length1", b"CIDSystemInfo", b"Ordering", b"BaseFont", b"BBox", b"Matrix", b"N", b"First", b"Size", b"Index", b"Prev", b"XRefStm", b"Length", b"UseCMap", b"WMode", b"CMapName", b"ColorSpace", b"ExtGState", b"Annots", b"AP", b"AS", b"V", b"FT", b"Ff", b"DA", b"DR", b"Q", b"MK", b"R", b"Opt", b"Rect", b"AcroForm"]
NAMES = [b"Widget", b"FreeText", b"Stamp", b"Popup", b"Tx", b"Btn", b"Ch", b"Off", b"Page", b"Pages", b"Catalog", b"Form", b"Image", b"PS", b"Type0", b"Type1", b"Type3", b"TrueType", b"CIDFontType0", b"CIDFontType2", b"Helvetica", b"Symbol", b"ZapfDingbats", b"Courier", b"Identity-H", b"Identity-V", b"UniGB-UTF16-V", b"UniJIS-UTF8-H", b"GBK-EUC-H", b"90ms-RKSJ-H", b"UniKS-UTF32-H", b"OneByteIdentityH", b"WinAnsiEncoding", b"MacRomanEncoding", b"MacExpertEncoding", b"FlateDecode", b"LZWDecode", b"ASCII85Decode", b"DCTDecode", b"Crypt", b"ObjStm", b"XRef", b"CMap", b"", b"\0", b"a" * 5000]
OPERATORS = b"b B b* B* BDC BI BMC BT BX c cm CS cs d d0 d1 Do DP EI EMC ET EX f F f* G g gs h i ID j J K k l m M MP n q Q re RG rg ri s S SC sc SCN scn sh T* Tc Td TD Tf Tj TJ TL Tm Tr Ts Tw Tz v w W W* y ' \"".split()


def odd_value(rng: random.Random, doc: Doc):
    k = rng.randrange(14)
    if k < 4:
        return rng.choice(INTS)
    if k < 6:
        return Ref(rng.choice(list(doc.objects)))
    if k == 6:
        return Name(rng.choice(NAMES))
    if k == 7:
        return Raw(rng.choice(ODD))
    if k == 8:
        return rng.choice([[], {}, b"", None, True, 0.5, -1e9, Ref(0), Ref(999999), b"\xfe\xff\xd8\x00", b"a" * 70000])
    if k == 9:
        return [rng.choice(INTS) for _ in range(rng.choice([1, 2, 3, 4, 6, 7, 40]))]
    if k == 10:
        v = odd_value(rng, doc)
        return [v] * (1 if isinstance(v, (list, dict)) or isinstance(v, bytes) and len(v) > 100 else rng.choice([1, 100, 5000]))
    if k == 11:
        v = rng.choice(INTS)
        for _ in range(rng.choice([3, 63, 64, 65, 200])):
            v = [v]
        return v
    if k == 12:
        return clone(rng.choice([o for o in doc.objects.values() if not isinstance(o, Stream)] or [None]))
    return {rng.choice(KEYS): rng.choice(INTS) for _ in range(3)}


def containers(doc: Doc) -> list:
    out, stack = [], [o for o in doc.objects.values()]
    while stack:
        v = stack.pop()
        if isinstance(v, Stream):
            v = v.entries
        if isinstance(v, (dict, list)):
            out.append(v)
            stack.extend(v.values() if isinstance(v, dict) else v)
    return out


def damage_value(doc: Doc, rng: random.Random) -> None:
    full = [c for c in containers(doc) if c]
    if not full:
        return
    c = rng.choice(full)
    key = rng.choice(list(c)) if isinstance(c, dict) else rng.randrange(len(c))
    k = rng.randrange(12)
    if k < 5:
        c[key] = odd_value(rng, doc)
    elif k == 5:
        del c[key]
    elif k == 6 and isinstance(c, dict):
        c[rng.choice(KEYS)] = c.pop(key)
    elif k == 7:
        c[rng.choice(KEYS) if isinstance(c, dict) else rng.randrange(len(c))] = odd_value(rng, doc)
    elif k == 8:
        other = rng.choice(full)
        value = rng.choice(list(other.values()) if isinstance(other, dict) else other)
        # a copy, and not of something that has grown already
        c[key] = clone(value) if not isinstance(value, (dict, list)) or len(repr(value)) < 20_000 else None
    elif k == 9 and isinstance(c, list) and len(c) < 10_000:
        c[key:key] = [c[key]] * rng.choice([1, 3, 300, 3000]) if not isinstance(c[key], (dict, list)) else [clone(c[key])]
    elif k == 10 and isinstance(c, list):
        del c[key:]
    elif isinstance(c[key], (int, float)) and not isinstance(c[key], (bool, Ref)):
        c[key] = c[key] + rng.choice([-1, 1, 256, 65536, 2**31, -(2**31)])


def damage_objects(doc: Doc, rng: random.Random) -> None:
    nums = list(doc.objects)
    a, b = rng.choice(nums), rng.choice(nums)
    k = rng.randrange(5)
    if k == 0:
        doc.objects[a], doc.objects[b] = doc.objects[b], doc.objects[a]
    elif k == 1:
        doc.objects[a] = Ref(b)
    elif k == 2 and len(nums) > 3:
        del doc.objects[a]
    elif k == 3:
        doc.objects[rng.choice([0, 70, 5000, 1999999, 2000000, 2000001, 2**32])] = clone(doc.objects[a])
    else:
        doc.objects[a] = odd_value(rng, doc)


def damage_content(data: bytes, rng: random.Random) -> bytes:
    tokens = re.findall(rb"\((?:[^()\\]|\\.)*\)|<[0-9a-fA-F\s]*>|[^\s\[\]()<>]+|\S|\s+", data)
    if not tokens:
        return data
    for _ in range(rng.choice([1, 2, 5, 30])):
        i = rng.randrange(len(tokens))
        k = rng.randrange(9)
        if k == 0:
            tokens[i] = b" " + rng.choice(OPERATORS) + b" "
        elif k == 1:
            tokens[i] = b" %d " % rng.choice(INTS)
        elif k == 2:
            tokens[i] = b" " + rng.choice(ODD) + b" "
        elif k == 3:
            del tokens[i]
        elif k == 4:
            tokens[i : i + 1] = tokens[i : i + rng.choice([1, 8, 40])] * (rng.choice([2, 5, 50]) if len(tokens) < 20_000 else 1)
        elif k == 5:
            j = rng.randrange(len(tokens))
            tokens[i], tokens[j] = tokens[j], tokens[i]
        elif k == 6:
            tokens[i] = b"(" + bytes(rng.randrange(256) for _ in range(rng.choice([1, 9, 300]))).replace(b"\\", b"").replace(b"(", b"").replace(b")", b"") + b")"
        elif k == 7:
            tokens[i] = b" /%s %s " % (rng.choice([b"F1", b"F2", b"F3", b"F4", b"F5", b"F6", b"F7", b"F8", b"Fm0", b"Im0", b"None"]), rng.choice([b"9 Tf", b"Do", b"gs", b"cs", b"0 Tf", b"-8 Tf"]))
        else:
            tokens[i] = b" %s " % b" ".join(b"%.3f" % rng.choice([0, 1, -1, 0.001, 1e6, 1e15, rng.uniform(-900, 900)]) for _ in range(6)) + rng.choice([b"cm", b"Tm", b"c", b"re"]) + b" "
        if not tokens or len(tokens) > 200_000:
            break
    return b"".join(tokens)[:3_000_000]


def damage_binary(data: bytes, rng: random.Random) -> bytes:
    b = bytearray(data)
    for _ in range(rng.choice([1, 2, 6])):
        if not b:
            break
        at = rng.randrange(len(b))
        k = rng.randrange(6)
        if k == 0:
            b[at] = rng.randrange(256)
        elif k < 4:
            size = rng.choice([2, 4])
            at -= at % 2
            b[at : at + size] = (rng.choice(INTS) & (256**size - 1)).to_bytes(size, "big")
        elif k == 4:
            del b[at:]
        else:
            b[at:at] = b[at : at + rng.choice([2, 16, 200])] * rng.choice([1, 20])
    return bytes(b)


def damage_stream(doc: Doc, rng: random.Random) -> None:
    streams = [o for o in doc.objects.values() if isinstance(o, Stream)]
    if not streams:
        return
    s = rng.choice(streams)
    k = rng.randrange(12)
    if k < 7:
        text = s.data[:200].isascii()
        s.data = damage_content(s.data, rng) if text and rng.random() < 0.85 else damage_binary(s.data, rng)
    elif k == 7:
        s.filters = [rng.choice(list(ENCODERS)) for _ in range(rng.choice([0, 1, 2, 3, 9]))]
    elif k == 8:
        s.parms = {key: rng.choice(INTS + [10, 12, 15]) for key in (b"Predictor", b"Colors", b"BitsPerComponent", b"Columns", b"EarlyChange") if rng.random() < 0.6}
        s.filters = s.filters or ["FlateDecode"]
    elif k == 9:
        s.entries[b"Length"] = odd_value(rng, doc)
    elif k == 10:
        s.data = s.data * rng.choice([2, 10]) if len(s.data) < 100_000 else s.data
    else:
        s.entries[b"Filter"] = odd_value(rng, doc)


# ---- Pictures ----

PICTURES: dict[bytes, list[Stream]] = {}
CODECS = [b"DCTDecode", b"JPXDecode", b"JBIG2Decode", b"CCITTFaxDecode", b"raw"]


def gather_pictures(paths: list[pathlib.Path]) -> None:
    """Small pictures of real files, by codec."""
    for path in paths:
        if path.stat().st_size > 3_000_000:
            continue
        doc = load_real(path.read_bytes())
        for o in doc.objects.values() if doc else []:
            if not isinstance(o, Stream) or o.entries.get(b"Subtype") != b"Image" or not 1 < len(o.data) < 40_000:
                continue
            f = o.entries.get(b"Filter")
            f = f[-1] if isinstance(f, list) and f else f
            kind = bytes(f) if isinstance(f, bytes) and bytes(f) in CODECS else b"raw"
            s = o.copy()
            parms = s.entries.get(b"DecodeParms")
            if isinstance(parms, Ref):
                parms = s.entries[b"DecodeParms"] = clone(doc.objects.get(int(parms)))
            shared = parms.get(b"JBIG2Globals") if isinstance(parms, dict) else None
            s.globals = doc.objects.get(int(shared)) if isinstance(shared, Ref) else None
            for key in (b"SMask", b"Mask", b"ColorSpace", b"Width", b"Height"):
                if isinstance(s.entries.get(key), Ref):
                    value = doc.objects.get(int(s.entries[key]))
                    s.entries[key] = clone(value) if not isinstance(value, Stream) else None
            if len(PICTURES.setdefault(kind, [])) < 300:
                PICTURES[kind].append(s)


def put_number(b: bytearray, at: int, size: int, rng: random.Random) -> None:
    if 0 <= at and at + size <= len(b):
        old = int.from_bytes(b[at : at + size], "big")
        new = rng.choice([0, 1, 2, 7, 8, 255, 256, 4095, 65535, 65536, 2**31 - 1, 2**31, 2**32 - 1, old + 1, old - 1, old * 2, old * 16, rng.randrange(1 << (8 * size))])
        b[at : at + size] = (new & (256**size - 1)).to_bytes(size, "big")


def marker_segments(d: bytes, start: int, stop: int) -> list[tuple[int, int]]:
    """Marker segments of a JPEG or JPEG 2000 stream, as (from, to), up to the marker `stop`."""
    out, at = [], start
    while at + 4 <= len(d) and d[at] == 0xFF:
        length = int.from_bytes(d[at + 2 : at + 4], "big")
        out.append((at, min(len(d), at + 2 + length)))
        if d[at + 1] == stop:
            break
        at += 2 + length
    return out


def jbig2_segments(d: bytes) -> list[tuple[int, int, int]]:
    """Segments of a JBIG2 stream: (from, start of its data, to)."""
    out, at = [], 0
    while at + 11 <= len(d):
        count = d[at + 5] >> 5
        number = int.from_bytes(d[at : at + 4], "big")
        if count == 7:
            break
        body = at + 6 + count * (1 if number <= 256 else 2 if number <= 65536 else 4) + (4 if d[at + 4] & 64 else 1) + 4
        length = int.from_bytes(d[body - 4 : body], "big")
        if body > len(d) or length > len(d):
            break
        out.append((at, body, min(len(d), body + length)))
        at = body + length
    return out


def damage_picture_data(kind: bytes, data: bytes, rng: random.Random) -> bytes:
    b = bytearray(data)
    for _ in range(rng.choice([1, 1, 2, 4])):
        d = bytes(b)
        if kind == b"DCTDecode":
            parts = [(f, f, t) for f, t in marker_segments(d, 2, 0xDA)]
        elif kind == b"JPXDecode":
            start = max(0, d.find(b"\xff\x4f\xff\x51"))
            parts = [(f, f, t) for f, t in marker_segments(d, start + 2, 0x90)]
            parts += [(m.start(), m.start(), m.start() + 12) for m in re.finditer(rb"\xff\x90\x00\x0a", d)]
        elif kind == b"JBIG2Decode":
            parts = jbig2_segments(d)
        else:
            parts = []
        k = rng.randrange(10)
        if not parts or k == 9:
            b = bytearray(damage_binary(d, rng))
            continue
        head, body, end = rng.choice(parts)
        if k < 5:
            # a field near the front of a segment: sizes, counts, table numbers
            at = body + rng.randrange(max(1, min(end - body, 48)))
            put_number(b, at, rng.choice([1, 1, 2, 4]), rng)
        elif k == 5:
            del b[head:end]
        elif k == 6:
            b[head:head] = d[head:end] * rng.choice([1, 2, 300])
        elif k == 7:
            other = rng.choice(parts)
            b[head:end] = d[other[0] : other[2]]
        elif kind == b"JBIG2Decode":
            # its number, type, references or length
            put_number(b, head + rng.choice([0, 4, 5, 6]), 1, rng)
            if rng.random() < 0.3:
                put_number(b, body - 4, 4, rng)
        else:
            b[head + 1] = rng.choice([0xC0, 0xC1, 0xC2, 0xC4, 0xDB, 0xDD, 0xDA, 0xEE, 0x51, 0x52, 0x53, 0x5C, 0x5D, 0x90, 0x93, 0xD9])
    return bytes(b)[:2_000_000]


def damage_picture(s: Stream, kind: bytes, rng: random.Random) -> None:
    if rng.random() < 0.8:
        s.data = damage_picture_data(kind, s.data, rng)
    if rng.random() < 0.35:
        key = rng.choice([b"Width", b"Height", b"BitsPerComponent", b"ColorSpace", b"Decode", b"ImageMask", b"DecodeParms"])
        if key in (b"Width", b"Height"):
            s.entries[key] = rng.choice([0, 1, 2, 8, 100, 4096, 20000, 65535, 65536, -1])
        elif key == b"BitsPerComponent":
            s.entries[key] = rng.choice([1, 2, 4, 8, 16, 3, 0, 32])
        elif key == b"ColorSpace":
            s.entries[key] = rng.choice([N("DeviceGray"), N("DeviceRGB"), N("DeviceCMYK"), [N("Indexed"), N("DeviceRGB"), 255, bytes(rng.randrange(256) for _ in range(rng.choice([0, 5, 768])))], [N("DeviceN"), [N("A")] * rng.choice([0, 1, 5, 32, 33]), N("DeviceCMYK"), None], [N("Separation"), N("A"), N("DeviceGray"), None], [N("Lab"), {}], [N("Indexed"), [N("Indexed"), N("DeviceGray"), 1, b""], 1, b"\0"]])
        elif key == b"Decode":
            s.entries[key] = rng.choice([[1, 0], [0, 1], [1], [1, 0, 1, 0, 1, 0], [255, 0]])
        elif key == b"ImageMask":
            s.entries[key] = True
    parms = s.entries.get(b"DecodeParms")
    if isinstance(parms, list) and parms and isinstance(parms[-1], dict):
        parms = parms[-1]
    if isinstance(parms, dict) and rng.random() < 0.5:
        parms[rng.choice([b"K", b"Columns", b"Rows", b"EncodedByteAlign", b"BlackIs1", b"EndOfLine"])] = rng.choice([-1, 0, 1, 4, 8, 1728, 65535, 65536, 2**31, True, False])


def picture_doc(rng: random.Random) -> Doc:
    """One or two pages of damaged pictures at various sizes, some with masks, over a little text."""
    objects = {1: {b"Type": N("Catalog"), b"Pages": Ref(2)}, 2: {b"Type": N("Pages"), b"Kids": [Ref(3)], b"Count": 1}, 5: {b"Type": N("Font"), b"Subtype": N("Type1"), b"BaseFont": N("Helvetica")}}
    names, content, at = {}, b"BT /F1 9 Tf 30 30 Td (page 1) Tj ET ", 10
    for i in range(rng.choice([1, 1, 2, 4])):
        kind = rng.choice([k for k in CODECS if PICTURES.get(k)])
        source = rng.choice(PICTURES[kind])
        s = source.copy()
        if source.globals is not None:
            shared = source.globals.copy()
            if rng.random() < 0.4:
                shared.data = damage_picture_data(kind, shared.data, rng)
            objects[at + 1] = shared
            parms = s.entries[b"DecodeParms"]
            parms[b"JBIG2Globals"] = Ref(at + 1)
        damage_picture(s, kind, rng)
        if rng.random() < 0.2:
            mask = rng.choice(PICTURES[rng.choice([k for k in CODECS if PICTURES.get(k)])]).copy()
            damage_picture(mask, b"raw", rng)
            objects[at + 2] = mask
            s.entries[rng.choice([b"SMask", b"Mask"])] = Ref(at + 2)
        objects[at] = s
        names[b"I%d" % i] = Ref(at)
        at += 3
        a, d = rng.choice([(612, 792), (300, 200), (50, 30), (2, 2), (6000, 9000), (-400, 500)])
        b, c = (0, 0) if rng.random() < 0.8 else (a, -d)
        content += b"q %d %d %d %d %d %d cm /I%d Do Q " % (a if not b else 0, b, c, d if not c else 0, rng.choice([0, 50, 400]), rng.choice([0, 60, 500]), i)
        if rng.random() < 0.05:
            content *= 40
    box = rng.choice([[0, 0, 612, 792]] * 6 + [[0, 0, 20, 20], [0, 0, 1, 9000], [0, 0, 14400, 14400]])
    objects[3] = {b"Type": N("Page"), b"Parent": Ref(2), b"MediaBox": box, b"Contents": Ref(4), b"Resources": {b"Font": {b"F1": Ref(5)}, b"XObject": names}}
    objects[4] = Stream({}, content, ["FlateDecode"])
    return Doc(objects)


UPRIGHT = b"1 0 0 1 "
DRAWN = False
NUMBERS = False
WORDS = b"the of page rate and total next to amount from Lee March bridge (2) 1. 2. a) - $ % 12 1,200 3.5 (40) 2024 -- .... see 7.1.2".split()
ODD = [b"0", b"-1", b"0.0001", b"1" + b"0" * 9, b"-" + b"9" * 12, b"1" + b"0" * 40, b"-1" + b"0" * 160, b"9" * 300, b"0." + b"0" * 60 + b"1", b"32768", b"14400"]
WIDE_MAP = b"begincmap 1 begincodespacerange <0000> <ffff> endcodespacerange 1 beginbfrange <3040> <309f> <3040> endbfrange 1 beginbfrange <4e00> <4eff> <4e00> endbfrange endcmap"


def drawn_part(rng: random.Random, out: list[bytes]) -> None:
    """One thing somewhere on a page: a grid, bands, boxes, curves, or text in one of several arrangements."""
    x, y = rng.choice([0, 36, 72, 200, 330]) + rng.random() * rng.choice([0, 0, 5]), rng.choice([780, 700, 560, 400, 150])
    size = rng.choice([6, 8, 10, 10, 12, 24, 0.5])
    step = size * rng.choice([1.1, 1.2, 1.2, 1.6, 3, 0.4])
    rows, cols = rng.choice([1, 2, 3, 5, 12, 40]), rng.choice([1, 2, 3, 4, 7, 15])
    pitch = rng.choice([15, 40, 70, 120, 250])
    off = rng.choice([0, 0, 0.3, 2, 9])
    kind = rng.randrange(11)

    def shift() -> float:
        return rng.uniform(-off, off)

    def show(px: float, py: float, text: bytes, matrix: bytes = UPRIGHT) -> None:
        out.append(b"BT /F1 %.2f Tf %s%.2f %.2f Tm (%s) Tj ET" % (size, matrix, px, py, text.replace(b"(", b"\\(").replace(b")", b"\\)")))

    if kind == 0:
        for r in range(rows + 1):
            if rng.random() < 0.9:
                out.append(b"%.2f %.2f m %.2f %.2f l S" % (x + shift(), y - r * step + shift(), x + cols * pitch + shift(), y - r * step + shift()))
        for c in range(cols + 1):
            if rng.random() < 0.9:
                out.append(b"%.2f %.2f m %.2f %.2f l S" % (x + c * pitch + shift(), y + shift(), x + c * pitch + shift(), y - rows * step + shift()))
    elif kind == 1:
        for r in range(rows):
            for c in range(rng.choice([1, 1, cols])):
                if rng.random() < 0.7:
                    out.append(b"%.1f %.1f 1 rg %.2f %.2f %.2f %.2f re %s 0 g" % (rng.random(), rng.random(), x + c * pitch + shift(), y - r * step + shift(), rng.choice([pitch, cols * pitch, -pitch, 0.5]), rng.choice([step, 0.5, -step, 0]), rng.choice([b"f", b"B", b"S", b"f*"])))
    elif kind == 2:
        for _ in range(rows * cols):
            out.append(b"%.1f g %.1f %.1f %.1f %.1f re f 0 g" % (rng.random(), rng.uniform(-50, 650), rng.uniform(-50, 850), rng.choice([rng.uniform(0, 700), 1]), rng.choice([rng.uniform(0, 800), 1])))
    elif kind == 3:
        for _ in range(rows):
            out.append(b" ".join(b"%.1f" % rng.uniform(0, 700) for _ in range(2)) + b" m " + b" ".join(b"%.1f" % rng.uniform(0, 700) for _ in range(6)) + rng.choice([b" c S", b" c f", b" c h B"]))
    elif kind == 4 or kind == 5:
        # a table, with holes and cells of several lines
        for r in range(rows):
            for c in range(cols):
                if rng.random() < 0.85:
                    for k in range(rng.choice([1, 1, 1, 2, 3])):
                        show(x + c * pitch + shift(), y - r * step - k * size * 1.1 + shift(), b" ".join(rng.choice(WORDS) for _ in range(rng.choice([1, 1, 2, 4]))))
    elif kind == 6:
        for c in range(rng.choice([1, 2, 3])):
            for r in range(rows):
                show(x + c * rng.choice([180, 270]) + shift(), y - r * step + rng.choice([0, 0, shift()]), b" ".join(rng.choice(WORDS) for _ in range(rng.choice([5, 8, 12]))))
    elif kind == 7:
        matrix = rng.choice([b"0 1 -1 0 ", b"0 -1 1 0 ", b"-1 0 0 -1 ", b"0.7 0.7 -0.7 0.7 "])
        for r in range(rows):
            show(x + r * step + shift(), y - 100, b" ".join(rng.choice(WORDS) for _ in range(4)), matrix)
    elif kind == 9:
        # words anywhere, near and far, some at places that are no numbers once the matrices are multiplied
        out.append(b"q")
        for _ in range(rows * cols):
            if rng.random() < 0.1:
                out.append(b" ".join(rng.choice(ODD) for _ in range(6)) + b" cm")
            spot = [rng.choice(ODD) if rng.random() < 0.15 else b"%.2f" % rng.uniform(-100, 900) for _ in range(6)]
            straight = b"1 0 0 1 " + b" ".join(spot[4:]) if rng.random() < 0.7 else b" ".join(spot)
            out.append(b"BT /F1 %s Tf %s Tm %s Tc %s Tw (%s) Tj ET" % (rng.choice([b"9", b"9", b"12", rng.choice(ODD)]), straight, rng.choice([b"0", b"0", rng.choice(ODD)]), rng.choice([b"0", b"0", rng.choice(ODD)]), b"some words in odd places"[: rng.randrange(3, 24)]))
        out.append(b"Q")
    elif kind == 10:
        # a crowd: thousands of words with no order
        for _ in range(rng.choice([300, 1500, 6000]) if rng.random() < 0.3 else 60):
            show(rng.uniform(0, 600), rng.uniform(0, 790), rng.choice(WORDS))
    else:
        for c in range(cols):
            for r in range(rows):
                out.append(b"BT /F2 %.2f Tf 1 0 0 1 %.2f %.2f Tm <%04x> Tj ET" % (size, x + c * size * 1.6 + shift(), y - r * step + shift(), rng.choice([0x3042, 0x3057, 0x4E00, 0x4E8C]) + rng.randrange(9)))


def drawn_doc(rng: random.Random) -> Doc:
    """A document of one page or several, each with the same crowd of things on it or one of its own."""
    objects = {
        1: {b"Type": N("Catalog"), b"Pages": Ref(2)},
        3: {b"Type": N("Font"), b"Subtype": N("Type1"), b"BaseFont": rng.choice([N("Helvetica"), N("Courier-Bold")])},
        4: {b"Type": N("Font"), b"Subtype": N("Type0"), b"BaseFont": N("Wide"), b"Encoding": N(rng.choice(["Identity-H", "Identity-H", "Identity-V"])), b"DescendantFonts": [Ref(5)], b"ToUnicode": Ref(6)},
        5: {b"Type": N("Font"), b"Subtype": N("CIDFontType2"), b"BaseFont": N("Wide"), b"DW": 1000},
        6: Stream({}, WIDE_MAP),
    }
    kids = []
    for i in range(rng.choice([1, 1, 1, 2, 4])):
        parts: list[bytes] = []
        for _ in range(rng.choice([1, 2, 3, 5, 9, 25])):
            drawn_part(rng, parts)
        if rng.random() < 0.2:
            rng.shuffle(parts)
        if rng.random() < 0.03:
            parts *= 20
        box = rng.choice([[0, 0, 612, 792]] * 5 + [[0, 0, 300, 400], [-100, -100, 900, 900], [0, 0, 5, 5]])
        objects[10 + 2 * i] = {b"Type": N("Page"), b"Parent": Ref(2), b"MediaBox": box, b"Rotate": rng.choice([0, 0, 0, 90]), b"Contents": Ref(11 + 2 * i), b"Resources": {b"Font": {b"F1": Ref(3), b"F2": Ref(4)}}}
        objects[11 + 2 * i] = Stream({}, b"\n".join(parts), ["FlateDecode"])
        kids.append(Ref(10 + 2 * i))
    objects[2] = {b"Type": N("Pages"), b"Kids": kids, b"Count": len(kids)}
    return Doc(objects)


PLAIN_NUMBER = re.compile(rb"(?<![\w./(<#-])-?\d+\.?\d*(?=[\s\]])")


def any_number(rng: random.Random) -> bytes:
    """An edge, or any size at all: the thresholds of the code lie between."""
    if rng.random() < 0.35:
        return rng.choice(ODD)
    v = 10 ** rng.uniform(0.5, 11) * rng.choice([1, 1, -1])
    return b"%d" % v if rng.random() < 0.8 else b"%.5f" % (1 / v)


def number_doc(docs: list[Doc], rng: random.Random) -> Doc:
    """A page whose fonts say everything they can, or a real file, with some of its numbers replaced."""
    if rng.random() < 0.7:
        doc = drawn_doc(rng)
        doc.objects[3] |= {b"FirstChar": 32, b"LastChar": 126, b"Widths": [500] * 95, b"FontDescriptor": Ref(7)}
        doc.objects[5] |= {b"W": [0x3042, [900, 1000], 0x4E00, 0x4E10, 1000], b"DW2": [880, -1000], b"FontDescriptor": Ref(7)}
        doc.objects[7] = {b"Type": N("FontDescriptor"), b"Ascent": 750, b"Descent": -250, b"CapHeight": 700, b"ItalicAngle": 0, b"MissingWidth": 500, b"FontBBox": [0, -250, 1000, 750]}
        if rng.random() < 0.3:
            doc.objects[3] = {b"Type": N("Font"), b"Subtype": N("Type3"), b"FontBBox": [0, 0, 10, 10], b"FontMatrix": [0.1, 0, 0, 0.1, 0, 0], b"CharProcs": {b"a": Ref(8), b"e": Ref(8)},
                              b"Encoding": {b"Differences": [97, N("a"), 101, N("e")]}, b"FirstChar": 97, b"LastChar": 101, b"Widths": [8, 8, 8, 8, 8]}
            doc.objects[8] = Stream({}, b"8 0 d0 0 0 7 7 re f")
    else:
        source = rng.choice(docs)
        doc = Doc(clone(source.objects), source.root)
    lists = [c for c in containers(doc) for k in [0] if any(isinstance(v, (int, float)) and not isinstance(v, (bool, Ref)) for v in (c.values() if isinstance(c, dict) else c))]
    for _ in range(rng.choice([0, 1, 1, 2, 5])):
        if not lists:
            break
        c = rng.choice(lists)
        keys = [k for k in (c if isinstance(c, dict) else range(len(c))) if isinstance(c[k], (int, float)) and not isinstance(c[k], (bool, Ref)) and k not in (b"Length", b"Count", b"Length1", b"Predictor", b"Columns")]
        for k in rng.sample(keys, min(len(keys), rng.choice([1, 1, 4, 100]))):
            c[k] = Raw(any_number(rng))
    streams = [v for v in doc.objects.values() if isinstance(v, Stream) and re.search(rb"\bT[jJ]\b|\bre\b|\bcm\b", v.data) and len(v.data) < 300_000]
    for s in streams:
        places = [m.span() for m in PLAIN_NUMBER.finditer(s.data)]
        if not places or rng.random() < 0.2:
            continue
        values = [any_number(rng) for _ in range(rng.choice([1, 2, 30]))]
        out, last = [], 0
        for a, b in sorted(rng.sample(places, min(len(places), rng.choice([1, 1, 2, 5, 20, len(places) // 10 + 1])))):
            out += [s.data[last:a], rng.choice(values)]
            last = b
        s.data = b"".join([*out, s.data[last:]])
        if rng.random() < 0.4:
            # one letter or box of any size whose middle is anywhere on the page
            z, x, y = int(10 ** rng.uniform(1.5, 10)), rng.randint(-50, 600), rng.randint(-50, 850)
            s.data += rng.choice([b" BT /F1 %d Tf %d %d Td (A) Tj ET" % (z, x, y - round(0.293 * z)), b" BT /F1 %d Tf %d %d Td (word word) Tj ET" % (z, x - z // 4, y - round(0.293 * z)),
                                  b" %d %d %d %d re S" % (-z, y - z, 2 * z, 2 * z), b" 1 g BT /F1 1 Tf 10 0 0 %d 0 %d Tm (A b) Tj ET" % (z, y - round(0.293 * z))])
    return doc


# ---- Writing ----


def body_of(s: Stream, rng: random.Random, seal=None) -> bytes:
    data = s.data
    parms = s.parms
    if parms and isinstance(parms.get(b"Predictor"), int) and 10 <= parms[b"Predictor"] <= 15 and 0 < parms.get(b"Columns", 1) < 4096:
        data = png_rows(data, parms.get(b"Columns", 1), rng)
    for f in reversed(s.filters):
        data = ENCODERS[f](data) if len(data) < 4_000_000 else data
    if seal:
        data = seal(data)
    entries = dict(s.entries)
    if s.filters and b"Filter" not in entries:
        names = [N(f) for f in s.filters]
        entries[b"Filter"] = names[0] if len(names) == 1 else names
    if parms and b"DecodeParms" not in entries:
        entries[b"DecodeParms"] = [None] * (len(s.filters) - 1) + [parms] if len(s.filters) > 1 else parms
    entries.setdefault(b"Length", len(data))
    return write(entries, None) + b"\nstream\n" + data + b"\nendstream"


def write_doc(doc: Doc, rng: random.Random) -> bytes:
    """Writes the objects in one of the layouts the format allows, some with a small lie in it."""
    layout = rng.choice(["table", "table", "stream", "packed", "packed", "hybrid", "update", "none"])
    cipher = Cipher(rng.choice(CIPHERS)) if rng.random() < 0.25 else None
    lie = rng.random() < 0.3
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    packed: dict[int, tuple[int, int]] = {}
    objects = {k: v for k, v in doc.objects.items() if k >= 0}
    top = max([k for k in objects if k < 100_000] or [1]) + 1
    trailer: dict = {b"Root": Ref(doc.root), b"ID": [FILE_ID, FILE_ID]}

    def put(num: int, v, plain: bool = False) -> None:
        seal = cipher.seal(num) if cipher and not plain and num < 2**24 else None
        offsets[num] = len(out)
        out.extend(b"%d 0 obj\n" % num)
        out.extend(body_of(v, rng, seal) if isinstance(v, Stream) else write(v, seal))
        out.extend(b"\nendobj\n")

    if cipher:
        settings = clone(cipher.dict)
        if rng.random() < 0.3:
            settings[rng.choice(list(settings))] = odd_value(rng, doc)
        put(top, settings, True)
        trailer[b"Encrypt"] = Ref(top)
        top += 1
    small = [k for k, v in objects.items() if not isinstance(v, Stream) and k < 100_000]
    if layout in ("packed", "hybrid"):
        rng.shuffle(small)
        for at in range(0, len(small), 15):
            group = small[at : at + 15]
            head, body = b"", b""
            for i, num in enumerate(group):
                head += b"%d %d " % (num, len(body))
                body += write(objects[num]) + b" "
                packed[num] = (top, i)
            entries = {b"Type": N("ObjStm"), b"N": len(group), b"First": len(head)}
            if lie and rng.random() < 0.5:
                entries[rng.choice([b"N", b"First", b"Extends"])] = odd_value(rng, doc)
            data = head + body
            if lie and rng.random() < 0.3:
                data = damage_content(data, rng)
            put(top, Stream(entries, data, ["FlateDecode"]))
            top += 1
    for num, v in objects.items():
        if num not in packed:
            put(num, v)

    def table(entries: dict[int, int], more: dict) -> int:
        start = len(out)
        out.extend(b"xref\n0 1\n0000000000 65535 f \n")
        for num in sorted(entries):
            at = entries[num]
            if lie and rng.random() < 0.05:
                at = rng.choice([0, 1, at + 1, at - 1, len(out), 9999999999, rng.randrange(len(out))])
            out.extend(b"%d 1\n%010d 00000 n \n" % (num, at))
        size = rng.choice(INTS) if lie and rng.random() < 0.2 else top
        out.extend(b"trailer\n" + write({b"Size": size, **trailer, **more}) + b"\n")
        return start

    def xref_stream(num: int, more: dict) -> int:
        w = [rng.choice([0, 1, 1, 2]) if lie else 1, rng.choice([4, 5, 8]), rng.choice([1, 2, 4])]
        rows, index = b"", []
        known = {**{k: (1, v, 0) for k, v in offsets.items()}, **{k: (2, *v) for k, v in packed.items()}, num: (1, len(out), 0)}
        for k in sorted(known):
            index += [k, 1]
            fields = list(known[k])
            if lie and rng.random() < 0.05:
                fields[rng.randrange(3)] = rng.choice(INTS)
            rows += b"".join((f & (256**n - 1)).to_bytes(n, "big") for f, n in zip(fields, w))
        entries = {b"Type": N("XRef"), b"Size": top + 1, b"W": w, b"Index": index, **trailer, **more}
        if lie and rng.random() < 0.4:
            entries[rng.choice([b"W", b"Index", b"Size", b"Prev", b"Type", b"Root"])] = odd_value(rng, doc)
        if rng.random() < 0.4:
            s = Stream(entries, rows, ["FlateDecode"], {b"Predictor": 12, b"Columns": sum(w) or 1})
        else:
            s = Stream(entries, rows, ["FlateDecode"])
        start = len(out)
        put(num, s, True)
        return start

    if layout == "none":
        out.extend(b"trailer\n" + write(trailer) + b"\n%%EOF\n")
        return bytes(out)
    if layout == "table":
        start = table(offsets, {})
    elif layout == "hybrid":
        inner = xref_stream(top, {})
        start = table(offsets, {b"XRefStm": inner if not lie else rng.choice([inner, 0, 1, len(out), rng.choice(INTS)])})
    elif layout in ("stream", "packed"):
        start = xref_stream(top, {})
    else:
        first = table(offsets, {})
        changed = {}
        for num in rng.sample(list(offsets), min(3, len(offsets))):
            if num in objects:
                put(num, objects[num] if rng.random() < 0.5 else odd_value(rng, doc))
                changed[num] = offsets[num]
        here = len(out)
        start = table(changed, {b"Prev": first if not lie else rng.choice([first, here, 1, len(out) - 5, rng.choice(INTS)])})
    if lie and rng.random() < 0.15:
        start = rng.choice([0, 1, start + 1, len(out), 2**63, rng.randrange(len(out))])
    out.extend(b"startxref\n%d\n%%%%EOF\n" % start)
    return bytes(out)


def make_case(docs: list[Doc], seed: int, number: int) -> bytes:
    rng = random.Random(f"{seed}:{number}")
    if PICTURES:
        return write_doc(picture_doc(rng), rng)
    if DRAWN:
        return write_doc(drawn_doc(rng), rng)
    if NUMBERS:
        return write_doc(number_doc(docs, rng), rng)
    # half from the built documents, which hold every feature
    doc = docs[rng.randrange(2)] if rng.random() < 0.5 or len(docs) == 2 else rng.choice(docs)
    doc = Doc(clone(doc.objects), doc.root)
    for _ in range(rng.choice([0, 1, 1, 2, 3, 6, 15])):
        rng.choice([damage_value, damage_value, damage_stream, damage_stream, damage_objects])(doc, rng)
    try:
        data = write_doc(doc, rng)
    except RecursionError:
        # nested deeper than Python writes: the arrays of `odd_value` cover depth
        data = write_doc(docs[0], rng)
    if len(data) > 20_000_000:
        # copies of copies: only slow
        data = data[:20_000_000]
    if rng.random() < 0.1:
        data = damage_binary(data, rng)
    if data and rng.random() < 0.03:
        data = data[: rng.randrange(len(data))]
    return data


# ---- Running ----


def run(binary: str, args: list[str], seconds: float, asan: bool, out_path: pathlib.Path) -> tuple[int, float, int, pathlib.Path, bytes]:
    """Exit status (negative for a signal), seconds, peak RSS in KiB, the file with stdout, and stderr."""
    if asan:
        # an instrumented program needs far more, and addresses without end
        args = [args[0], "--max-memory", "0", *args[1:]]
    err_path = out_path.with_suffix(".err")
    if WINDOWS:
        with out_path.open("wb") as out, err_path.open("wb") as err:
            code, took, _, peak = measured([binary, *args], seconds + 1, out, err, {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"})
        return code, took, peak, out_path, err_path.read_bytes()
    start = time.monotonic()
    pid = os.fork()
    if pid == 0:
        try:
            for path, fd in ((out_path, 1), (err_path, 2)):
                os.dup2(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), fd)
            if not asan and sys.platform != "darwin":  # macOS has no such limit
                resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
            signal.alarm(int(seconds) + 1)
            env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
            env["ASAN_OPTIONS"] = "detect_leaks=0:abort_on_error=1:quarantine_size_mb=32:hard_rss_limit_mb=4000"
            env["TSAN_OPTIONS"] = "halt_on_error=1:abort_on_error=1:hard_rss_limit_mb=4000"
            env["UBSAN_OPTIONS"] = "halt_on_error=1:abort_on_error=1"
            os.execve(binary, [binary, *args], env)
        finally:
            os._exit(127)
    _, status, usage = os.wait4(pid, 0)
    took = time.monotonic() - start
    err = err_path.read_bytes()
    return os.waitstatus_to_exitcode(status), took, usage.ru_maxrss // RSS_UNIT, out_path, err


def problem(result, files: list[str], asan: bool, records: bool = True) -> str | None:
    code, took, rss, out, err = result
    first = err.decode("utf-8", "replace")
    if code not in ALLOWED:
        where = [line for line in first.splitlines() if "trap" in line or "ERROR" in line or "runtime error" in line or "SUMMARY" in line]
        return f"exit {code}: {' | '.join(where)[:300] or first[-300:]}"
    if took > SECONDS * (10 if asan else 1):
        return f"{took:.1f} s"
    if rss > RSS_KB + max(os.path.getsize(f) for f in files) // 1024 and not asan:
        return f"{rss >> 10} MB"
    if records is False:
        out = out.read_bytes()
        try:
            out.decode("utf-8")
        except UnicodeDecodeError as e:
            return f"bad output: {e!r}"[:300]
        return f"{len(out)} bytes from read" if len(out) > READ_BYTES else "nothing said" if not out and not err else None
    seen = set()
    try:
        # a page that is listed thousands of times gives a gigabyte: never all of it at once
        with open(out, encoding="utf-8", newline="\n") as lines:
            for line in lines:
                if not line.endswith("\n"):
                    break
                record = json.loads(line)
                seen.add(record["file"])
                if "page_count" in record and record.get("pages") is None:
                    continue  # `info` on a file that needs a password
                if record["result"] is None and record["error"] is None:
                    return "a record with neither result nor error"
                if record["error"] and code == 0:
                    return "an error with exit 0"
    except (ValueError, KeyError) as e:
        return f"bad output: {e!r}"[:300]
    if any(f not in seen for f in files):
        return "a file without a record"
    return None


def worker(arguments) -> tuple[int, list, float, int, collections.Counter]:
    binary, corpus, seed, start, count, asan, keep, deadline, threads = arguments
    if time.monotonic() > deadline:
        return 0, [], 0.0, 0, collections.Counter()
    docs = DOCS
    rng = random.Random(f"{seed}:command:{start}")
    command = rng.choice(PICTURE_COMMANDS if PICTURES else DRAWN_COMMANDS if DRAWN or NUMBERS else COMMANDS)
    home = pathlib.Path("/dev/shm" if os.path.isdir("/dev/shm") else tempfile.gettempdir()) / f"pdfblood-fuzz-{os.getpid()}"
    home.mkdir(exist_ok=True)
    files = []
    for i in range(start, start + count):
        path = home / f"{i}.pdf"
        path.write_bytes(make_case(docs, seed, i))
        files.append(str(path))
    base = [*command, "--jsonl"]
    if command[0] == "read":
        # one file at a time, and no records
        out = pathlib.Path(keep) / f"out-{os.getpid()}"
        fails, slowest, most, codes = [], 0.0, 0, collections.Counter()
        for i, path in enumerate(files):
            one = run(binary, [*command, path], SECONDS * (10 if asan else 1), asan, out)
            slowest, most = max(slowest, one[1]), max(most, one[2])
            codes[one[0]] += 1
            what = problem(one, [path], asan, records=False)
            if what:
                kept = pathlib.Path(keep) / f"{seed}-{start + i}.pdf"
                kept.write_bytes(pathlib.Path(path).read_bytes())
                fails.append((start + i, " ".join(command), what, str(kept)))
        for path in [*files, out, out.with_suffix(".err")]:
            os.unlink(path)
        return count, fails, slowest, most, codes
    fails = []
    # on the disk: a page listed thousands of times gives a lot of output
    out = pathlib.Path(keep) / f"out-{os.getpid()}"
    jobs = str(threads) if threads else rng.choice(["1", "1", "3"])
    result = run(binary, [*base, "--jobs", jobs, *files], 120 if asan else 40, asan, out)
    slowest, most = result[1], result[2] if jobs == "1" else 0
    codes = collections.Counter()
    if problem(result, files, asan):
        found = False
        for i, path in enumerate(files):
            one = run(binary, [*base, "--jobs", "1", path], SECONDS * (10 if asan else 1), asan, out)
            what = problem(one, [path], asan)
            if what:
                found = True
                kept = pathlib.Path(keep) / f"{seed}-{start + i}.pdf"
                kept.write_bytes(pathlib.Path(path).read_bytes())
                fails.append((start + i, " ".join(base), what, str(kept)))
        if not found:
            fails.append((start, " ".join([*base, "--jobs", jobs]), "only as a batch: " + str(problem(result, files, asan)), ""))
    codes[result[0]] += 1
    for path in [*files, out, out.with_suffix(".err")]:
        os.unlink(path)
    return count, fails, slowest, most, codes


DOCS: list[Doc] = []


def prepare(args: argparse.Namespace) -> None:
    """The documents to start from, in this process."""
    global DRAWN, NUMBERS
    DRAWN, NUMBERS = args.drawn, args.numbers
    DOCS.extend(feature_docs(random.Random(0)))
    # small files for inline images, maps, layers, annotations and fields
    for p in sorted([*(ROOT / "tests" / "cases").glob("E*.pdf"), *(ROOT / "tests" / "cases").glob("N*.pdf")]):
        doc = load_real(p.read_bytes())
        if doc:
            DOCS.append(doc)
    corpus = pathlib.Path(args.corpus)
    if corpus.is_dir():
        found = sorted(corpus.rglob("*.pdf"))
        random.Random(args.seed).shuffle(found)
        for p in found:
            if p.stat().st_size < 60_000 and len(DOCS) < 500:
                doc = load_real(p.read_bytes())
                if doc:
                    DOCS.append(doc)
    if args.pictures:
        found = sorted(corpus.rglob("*.pdf")) if corpus.is_dir() else []
        gather_pictures([*sorted((ROOT / "tests" / "cases").glob("S*.pdf")), *sorted((ROOT / "tests" / "pictures").glob("*.pdf")), *found])
        print("pictures:", {k.decode(): len(v) for k, v in PICTURES.items()})
    # derived once here, not in every worker
    for kind in CIPHERS:
        Cipher(kind)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default=BIN)
    parser.add_argument("--corpus", default=str(ROOT / "corpus"))
    parser.add_argument("--cases", type=int, default=8000)
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--threads", type=int, default=0, help="--jobs of the program; by default 1 or 3")
    parser.add_argument("--seconds", type=float, default=1e9)
    parser.add_argument("--asan", action="store_true", help="the binary is instrumented: more time, no memory limit")
    parser.add_argument("--pictures", action="store_true", help="damaged pictures, looked at")
    parser.add_argument("--drawn", action="store_true", help="crowded pages")
    parser.add_argument("--numbers", action="store_true", help="numbers of any size")
    parser.add_argument("--keep", default=str(ROOT / "build" / "fuzz"))
    parser.add_argument("--only", type=int, help="write this case to --keep and stop")
    args = parser.parse_args()

    prepare(args)
    pathlib.Path(args.keep).mkdir(parents=True, exist_ok=True)
    if args.only is not None:
        target = pathlib.Path(args.keep) / f"{args.seed}-{args.only}.pdf"
        target.write_bytes(make_case(DOCS, args.seed, args.only))
        print(target)
        return
    deadline = time.monotonic() + args.seconds
    # an instrumented program gives little memory back between files
    batch = BATCH // 4 if args.asan else BATCH
    work = [(args.binary, args.corpus, args.seed, at, min(batch, args.first + args.cases - at), args.asan, args.keep, deadline, args.threads) for at in range(args.first, args.first + args.cases, batch)]
    cases, fails, slowest, most, codes = 0, [], 0.0, 0, collections.Counter()
    # where a process cannot be copied each one prepares for itself
    context = {"context": "spawn", "more": {"initializer": prepare, "initargs": (args,)}} if WINDOWS else {"context": "fork", "more": {}}
    with multiprocessing.get_context(context["context"]).Pool(args.jobs, **context["more"]) as pool:
        for n, found, took, rss, status in pool.imap_unordered(worker, work):
            cases += n
            fails += found
            slowest, most = max(slowest, took), max(most, rss)
            codes += status
    kinds = collections.Counter(re.sub(r"\d+", "N", f[2]) for f in fails)
    print(f"{len(DOCS)} documents to start from; {cases} cases, {len(fails)} failures; slowest batch {slowest:.1f} s, most memory {most >> 10} MB; statuses {dict(codes)}")
    for kind, n in kinds.most_common(30):
        example = next(f for f in fails if re.sub(r"\d+", "N", f[2]) == kind)
        print(f"{n:6d}  {kind}\n        case {example[0]} [{example[1]}] {example[3]}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
