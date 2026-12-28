"""End-to-end tests of `form`: a form with every kind of field, built here, is listed, filled, refused and flattened."""

import json
import pathlib
import re
import shutil
import subprocess
import sys
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from cli_test import BIN, ROOT, WINDOWS, pdf, stream  # noqa: E402

WORK = ROOT / "build" / "forms"
failures: list[str] = []
checks = 0


def check(name: str, got, want) -> None:
    global checks
    checks += 1
    if got != want:
        failures.append(f"{name}: got {str(got)[:400]}, not {str(want)[:400]}")


def call(*args: str, text: str = "", status: int = 0):
    r = subprocess.run([BIN, "form", *args], input=text, capture_output=True, text=True, timeout=60)
    if r.returncode != status:
        failures.append(f"form {' '.join(args)[:200]}: status {r.returncode}, not {status}: {r.stderr[:300]}")
    return r


def widget(body: str, rect: str) -> bytes:
    return f"<< /Type /Annot /Subtype /Widget /P 3 0 R /F 4 /Rect [{rect}] {body} >>".encode()


def make(extra: str = "", acro: str = "") -> bytes:
    fields = [
        widget("/FT /Tx /T (name) /TU (Your name)", "10 270 150 290"),
        widget("/FT /Tx /T (notes) /Ff 4096 /MK << /BG [0.9] /BC [0] >>", "10 200 150 260"),
        widget("/FT /Tx /T (code) /Ff 16777216 /MaxLen 5", "10 170 110 190"),
        widget("/FT /Tx /T (fixed) /Ff 1 /V (as it is)", "10 140 110 160"),
        widget("/FT /Btn /T (agree) /AS /Off /AP << /N << /On 18 0 R /Off 19 0 R >> >>", "10 110 20 120"),
        widget("/FT /Btn /T (bare) /MK << /BC [0] /CA (8) >>", "30 110 40 120"),
        b"<< /FT /Btn /Ff 32768 /T (size) /V /Off /Opt [(small) (large)] /Kids [12 0 R 13 0 R] >>",
        widget("/Parent 11 0 R /AS /Off /AP << /N << /0 18 0 R /Off 19 0 R >> >>", "50 110 60 120"),
        widget("/Parent 11 0 R /AS /Off /AP << /N << /1 18 0 R /Off 19 0 R >> >>", "70 110 80 120"),
        widget("/FT /Ch /Ff 131072 /T (country) /Opt [[(es) (Spain)] [(no) (Norway)]]", "10 80 110 100"),
        widget("/FT /Ch /Ff 2097152 /T (days) /Opt [(Mon) (Tue) (Wed)]", "10 30 110 75"),
        b"<< /T (address) /Kids [17 0 R] >>",
        widget("/FT /Tx /T (city) /Parent 16 0 R /MK << /R 90 >>", "170 200 190 290"),
        stream(b"0 0 10 10 re f", b"/Type /XObject /Subtype /Form /BBox [0 0 10 10] "),
        stream(b"0 0 10 10 re S", b"/Type /XObject /Subtype /Form /BBox [0 0 10 10] "),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    shown = " ".join(f"{n} 0 R" for n in (5, 6, 7, 8, 9, 10, 12, 13, 14, 15, 17))
    return pdf([
        f"<< /Type /Catalog /Pages 2 0 R {extra} /AcroForm << /Fields [5 0 R 6 0 R 7 0 R 8 0 R 9 0 R 10 0 R 11 0 R 14 0 R 15 0 R 16 0 R] /DA (/Helv 0 Tf 0 0 1 rg) /DR << /Font << /Helv 20 0 R >> >> {acro} >> >>".encode(),
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 300] /Contents 4 0 R /Resources << /Font << /Helv 20 0 R >> >> /Annots [{shown}] >>".encode(),
        stream(b"BT /Helv 8 Tf 115 175 Td (Postal code) Tj ET"),
        *fields,
    ])


def listed(path) -> dict:
    return {f["name"]: f for f in json.loads(call(str(path), "--json").stdout or '{"fields": []}')["fields"]}


def content_of(path) -> str:
    """All streams of a file, unpacked: enough to see what is drawn."""
    data, out = pathlib.Path(path).read_bytes(), []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        try:
            out.append(zlib.decompress(m[1]))
        except zlib.error:
            out.append(m[1])
    return b"\n".join(out).decode("latin-1")


def simple(fields: list[str], *, page: str = "", content: bytes = b"", more: list[bytes] = [], acro: str = "") -> bytes:
    """One page of 600 x 800 whose fields are the objects from 6 on; `more` follow them."""
    refs = " ".join(f"{6 + i} 0 R" for i in range(len(fields)))
    return pdf([
        f"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [{refs}] /DA (/Helv 12 Tf 0 g) /DR << /Font << /Helv 5 0 R >> >> {acro} >> >>".encode(),
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents 4 0 R /Annots [{refs}] {page} >>".encode(),
        stream(content),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        *[f"<< /Type /Annot /Subtype /Widget /P 3 0 R /F 4 {f} >>".encode() for f in fields],
        *more,
    ])


def filled(name: str, data: bytes, *args: str, status: int = 0) -> tuple[str, str]:
    """What is drawn in the file that comes out, and what was said."""
    source, out = WORK / f"{name}.pdf", WORK / f"{name}-out.pdf"
    source.write_bytes(data)
    out.unlink(missing_ok=True)
    r = call(str(source), *args, "-o", str(out), "--force", status=status)
    return content_of(out) if status == 0 and r.returncode == 0 else "", r.stderr


def starts(drawn: str) -> list[float]:
    """Where the letters of cells begin."""
    return [float(m) for m in re.findall(r"1 0 0 1 ([\d.]+) [\d.]+ Tm", drawn)]


def combs() -> None:
    """Letters in cells: the side they stand on, the lines between them, the border and the ground."""
    comb = "/FT /Tx /Ff 16777216 /MaxLen 10 /Rect [20 100 220 120]"
    for side, first in ((0, 0), (1, 3), (2, 7)):
        x = starts(filled("comb", simple([f"/T (a) /Q {side} {comb}"]), "--set", "a=555")[0])
        check(f"cells on side {side}", [int(v // 20) for v in x], [first, first + 1, first + 2])
    drawn, _ = filled("comb", simple([f"/T (a) {comb} /MK << /BC [1 0 0] /BG [0.5] >>"]), "--set", "a=5")
    check("lines between cells", (re.findall(r"([\d.]+) 19\.5 m ([\d.]+) 0\.5 l", drawn), "0.5 g" in drawn, "1 0 0 RG" in drawn), ([(f"{20 * i}",) * 2 for i in range(1, 10)], True, True))
    bare = f"/T (a) {comb} /MK << /BC [0] >> /BS << /W 0 >>"
    drawn, _ = filled("comb", simple([bare]), "--set", "a=5")
    check("a width of 0 is no border", (" re S" in drawn, " l " in drawn), (False, False))
    for old, want in ((b"q 0 G 0.5 w 0.25 0.25 199 19 re s Q /Tx BMC EMC", " 0.5 w "), (b"0 G 0 w 0 0 200 20 re s /Tx BMC EMC", " 0 w "), (b"0.3 w /Tx BMC 0 0 9 9 re S EMC", "")):
        look = stream(old, b"/Type /XObject /Subtype /Form /BBox [0 0 200 20] ")
        drawn, _ = filled("comb", simple([bare + " /AP << /N 7 0 R >>"], more=[look]), "--set", "a=5")
        check(f"but what the file has drawn stays: {old[:14]}", (bool(want) and want in drawn, len(re.findall(r" l ", drawn))), (bool(want), 9 if want else 0))
    drawn, _ = filled("comb", simple([f"/T (a) {comb} /MK << /BC [0] >> /BS << /W 3 /S /B >>"]), "--set", "a=1234567890")
    check("cells inside a thick edge", (starts(drawn)[0] > 6, starts(drawn)[-1] < 194 - 6.6), (True, True))
    drawn, _ = filled("comb", simple([f"/T (a) {comb} /MK << /BC [0] >> /BS << /W 2 /S /U >>"]), "--set", "a=5")
    check("an underlined one has no cells to see", len(re.findall(r" m ", drawn)), 1)
    kids = [f"<< /Type /Annot /Subtype /Widget /P 3 0 R /F 4 /Parent 6 0 R /Rect [20 {y} 220 {y + 20}] {side} >>".encode() for y, side in ((100, ""), (130, "/Q 2"))]
    drawn, _ = filled("sides", simple(["/T (a) /FT /Tx /Kids [7 0 R 8 0 R]"], more=kids), "--set", "a=5")
    x = [float(v) for v in re.findall(r"([\d.]+) [\d.]+ Td \(5\) Tj", drawn)]
    check("each place has a side of its own", (len(x), min(x, default=99) < 5, max(x, default=0) > 185), (2, True, True))
    drawn, _ = filled("bevel", simple(["/T (a) /FT /Tx /Rect [20 100 220 120] /MK << /BC [0] /BG [0.8] >> /BS << /W 1 /S /B >>"]), "--set", "a=5")
    check("a bevelled border has a light and a dark side", (" 1 g" in " " + drawn, drawn.count(" f ") >= 3), (True, True))


def groups() -> None:
    """What is no choice of a group is refused; the words that leave it empty are few."""
    boxes = "[<< /Type /Annot /Subtype /Widget /P 3 0 R /F 4 /Parent 6 0 R /Rect [20 100 30 110] /AS /Off /AP << /N << /1 5 0 R >> >> >> << /Type /Annot /Subtype /Widget /P 3 0 R /F 4 /Parent 6 0 R /Rect [40 100 50 110] /AS /2 /AP << /N << /2 5 0 R >> >> >>]"
    data = simple([f"/T (married) /FT /Btn /Ff 32768 /V /2 /Kids {boxes}"])
    for value in ("No", "no", "false", "3", "true", "yes", "none", " "):
        _, err = filled("group", data, "--set", f"married={value}", status=2)
        check(f"a group does not take {value!r}", 'takes one of "1", "2", "Off", not ' in err, True)
    (WORK / "no.json").write_text('{"married": false}')
    _, err = filled("group", data, "--fill", str(WORK / "no.json"), status=2)
    check("a group does not take false", 'takes one of "1", "2", "Off"' in err, True)
    two = make().replace(b"/On 18 0 R /Off", b"/A 18 0 R /B 18 0 R /Off", 1)
    _, err = filled("group", two, "--set", "agree=no", status=2)
    check("nor does a check box with two choices", 'takes one of "A", "B", "Off"' in err, True)
    for value, want in (("no", "Off"), ("OFF", "Off"), ("yes", "On"), ("", "Off")):
        filled("single", make(), "--set", f"agree={value}")
        check(f"one check box takes {value!r}", listed(WORK / "single-out.pdf").get("agree", {}).get("value"), want)


def flattened() -> None:
    """What is on the page already stays, whatever it is called; buttons are controls, not content."""
    text = "/FT /Tx /Rect [20 {} 220 {}]"
    first, _ = filled("round1", simple(["/T (a) " + text.format(100, 120)]), "--set", "a=FIRST", "--flatten")
    page = (WORK / "round1-out.pdf").read_bytes()
    check("the first round", "(FIRST) Tj" in first, True)
    names = "/Resources << /XObject << /PbF0 7 0 R /PbF1 7 0 R /PbF10 7 0 R >> >>"
    old = stream(b"BT /F 9 Tf (OLD) Tj ET", b"/Type /XObject /Subtype /Form /BBox [0 0 99 20] /Resources << /Font << /F 5 0 R >> >> ")
    drawn, _ = filled("round2", simple(["/T (a) " + text.format(100, 120)], page=names, content=b"/PbF0 Do /PbF10 Do", more=[old]), "--set", "a=NEW", "--flatten")
    used = re.findall(r"/(PbF\d+) Do", drawn)
    check("old drawings and new ones", ("(OLD) Tj" in drawn, "(NEW) Tj" in drawn, len(used), len(set(used))), (True, True, 3, 3))
    check("a name for each", sorted(set(re.findall(r"/(PbF\d+) \d+ 0 R", (WORK / "round2-out.pdf").read_bytes().decode("latin-1") + drawn))), ["PbF0", "PbF1", "PbF10", "PbF11"])
    empty = simple(["/T (a) " + text.format(100, 120)]).replace(stream(b""), stream(zlib.compress(b""), b"/Filter /FlateDecode "))
    filled("blank", empty, "--set", "a=x", "--flatten")
    data = (WORK / "blank-out.pdf").read_bytes()
    parts = re.search(r"/Contents\s*\[([^\]]*)\]", data.decode("latin-1") + content_of(WORK / "blank-out.pdf"))
    check("no empty part among the content", parts and parts[1].count("R"), 2)
    look = "/FT /Btn /Ff 65536 /Rect [20 {0} 80 {1}] /AP << /N 9 0 R >>"
    show = stream(b"0 0 60 20 re f", b"/Type /XObject /Subtype /Form /BBox [0 0 60 20] ")
    kinds = ["/T (print) /A << /S /Named /N /Print >> " + look.format(100, 120), "/T (screen) " + look.format(130, 150), "/T (logo) /MK << /I 9 0 R >> /A << /S /JavaScript /JS (x) >> " + look.format(160, 180)]
    data = simple(kinds, more=[show]).replace(b"/F 4 /T (screen)", b"/F 0 /T (screen)")
    drawn, err = filled("buttons", data, "--flatten")
    check("buttons on the page", (len(re.findall(r"/PbF\d+ Do", drawn)), "2 buttons" in err), (1, True))


def needed() -> None:
    fields = [f"/T ({n}) /FT /Tx /Ff {bits} /Rect [20 {y} 220 {y + 20}] {v}" for n, bits, y, v in (("a", 2, 100, ""), ("b", 2, 130, "/V (x)"), ("c", 0, 160, ""), ("d", 3, 190, ""), ("e", 2, 220, ""))]
    _, err = filled("needed", simple(fields), "--set", "a=1")
    check("a required field that is empty", "required" in err and '"e"' in err and not any(f'"{n}"' in err for n in "abcd"), True)
    _, err = filled("needed", simple(fields), "--set", "b=", "--set", "a=1", "--set", "e=1")
    check("one that was emptied", 'required field "b"' in err, True)


def labels() -> None:
    """Words belong to the field that they are nearest to; a guess is called one, and what is not clear is left out."""
    box = "/FT /Tx /Rect [{} {} {} {}]"
    fields = [
        "/T (home) " + box.format(20, 700, 250, 720), "/T (income) " + box.format(300, 700, 500, 720), "/T (left) " + box.format(120, 650, 300, 665),
        "/T (date) " + box.format(20, 600, 120, 620), "/T (alone) " + box.format(400, 300, 500, 320), "/T (told) /TU (By the file) " + box.format(120, 550, 300, 565),
        "/T (sex) /FT /Btn /Ff 32768 /Kids [13 0 R 14 0 R]",
    ]
    fields[-1] = fields[-1].replace("13 0 R 14 0 R", f"{6 + len(fields)} 0 R {7 + len(fields)} 0 R")
    kids = [f"<< /Type /Annot /Subtype /Widget /P 3 0 R /F 4 /Parent 12 0 R /Rect [{x} 500 {x + 10} 510] /AP << /N << /{n} 5 0 R >> >> >>".encode() for n, x in ((1, 40), (2, 120))]
    words = [(20, 724, "9. Business address"), (300, 724, "10. Gross income"), (60, 653, "Your name"), (20, 624, "\\(dd/mm/yyyy\\)"), (60, 553, "Other words"), (20, 520, "4. Sex of the child"), (54, 501, "Boy"), (134, 501, "Girl")]
    text = b"BT /Helv 10 Tf " + b" ".join(f"1 0 0 1 {x} {y} Tm ({t}) Tj".encode() for x, y, t in words) + b" ET"
    path = WORK / "labels.pdf"
    path.write_bytes(simple(fields, page="/Resources << /Font << /Helv 5 0 R >> >>", content=text, more=kids).replace(b"/Annots [", b"/Annots [13 0 R 14 0 R "))
    f = listed(path)
    check("labels", {n: x["label"] for n, x in f.items()}, {"home": "9. Business address", "income": "10. Gross income", "left": "Your name", "date": None, "alone": None, "told": "By the file", "sex": "4. Sex of the child"})
    check("guesses", [n for n, x in f.items() if x.get("label_guessed")], ["home", "income", "left", "sex"])
    check("the words of each button", [x.get("words") for x in f["sex"]["places"]], ["Boy", "Girl"])


def fonts() -> None:
    """A TrueType font made here, with and without its optional tables, and what is none."""
    import struct
    def font(extra: list[str] = [], **change: bytes) -> bytes:
        square = struct.pack(">hhhhh", 1, 0, 0, 500, 700) + struct.pack(">HH", 3, 0) + bytes([1, 1, 1, 1]) + struct.pack(">hhhh", 0, 500, 0, -500) + struct.pack(">hhhh", 0, 0, 700, 0)
        square += b"\0" * (-len(square) % 4)
        cmap = struct.pack(">HHHHI", 0, 1, 3, 1, 12) + struct.pack(">HHHHHHH", 4, 32, 0, 4, 4, 1, 0) + struct.pack(">HH", 0x141, 0xffff) + b"\0\0" + struct.pack(">HH", 0x141, 0xffff) + struct.pack(">HH", (1 - 0x141) & 0xffff, 1) + struct.pack(">HH", 0, 0)
        tables = {
            "cmap": cmap, "glyf": square, "head": struct.pack(">IIIIHHQQhhhhHHhhh", 0x10000, 0, 0, 0x5F0F3CF5, 0, 1000, 0, 0, 0, 0, 500, 700, 0, 8, 2, 1, 0),
            "hhea": struct.pack(">IhhhHhhhhhhhhhhhH", 0x10000, 800, -200, 0, 600, 0, 0, 500, 1, 0, 0, 0, 0, 0, 0, 0, 2), "hmtx": struct.pack(">HhHh", 600, 0, 600, 0),
            "loca": struct.pack(">III", 0, 0, len(square)), "maxp": struct.pack(">IH", 0x10000, 2) + b"\0" * 26, **{n: b"\0\0\0\0" for n in extra}, **change}
        names, at, head, body = sorted(tables), 12 + 16 * len(tables), b"", b""
        for n in names:
            d = tables[n]
            head += n.encode() + struct.pack(">III", 0, at + len(body), len(d))
            body += d + b"\0" * (-len(d) % 4)
        return struct.pack(">IHHHH", 0x10000, len(names), 0, 0, 0) + head + body
    data = simple(["/T (a) /FT /Tx /Rect [20 100 220 120]"])
    path = WORK / "own.ttf"
    for extra in ([], ["prep"], ["cvt ", "fpgm", "prep"]):
        path.write_bytes(font(extra))
        filled("font", data, "--set", "a=\u0141", "--font", str(path))
        check(f"a font with {extra}", listed(WORK / "font-out.pdf").get("a", {}).get("value"), "\u0141")
        packed = [] if not (WORK / "font-out.pdf").exists() else [m for m in content_of(WORK / "font-out.pdf").split("\n") if m.startswith("\0\1\0\0\0")]
        n = 6 + len(extra) + 0
        check("its directory", [ord(c) for c in packed[0][4:12]] if packed else None, [0, n, 0, 64 if n < 8 else 128, 0, 2 if n < 8 else 3, 0, (n - (4 if n < 8 else 8)) * 16])
    sound = font()
    for bad, words in ((b"OTTO" + sound[4:], "PostScript"), (b"ttcf" + sound[4:], "collection"), (b"wOF2" + sound[4:], "web"), (b"", "TrueType"), (b"hello, this is no font", "TrueType"), (sound[:200], "damaged"), (font(maxp=b"\0" * 32), "damaged"), (font(loca=b"\xff" * 12), "damaged")):
        path.write_bytes(bad)
        _, err = filled("font", data, "--set", "a=\u0141", "--font", str(path), status=2)
        check(f"a font that starts with {bad[:4]}", ("own.ttf" in err, words in err), (True, True))
    path.write_bytes(font())
    _, err = filled("font", data, "--set", "a=\U0001e900", "--font", str(path), status=2)
    check("Adlam is written from the right", "letters of its script change with their neighbours" in err, True)
    _, err = filled("font", data, "--set", "a=\u10d0", "--font", str(path), status=2)
    check("Georgian letters stand alone", "--font FILE.ttf" in err, True)


def bounded() -> None:
    """The size of what is drawn is not for a number in the file to decide."""
    import time
    n = 2000
    def run(name: str, data: bytes, *args: str, status: int, most: int) -> None:
        source, out = WORK / "bounded.pdf", WORK / "bounded-out.pdf"
        source.write_bytes(data)
        out.unlink(missing_ok=True)
        started = time.monotonic()
        r = subprocess.run([BIN, "form", str(source), *args, "-o", str(out)], capture_output=True, text=True, timeout=120)
        check(f"{name}: status", (r.returncode, r.stderr if r.returncode != status else ""), (status, ""))
        check(f"{name}: time", time.monotonic() - started < 10, True)
        check(f"{name}: size", (out.stat().st_size if out.exists() else 0) <= most, True)
    cells = "/T (f{}) /FT /Tx /Ff 16777216 /MaxLen {} /MK << /BC [0] >> /Rect [0 0 {} 20]"
    run("very many cells", simple([cells.format(i, 32000, 40000) for i in range(n)]), "--flatten", status=0, most=3_000_000)
    run("a hundred million cells", simple([cells.format(0, 100_000_000, 999_999_999)]), "--set", "f0=1", status=0, most=5000)
    drawn, _ = filled("comb", simple([cells.format(0, 100, 200)]), "--set", "f0=1")
    check("lines too close to be seen", " l " in drawn, False)
    long = stream(zlib.compress(b"word " * 200_000, 9), b"/Filter /FlateDecode ")
    run("one value in many fields", simple([f"/T (f{i}) /FT /Tx /Ff 4096 /V {6 + n} 0 R /Rect [0 0 500 700]" for i in range(n)], more=[long]), "--flatten", status=4, most=0)
    kids = "/Kids [" + " ".join(f"{8 + i} 0 R" for i in range(n)) + "]"
    lined = [b"<< /Type /Annot /Subtype /Widget /F 4 /Parent 6 0 R /MK 7 0 R /Rect [0 0 40000 20] >>"] * n
    run("very many lines in all", simple([f"/T (f) /FT /Tx /Ff 16777216 /MaxLen 1000 {kids}"], more=[b"<< /BC [0] >>", *lined]), "--set", "f=1", status=4, most=0)
    places = [b"<< /Type /Annot /Subtype /Widget /F 4 /Parent 6 0 R /Rect [0 0 100 8000] >>"] * n
    choices = b"[" + b" ".join(b"(option %d)" % i for i in range(20_000)) + b"]"
    run("one list in many places", simple([f"/T (f) /FT /Ch /DA (/Helv 0.01 Tf 0 g) /Opt 7 0 R {kids}"], more=[choices, *places]), "--set", "f=option 7", status=4, most=0)
    fields = " ".join(f"{4 + i} 0 R" for i in range(3000))
    pages = " ".join(f"{3004 + i} 0 R" for i in range(3000))
    shared = [f"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields 3 0 R >> >>", f"<< /Type /Pages /Kids [{pages}] /Count 3000 /MediaBox [0 0 600 800] >>", f"[{fields}]"]
    shared += [f"<< /Type /Annot /Subtype /Widget /F 4 /T (a{i}) /FT /Tx /V (x) /Rect [20 100 90 110] >>" for i in range(3000)] + ["<< /Type /Page /Parent 2 0 R /Annots 3 0 R >>"] * 3000
    run("pages that share their fields", pdf([o.encode() for o in shared]), "--flatten", status=4, most=0)
    def book(pages: int, page: str, shared: list[bytes]) -> bytes:
        """Pages that are all alike, with one field each; `shared` are the objects from 5 on, and 4 is a stream."""
        first = 5 + len(shared)
        field = "<< /Type /Annot /Subtype /Widget /F 4 /T (a{}) /FT /Tx /V (x) /Rect [10 10 90 30] >>"
        return pdf([
            f"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [{' '.join(f'{first + i} 0 R' for i in range(pages))}] >> >>".encode(),
            f"<< /Type /Pages /Kids [{' '.join(f'{first + pages + i} 0 R' for i in range(pages))}] /Count {pages} /MediaBox [0 0 100 100] >>".encode(),
            b"null", stream(b"0 0 1 1 re f", b"/Type /XObject /Subtype /Form /BBox [0 0 1 1] "), *shared,
            *[field.format(i).encode() for i in range(pages)],
            *[f"<< /Type /Page /Parent 2 0 R /Annots [{first + i} 0 R] {page} >>".encode() for i in range(pages)],
        ])
    drawings = b"<< " + b" ".join(b"/X%d 4 0 R" % i for i in range(1000)) + b" >>"
    content = b"[" + b"4 0 R " * 5000 + b"]"
    run("pages that share their drawings", book(8000, "/Resources << /XObject 5 0 R >>", [drawings]), "--flatten", status=4, most=0)
    run("pages that share their resources", book(8000, "/Resources 5 0 R", [b"<< /Font " + drawings + b" >>"]), "--flatten", status=4, most=0)
    run("pages that share their content", book(5000, "/Contents 5 0 R", [content]), "--flatten", status=4, most=0)
    run("a book of pages that share a little", book(1000, "/Contents [4 0 R 4 0 R] /Resources << /XObject << /X 4 0 R >> >>", []), "--flatten", status=0, most=2_000_000)
    # Windows takes 32767 characters in a command line
    run("a long value in one field", simple(["/T (f) /FT /Tx /Ff 4096 /Rect [0 0 500 700]"]), "--set", "f=" + "word " * (6_000 if WINDOWS else 20_000), status=0, most=200_000)


def many() -> None:
    """Large forms take time by their size, not by its square."""
    import time
    n = 20_000
    def timed(name: str, data: bytes, *args: str, status: int = 0, text: str = "") -> str:
        path = WORK / "many.pdf"
        path.write_bytes(data)
        started = time.monotonic()
        r = subprocess.run([BIN, "form", str(path), *args], input=text, capture_output=True, text=True, timeout=120)
        check(f"{name}: status", r.returncode, status)
        check(f"{name}: time", time.monotonic() - started < 10, True)
        return r.stdout
    out = ["-o", str(WORK / "many-out.pdf"), "--force"]
    kids = " ".join(f"{7 + i} 0 R" for i in range(n))
    states = [f"<< /Type /Annot /Subtype /Widget /F 4 /Parent 6 0 R /Rect [20 100 30 110] /AP << /N << /s{i} 5 0 R >> >> >>".encode() for i in range(n)]
    group = simple([f"/T (g) /FT /Btn /Ff 32768 /Kids [{kids}]"], more=states)
    places = json.loads(timed("places of a group", group, "--json"))["fields"][0]["places"]
    check("each place says its choice", (len(places), places[-1]["value"]), (n, f"s{n - 1}"))
    timed("a choice of many", group, "--set", f"g=s{n - 1}", *out)
    fields = simple([f"/T (f{i}) /FT /Tx /Rect [20 100 30 110]" for i in range(n)])
    timed("many fields", fields, "--json")
    timed("many values", fields, "--fill", "-", *out, text=json.dumps({f"f{i}": "v" for i in range(n)}))
    timed("many unknown names", fields, "--fill", "-", *out, text=json.dumps({f"unknown name {i}": "v" for i in range(n)}), status=2)
    timed("one name many times", fields, "--fill", "-", *out, text="{" + ",".join('"f1":"v"' for _ in range(n)) + "}")
    options = " ".join(f"(o{i})" for i in range(n))
    listing = simple([f"/T (l) /FT /Ch /Ff 2097152 /Rect [20 0 220 800] /V [{options}] /Opt [{options}]"])
    timed("many choices", listing, "--json")
    timed("many of many choices", listing, "--fill", "-", *out, text=json.dumps({"l": [f"o{i}" for i in range(n)]}))


def main() -> int:
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    source = WORK / "form.pdf"
    source.write_bytes(make())
    f = listed(source)
    check("names", list(f), ["name", "notes", "code", "fixed", "agree", "bare", "size", "country", "days", "address.city"])
    check("kinds", [x["type"] for x in f.values()], ["text", "text", "text", "text", "checkbox", "checkbox", "radio", "combo", "list", "text"])
    check("title", f["name"]["label"], "Your name")
    check("the words beside a field", f["code"]["label"], "Postal code")
    check("a place", f["name"]["places"], [{"page": 1, "box": [10.0, 10.0, 150.0, 30.0]}])
    check("choices", [f[n]["allowed"] for n in ("agree", "size", "country", "days")], [["On", "Off"], ["small", "large", "Off"], ["es", "no"], ["Mon", "Tue", "Wed"]])
    check("limits", (f["code"]["max_length"], f["fixed"]["read_only"], f["notes"]["multiline"]), (5, True, True))
    check("as a table", "code\ttext\t\t1\tat most 5\t\tPostal code" in call(str(source)).stdout, True)

    values = {"name": "José (1)", "notes": "one\ntwo", "code": 12345, "agree": True, "bare": True, "size": "large", "country": "Norway", "days": ["Mon", "Wed"], "address": {"city": "Bergen"}}
    (WORK / "values.json").write_text(json.dumps(values))
    out = WORK / "filled.pdf"
    r = call(str(source), "--fill", str(WORK / "values.json"), "-o", str(out), "--json")
    check("fields filled", (json.loads(r.stdout)["filled"], json.loads(r.stdout)["notes"]), (9, []))
    f = listed(out)
    check("values read back", {n: x["value"] for n, x in f.items()}, {"name": "José (1)", "notes": "one\ntwo", "code": "12345", "fixed": "as it is", "agree": "On", "bare": "Yes", "size": "large", "country": "no", "days": ["Mon", "Wed"], "address.city": "Bergen"})
    drawn = content_of(out)
    check("what is drawn", [w in drawn for w in ("(Jos\xe9 \\(1\\)) Tj", "(one) Tj", "(two) Tj", "(3) Tj", "(Norway) Tj", "(Bergen) Tj", "0 0 1 rg", "0.9 g", "(8) Tj")], [True] * 9)
    check("the original is as it was", source.read_bytes() == make(), True)
    shown = subprocess.run([BIN, "text", str(out)], capture_output=True, text=True).stdout
    check("other commands read it", [w in shown for w in ("José (1)", "Norway", "Bergen")], [True] * 3)

    # the listing with other values in it is taken as well, and only what differs is written
    listing = json.loads(call(str(out), "--json").stdout)
    next(x for x in listing["fields"] if x["name"] == "name")["value"] = "Ada"
    r = call(str(out), "--fill", "-", "-o", str(WORK / "again.pdf"), "--json", text=json.dumps(listing))
    check("a listing that was changed", json.loads(r.stdout)["filled"], 1)
    r = call(str(out), "--set", "agree=Off", "--set", "name=", "-o", str(WORK / "cleared.pdf"))
    f = listed(WORK / "cleared.pdf")
    check("taken back", (f["agree"]["value"], f["name"]["value"]), ("Off", ""))

    flat = WORK / "flat.pdf"
    call(str(out), "--flatten", "-o", str(flat))
    check("no fields are left", json.loads(call(str(flat), "--json").stdout)["fields"], [])
    data = flat.read_bytes()
    text = subprocess.run([BIN, "text", str(flat)], capture_output=True, text=True).stdout
    check("their values are part of the page", [w in text for w in ("José (1)", "Norway", "Bergen", "as it is")], [True] * 3 + [True])
    check("nothing of the form is left", (b"/Widget" in data, b"AcroForm" in data), (False, False))

    for name, value, words in (
        ("nmae", "x", 'there is no field "nmae"; did you mean "name"?'), ("city", "x", 'did you mean "address.city"?'), ("fixed", "x", '"fixed" is read-only'),
        ("code", "123456", "takes at most 5 characters, not 6"), ("name", "a\nb", "takes one line"), ("size", "huge", 'takes one of "small", "large", "Off", not "huge"'),
        ("country", "fr", 'takes one of "es", "no", not "fr"'), ("name", "Ж", 'have no "Ж" (U+0416)'),
        ("name", "س", "letters of its script change with their neighbours")):
        r = call(str(source), "--set", f"{name}={value}", "-o", str(WORK / "never.pdf"), status=2)
        check(f"{name}={value}", (words in r.stderr, (WORK / "never.pdf").exists()), (True, False))
    r = call(str(source), "--set", "name=x", "-o", str(source), "--force", status=2)
    check("an input is never written to", "is also an input" in r.stderr, True)
    call(str(source), "--set", "name=x", "-o", str(out), status=1)
    call(str(source), "--set", "name=x", status=2)
    call(str(source), "-o", str(WORK / "never.pdf"), status=2)
    r = call(str(source), "--fill", "-", "-o", str(WORK / "never.pdf"), text="{", status=2)
    check("broken JSON", "not valid JSON" in r.stderr, True)

    # what the file says of itself cannot pass for a message
    evil = WORK / "evil.pdf"
    evil.write_bytes(make().replace(b"/T (name)", b"/T (x\\nnext: rm)", 1))
    lines = call(str(evil)).stdout.splitlines()
    check("a line break in a name", (len(lines), any(line.startswith("next:") for line in lines)), (11, False))

    # viewers are asked to draw all fields, and the box that is on has an old drawing: they show the sign 8, not that
    stale = WORK / "stale.pdf"
    stale.write_bytes(make(acro="/NeedAppearances true").replace(b"/T (agree) /AS /Off", b"/T (agree) /V /On /MK << /CA (8) >> /AS /On"))
    call(str(stale), "--set", "name=Ada", "-o", str(WORK / "stale-filled.pdf"))
    drawn = content_of(WORK / "stale-filled.pdf")
    check("a field that was not named keeps its look", ("/NeedAppearances true" in drawn, "0 0 10 10 re f" in drawn, "(8) Tj" in drawn), (True, True, False))
    call(str(stale), "--set", "name=Ada", "--flatten", "-o", str(WORK / "stale-flat.pdf"))
    drawn = content_of(WORK / "stale-flat.pdf")
    check("and on the page it has the sign that viewers show", ("0 0 10 10 re f" in drawn, "(8) Tj" in drawn), (False, True))
    call(str(stale), "--set", "agree=Off", "--flatten", "-o", str(WORK / "stale-off.pdf"))
    drawn = content_of(WORK / "stale-off.pdf")
    check("one that was switched off shows nothing", (len(re.findall(r"/PbF\d+ Do", drawn)) > 5, drawn.count("0 0 10 10 re f")), (True, 0))

    # two options stand for one value, and /I says which is meant
    twice = WORK / "twice.pdf"
    twice.write_bytes(make().replace(b"/T (country) /Opt [[(es) (Spain)] [(no) (Norway)]]", b"/T (country) /V (no) /I [2] /Opt [[(es) (Spain)] [(no) (Norway)] [(no) (Svalbard)]]"))
    call(str(twice), "--flatten", "-o", str(WORK / "twice-flat.pdf"))
    drawn = content_of(WORK / "twice-flat.pdf")
    check("the option that is meant", ("Svalbard" in drawn, "Norway" in drawn), (True, False))

    xfa = WORK / "xfa.pdf"
    xfa.write_bytes(make(acro="/XFA [(template) 4 0 R] /NeedAppearances true"))
    r = call(str(xfa), "--set", "name=Ada", "-o", str(WORK / "no-xfa.pdf"))
    check("XFA is left out and that is said", ("XFA" in r.stderr, b"/XFA" in WORK.joinpath("no-xfa.pdf").read_bytes()), (True, False))

    for part in (combs, groups, flattened, needed, labels, fonts, bounded, many):
        part()
    print("\n".join(failures) or f"form: {checks} checks, all as expected")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
