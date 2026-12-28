"""Writes tests/pictures/*.pdf: pictures in every codec that `inspect --look` reads, each beside the samples it must give.

  gen_decoder_cases.py --openjpeg DIR      DIR holds opj_compress and opj_decompress (needs Pillow and numpy)
  gen_decoder_cases.py --check PYTHON      renders every picture with pdfium (PYTHON has pypdfium2) and compares

A picture object carries its own answer: /Known is a stream of grey samples, /KnownWidth their width, /Least the width
that is asked for, /Mean the most that the samples may be off on average, in hundredths, and /Most the most for one.
The answers do not come from pdfblood: of a lossless codec they are the picture that went in, of the others what
libjpeg-turbo and OpenJPEG make of the file. `src/decoder_tests.blood` compares.
"""

import argparse
import base64
import io
import pathlib
import subprocess
import sys
import tempfile
import zlib

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from gen_picture_cases import STATES, ArithmeticWriter, encoded  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent.parent / "tests" / "pictures"
Grey = np.ndarray


# ---- The pictures ----

def photograph(width: int = 120, height: int = 88) -> Grey:
    """Slopes, waves, a hard edge, some noise and a word: something in every frequency."""
    y, x = np.mgrid[0:height, 0:width]
    g = 128 + 70 * np.sin(x / 17) * np.cos(y / 11) + (x - width / 2) * 0.5
    g[height // 2 : height // 2 + 14, width // 4 : width // 2] = 20
    g += np.random.default_rng(7).normal(0, 6, g.shape)
    im = Image.fromarray(g.clip(0, 255).astype(np.uint8))
    ImageDraw.Draw(im).text((8, 8), "Quality", fill=250, font=ImageFont.load_default(size=20))
    return np.array(im)


def bilevel(width: int = 120, height: int = 72) -> Grey:
    """0 and 255: writing, a dithered slope, rows that repeat and rows without anything."""
    im = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(im)
    draw.text((3, 0), "Fax 1234 & more", fill=0, font=ImageFont.load_default(size=14))
    draw.rectangle((5, 24, width - 9, 33), fill=0)
    draw.line((0, 36, width - 1, 47), fill=0, width=2)
    g = np.array(im)
    slope = np.tile(np.linspace(0, 255, width), (14, 1)).astype(np.uint8)
    g[52:66] = np.array(Image.fromarray(slope).convert("1").convert("L"))
    return np.where(g < 128, 0, 255).astype(np.uint8)


# ---- The files ----

class File:
    def __init__(self, name: str) -> None:
        self.name, self.objects, self.pages = name, [], []

    def add(self, body: bytes) -> int:
        self.objects.append(body)
        return len(self.objects) + 2

    def stream(self, data: bytes, entries: bytes, pack: bool = False) -> int:
        if pack:
            data, entries = zlib.compress(data, 9), entries + b" /Filter /FlateDecode"
        return self.add(b"<< /Length %d %s >>\nstream\n%s\nendstream" % (len(data), entries, data))

    def picture(self, title: str, size: tuple[int, int], data: bytes, entries: bytes, known: Grey, least: int = 0, mean: float = 0, most: int = 0, rendered: bool = True) -> None:
        """`rendered` is false where a viewer rightly shows something else than the brightness asked for."""
        answer = self.stream(known.astype(np.uint8).tobytes(), b"", True)
        number = self.stream(data, b"/Type /XObject /Subtype /Image /Width %d /Height %d %s /Title (%s) /Known %d 0 R /KnownWidth %d /Least %d /Mean %d /Most %d%s"
                             % (*size, entries, title.encode(), answer, known.shape[1], least or size[0], round(mean * 100), most, b"" if rendered else b" /Apart true"))
        content = self.stream(b"%d 0 0 %d 0 0 cm /I Do" % size, b"")
        self.pages.append(self.add(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R /Resources << /XObject << /I %d 0 R >> >> >>" % (*size, content, number)))

    def write(self) -> None:
        body = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(self.pages), b" ".join(b"%d 0 R" % p for p in self.pages)), *self.objects]
        out, offsets = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n", []
        for number, item in enumerate(body, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n%s\nendobj\n" % (number, item)
        table = b"".join(b"%010d 00000 n \n" % o for o in offsets)
        out += b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(body) + 1, table, len(body) + 1, len(out))
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{self.name}.pdf").write_bytes(out)
        print(f"{self.name}: {len(self.pages)} pictures, {len(out)} bytes")


# ---- JPEG, by libjpeg-turbo ----

DCT = b"/BitsPerComponent 8 /Filter /DCTDecode /ColorSpace "


def light(data: bytes) -> Grey:
    """The brightness as libjpeg-turbo decodes it, without a way through RGB."""
    im = Image.open(io.BytesIO(data))
    im.draft("L", im.size)
    return np.array(im.convert("L"))


def cosines(n: int) -> Grey:
    """The rows are the waves of a transform of `n` samples, of length one."""
    k, x = np.mgrid[0:n, 0:n]
    return np.cos((2 * x + 1) * k * np.pi / (2 * n)) * np.sqrt(np.where(k == 0, 1, 2) / n)


def smaller(g: Grey, n: int) -> Grey:
    """`n` samples for every 8, from the coarsest waves of each block. The sides of `g` are whole blocks."""
    out = np.zeros((g.shape[0] // 8 * n, g.shape[1] // 8 * n))
    for y in range(0, g.shape[0] // 8):
        for x in range(0, g.shape[1] // 8):
            waves = cosines(8) @ (g[y * 8 : y * 8 + 8, x * 8 : x * 8 + 8] - 128.0) @ cosines(8).T
            out[y * n : y * n + n, x * n : x * n + n] = cosines(n).T @ (waves[:n, :n] * n / 8) @ cosines(n) + 128
    return out.round().clip(0, 255)


def first_passes(data: bytes) -> bytes:
    """A progressive file without the scans that only make its coefficients finer."""
    out, at = data[:2], 2
    while data[at + 1] != 0xD9:
        end = at + 2 + int.from_bytes(data[at + 2 : at + 4], "big")
        scan = data[at + 1] == 0xDA
        finer = scan and data[end - 1] >> 4 != 0
        while scan and (data[end] != 0xFF or data[end + 1] == 0 or 0xD0 <= data[end + 1] <= 0xD7):
            end += 1
        out += b"" if finer else data[at:end]
        at = end
    return out + data[at:]


def jpeg() -> None:
    file = File("jpeg")
    grey = photograph()
    g = Image.fromarray(grey)
    colour = Image.merge("RGB", (g, Image.fromarray(np.roll(grey, 9, 1)), Image.fromarray(255 - grey // 2)))
    size = g.size

    def one(title: str, im: Image.Image, space: bytes, mean: float = 0.4, most: int = 3, least: int = 0, **options: object) -> bytes:
        data = encoded(im, "JPEG", **options)
        known = light(first_passes(data) if options.get("progressive") else data)
        if least:
            known = smaller(known, least * 8 // size[0])
        file.picture(title, size, data, DCT + space, known, least, mean, most, rendered=im.mode == "L" and not least and not options.get("progressive"))
        return data

    one("grey", g, b"/DeviceGray", quality=85)
    one("grey, own Huffman tables", g, b"/DeviceGray", quality=97, optimize=True)
    one("grey, restarts", g, b"/DeviceGray", quality=60, restart_marker_blocks=5)
    one("colour 4:4:4", colour, b"/DeviceRGB", quality=80, subsampling=0)
    one("colour 4:2:2", colour, b"/DeviceRGB", quality=80, subsampling=1)
    one("colour 4:2:0, restarts", colour, b"/DeviceRGB", quality=80, subsampling=2, restart_marker_rows=1)
    # only first passes are read of a progressive file, which lack the last bits of each coefficient
    one("progressive grey", g, b"/DeviceGray", mean=1.5, most=12, quality=92, progressive=True)
    one("progressive colour, restarts", colour, b"/DeviceRGB", mean=1.6, most=12, quality=92, progressive=True, restart_marker_blocks=7)
    # smaller sizes leave out the finer waves
    one("grey at a half", g, b"/DeviceGray", least=60, quality=90)
    one("grey at a quarter", g, b"/DeviceGray", least=30, quality=90)
    one("grey at an eighth", g, b"/DeviceGray", least=15, quality=90)

    # RGB kept as it is: the green stands for the brightness
    data = encoded(colour, "JPEG", quality=95, keep_rgb=True, subsampling=0)
    green = np.array(Image.open(io.BytesIO(data)))[:, :, 1]
    file.picture("RGB without a transform", size, data, DCT + b"/DeviceRGB", green, mean=0.4, most=3, rendered=False)

    # viewers have colour profiles for inks; the answer is the plain product, of the planes that libjpeg-turbo gives.
    # four inks, all colours alike, so that the brightness is the same by every formula
    key = np.roll(grey, 30, 0) // 3
    inks = Image.merge("CMYK", (*(Image.fromarray(255 - grey),) * 3, Image.fromarray(key)))
    paper = lambda c, k: ((255 - c.astype(int)) * (255 - k.astype(int)) // 255)
    data = encoded(inks, "JPEG", quality=95, subsampling=0)
    c, _, _, k = (np.array(p) for p in Image.open(io.BytesIO(data)).split())
    file.picture("CMYK, stored as light", size, data, DCT + b"/DeviceCMYK /Decode [1 0 1 0 1 0 1 0]", paper(c, k), mean=0.6, most=5, rendered=False)
    # the same planes as YCCK: with the colours neutral, Y is the light they leave, stored turned round by Adobe's way
    planes = Image.merge("CMYK", (Image.fromarray(grey), *(Image.new("L", size, 128),) * 2, Image.fromarray(key)))
    data = encoded(planes, "JPEG", quality=95, subsampling=0)
    at = data.index(b"Adobe") + 11
    assert data[at] == 0
    ycck = data[:at] + b"\2" + data[at + 1 :]
    y, _, _, k = (np.array(p).astype(int) for p in Image.open(io.BytesIO(data)).split())
    file.picture("YCCK, stored as light", size, ycck, DCT + b"/DeviceCMYK /Decode [1 0 1 0 1 0 1 0]", y * (255 - k) // 255, mean=0.8, most=5, rendered=False)

    # one part that is an amount of ink, one turned round, and one that is the number of a colour
    data = encoded(g, "JPEG", quality=90)
    known = light(data)
    tint = b"<< /FunctionType 2 /Domain [0 1] /C0 [1] /C1 [0] /N 1 >>"
    file.picture("Separation", size, data, DCT + b"[/Separation /Black /DeviceGray %s]" % tint, 255 - known, mean=0.4, most=3)
    file.picture("Decode turned round", size, data, DCT + b"/DeviceGray /Decode [1 0]", 255 - known, mean=0.4, most=3)
    flat = Image.fromarray(np.kron(np.arange(24, dtype=np.uint8).reshape(4, 6) * 10, np.ones((8, 8), np.uint8)))
    data = encoded(flat, "JPEG", quality=100)
    palette = bytes((i * 37) % 256 for i in range(256))
    file.picture("palette", flat.size, data, DCT + b"[/Indexed /DeviceGray 255 <%s>]" % palette.hex().encode(), np.frombuffer(palette, np.uint8)[light(data)], least=12)

    # cut off in the middle: the part that is there
    data = encoded(g, "JPEG", quality=85)
    whole = light(data)
    cut = data[: len(data) * 2 // 3]
    file.picture("cut off", size, cut, DCT + b"/DeviceGray", whole[:48], mean=0.4, most=3, rendered=False)
    file.write()


# ---- JPEG 2000, by OpenJPEG ----

def markers(data: bytes, code: int) -> list[int]:
    """Where marker segments of a codestream's header are."""
    at, found = data.index(b"\xff\x4f\xff\x51") + 2, []
    while data[at : at + 2] != b"\xff\x93" and at < len(data) - 4:
        if data[at + 1] == code:
            found.append(at)
        if data[at : at + 2] == b"\xff\x90":
            break
        at += 2 + int.from_bytes(data[at + 2 : at + 4], "big")
    return found


def jpeg2000(tools: pathlib.Path) -> None:
    file = File("jpeg2000")
    grey = photograph(96, 72)
    colour = np.dstack([grey, np.roll(grey, 9, 1), 255 - grey // 2])
    # what each of the two colour transforms takes for the brightness
    lossless = lambda c: (c[:, :, 0].astype(int) + 2 * c[:, :, 1].astype(int) + c[:, :, 2]) // 4
    lossy = lambda c: c @ np.array([0.299, 0.587, 0.114])
    work = pathlib.Path(tempfile.mkdtemp())
    Image.fromarray(grey).save(work / "g.pgm")
    Image.fromarray(colour).save(work / "c.ppm")

    def made(source: str, *options: str) -> bytes:
        subprocess.run([tools / "opj_compress", "-i", work / source, "-o", work / "o.jp2", *options], check=True, capture_output=True)
        return (work / "o.jp2").read_bytes()

    def decoded(data: bytes, levels: int = 0) -> Grey:
        (work / "d.jp2").write_bytes(data)
        subprocess.run([tools / "opj_decompress", "-i", work / "d.jp2", "-o", work / "d.ppm", "-r", str(levels)], check=True, capture_output=True)
        return np.array(Image.open(work / "d.ppm"))

    def one(title: str, *options: str, source: str = "g.pgm", least: int = 0, mean: float = 0.35, most: int = 2, change=None) -> None:
        data = made(source, *options)
        data = change(data) if change else data
        known = decoded(data, {0: 0, 48: 1, 24: 2}[least])
        if source == "c.ppm":
            known = (lossy if "-I" in options else lossless)(known)
        elif not {"-I", "-r"} & {*options} and not {"-d"} & {*options} and not change and not least:
            assert (known == grey).all(), title
        file.picture(title, (known.shape[1] if not least else 96, 72), data, b"/Filter /JPXDecode", known, least, mean, most, rendered=not least and source == "g.pgm")

    one("lossless")
    for order in ("LRCP", "RLCP", "RPCL", "PCRL", "CPRL"):
        one(f"{order}, tiles, precincts, layers", "-p", order, "-t", "50,40", "-c", "[32,32],[16,16]", "-b", "16,16", "-n", "4", "-r", "8,3,1")
        one(f"{order}, colour, precincts", "-p", order, "-c", "[32,32],[16,16]", "-b", "8,8", "-n", "3", source="c.ppm")
    for mode, name in ((1, "bypass"), (2, "contexts begun anew"), (4, "every pass ended"), (8, "stripes on their own"), (32, "marks after passes"), (5, "bypass and every pass ended"), (63, "all of them")):
        one(f"mode {name}", "-M", str(mode), "-b", "32,32")
    one("one resolution", "-n", "1")
    one("tall code blocks", "-b", "4,256")
    # moved, OpenJPEG does not give back what went in, so its answer is taken and not the picture
    one("moved on its grid", "-d", "13,7", "-T", "5,3", "-t", "50,41")
    one("markers of packets", "-SOP", "-EPH", "-t", "60,60")
    one("parts of tiles", "-TP", "R", "-t", "60,60", "-p", "RLCP")
    one("9-7", "-I", "-r", "4", mean=0.7, most=8)
    one("9-7, colour", "-I", "-r", "10", source="c.ppm", mean=1.5, most=12)
    one("one level smaller", "-n", "5", least=48)
    one("two levels smaller, moved on its grid", "-n", "4", "-d", "13,7", least=24)

    # sixteen bits have more than 36 passes
    Image.fromarray((grey.astype(np.uint16) * 257) ^ np.random.default_rng(5).integers(0, 255, grey.shape, dtype=np.uint16)).save(work / "w.pgm")
    data = made("w.pgm")
    file.picture("sixteen bits", (96, 72), data, b"/Filter /JPXDecode", grey, 0, 0.6, 1)

    def derived(data: bytes) -> bytes:
        # one step size told, the others follow from it (T.800 E.1.1.2, equation E-5)
        (at,) = markers(data, 0x5C)
        length = int.from_bytes(data[at + 2 : at + 4], "big")
        assert data[at + 4] & 31 == 2
        steps = [int.from_bytes(data[i : i + 2], "big") for i in range(at + 5, at + 2 + length, 2)]
        most = max((s >> 11) + (0 if i == 0 else (i - 1) // 3) for i, s in enumerate(steps))
        first = (min(most, 31) << 11) | (steps[0] & 2047)
        return data[:at] + b"\xff\x5c\x00\x05" + bytes([data[at + 4] & 0xE0 | 1]) + first.to_bytes(2, "big") + data[at + 2 + length :]

    # the rest of the file keeps the number of bit planes, so the samples come out fainter: OpenJPEG says how much
    one("9-7, steps told once", "-I", "-r", "3", "-n", "4", change=derived, mean=0.8, most=5)
    file.write()


# ---- Fax, by libtiff ----

def filtered(g: Grey) -> bytes:
    """Rows of PNG in each of its five filters in turn (PNG specification, 9.2)."""
    out, above = b"", [0] * g.shape[1]
    for y, row in enumerate(g.tolist()):
        kind, line = y % 5, []
        for x, v in enumerate(row):
            a, b, c = row[x - 1] if x else 0, above[x], above[x - 1] if x else 0
            nearest = min((a, b, c), key=lambda s: abs(a + b - c - s))
            line.append((v - (0, a, b, (a + b) // 2, nearest)[kind]) % 256)
        out += bytes([kind, *line])
        above = row
    return zlib.compress(out)


def png_rows(im: Image.Image) -> bytes:
    """The compressed rows of a PNG file."""
    data, at, out = encoded(im, "PNG"), 8, b""
    while at < len(data):
        length = int.from_bytes(data[at : at + 4], "big")
        out += data[at + 8 : at + 8 + length] if data[at + 4 : at + 8] == b"IDAT" else b""
        at += 12 + length
    return out


def tiff(g: Grey | Image.Image, compression: str, options: int = 0, predictor: int = 1) -> tuple[bytes, int]:
    """The data of a file of one strip, and which of its samples is black: 0 for the ones, 1 for the zeros."""
    page = Image.fromarray(g) if isinstance(g, np.ndarray) else g
    info = {278: page.height}
    if compression == "group3":
        info[292] = options
    if predictor > 1:
        info[317] = predictor
    if compression != "tiff_lzw":
        page = page.convert("1", dither=Image.Dither.NONE)
    raw = encoded(page, "TIFF", compression=compression, tiffinfo=info)
    im = Image.open(io.BytesIO(raw))
    start, length = im.tag_v2[273][0], im.tag_v2[279][0]
    return raw[start : start + length], im.tag_v2[262]


def fax() -> None:
    file = File("fax")
    g = bilevel()
    wide = bilevel(2700, 72)
    wide[70] = 0
    filters = b"/BitsPerComponent 1 /Filter /CCITTFaxDecode /DecodeParms << /Columns %d /K %d %s >> /ColorSpace %s"

    def one(title: str, picture: Grey, coded: tuple[bytes, int], k: int, more: bytes = b"", space: bytes = b"/DeviceGray", known: Grey | None = None, least: int = 0, change=None, mean: float = 0, most: int = 0, rendered: bool = True) -> None:
        data, meaning = coded
        data = change(data) if change else data
        black = b"" if meaning == 0 else b"/BlackIs1 true "
        known = picture if known is None else known
        file.picture(title, picture.shape[::-1], data, filters % (picture.shape[1], k, black + more, space), known, least, mean, most, rendered=rendered and not least)

    one("Group 4", g, tiff(g, "group4"), -1)
    one("Group 4, long runs", wide, tiff(wide, "group4"), -1)
    one("Group 4 at a third", g, tiff(g, "group4"), -1, known=np.array([[int(g[y : y + 3, x : x + 3].mean()) for x in range(0, 120, 3)] for y in range(0, 72, 3)]), least=40, mean=1, most=1)
    one("Group 3, one dimension", g, tiff(g, "group3", 0), 0, b"/EndOfLine true")
    one("Group 3, long runs", wide, tiff(wide, "group3", 0), 0, b"/EndOfLine true")
    one("Group 3, marks end on a byte", g, tiff(g, "group3", 4), 0, b"/EndOfLine true /EncodedByteAlign true")
    one("Group 3, mixed", g, tiff(g, "group3", 1), 4, b"/EndOfLine true")
    one("Group 3, mixed, marks end on a byte", g, tiff(g, "group3", 5), 4, b"/EndOfLine true /EncodedByteAlign true")
    one("rows on bytes without marks", g, tiff(g, "tiff_ccitt"), 0, b"/EncodedByteAlign true")
    one("rows on bytes without marks, long runs", wide, tiff(wide, "tiff_ccitt"), 0, b"/EncodedByteAlign true")

    def rows_on_bytes(picture: Grey) -> tuple[bytes, int]:
        # what the first n rows take, up to the mark that ends the file, says where row n begins
        out, before = "", 0
        for n in range(1, picture.shape[0] + 1):
            data, meaning = tiff(picture[:n], "group4")
            bits = "".join(f"{b:08b}" for b in data)
            end = bits.rindex("000000000001000000000001")
            out += bits[before:end].ljust((end - before + 7) // 8 * 8, "0")
            before = end
        return int(out, 2).to_bytes(len(out) // 8, "big"), meaning

    one("Group 4, rows on bytes", g, rows_on_bytes(g), -1, b"/EncodedByteAlign true")

    # which of the two colours is the light one
    coded = tiff(g, "group4")
    palette = np.where(g == 255, 40, 200)
    one("palette", g, coded, -1, space=b"[/Indexed /DeviceGray 1 <C828>]", known=palette)
    one("palette turned round", g, coded, -1, space=b"[/Indexed /DeviceGray 1 <C828>] /Decode [1 0]", known=np.where(g == 255, 200, 40))
    tint = b"<< /FunctionType 2 /Domain [0 1] /C0 [1] /C1 [0] /N 1 >>"
    one("Separation", g, coded, -1, space=b"[/Separation /Black /DeviceGray %s]" % tint, known=255 - g)
    one("Decode turned round", g, coded, -1, space=b"/DeviceGray /Decode [1 0]", known=255 - g)

    # a row that is damaged from its beginning is all ground, and the ones after the next mark are there
    data, meaning = tiff(g, "group3", 4)
    marks = [i for i in range(len(data) - 1) if data[i] & 15 == 0 and data[i + 1] == 1]
    broken = data[: marks[40] + 2] + b"\0\x90" + data[marks[40] + 4 :]
    one("Group 3, a damaged row", g, (broken, meaning), 0, b"/EndOfLine true", known=np.vstack([g[:40], np.full((1, 120), 0 if meaning else 255), g[41:]]), rendered=False)
    file.write()


# ---- JBIG2 ----

# where the samples lie that a sample is told from (T.88 figures 3 to 6), lowest bit first, with the places of the free ones
PLACES = {
    0: [(-1, 0), (-2, 0), (-3, 0), (-4, 0), "A1", (2, -1), (1, -1), (0, -1), (-1, -1), (-2, -1), "A2", "A3", (1, -2), (0, -2), (-1, -2), "A4"],
    1: [(-1, 0), (-2, 0), (-3, 0), "A1", (2, -1), (1, -1), (0, -1), (-1, -1), (-2, -1), (2, -2), (1, -2), (0, -2), (-1, -2)],
    2: [(-1, 0), (-2, 0), "A1", (1, -1), (0, -1), (-1, -1), (-2, -1), (1, -2), (0, -2), (-1, -2)],
    3: [(-1, 0), (-2, 0), (-3, 0), (-4, 0), "A1", (1, -1), (0, -1), (-1, -1), (-2, -1), (-3, -1)],
}
FREE = {0: [(3, -1), (-3, -1), (2, -2), (-2, -2)], 1: [(3, -1)], 2: [(2, -1)], 3: [(2, -1)]}
# the context that says whether a line repeats the last (figures 8 to 11)
TYPICAL = {0: 0x9B25, 1: 0x0795, 2: 0x00E5, 3: 0x0195}
Bits = list[list[int]]


def bits_of(g: Grey) -> Bits:
    return (g < 128).astype(int).tolist()


def put_region(writer: ArithmeticWriter, px: Bits, template: int, free: list[tuple[int, int]], typical: bool = False) -> None:
    height, width = len(px), len(px[0]) if px else 0
    at = lambda x, y: px[y][x] if 0 <= x < width and y >= 0 else 0
    names = iter(free)
    places = [next(names) if isinstance(p, str) else p for p in PLACES[template]]
    same = 0
    for y in range(height):
        if typical:
            again = int(px[y] == (px[y - 1] if y else [0] * width))
            writer.bit(TYPICAL[template], again ^ same)
            same = again
            if again:
                continue
        for x in range(width):
            writer.bit(sum(at(x + dx, y + dy) << i for i, (dx, dy) in enumerate(places)), px[y][x])


def put_number(writer: ArithmeticWriter, kind: str, value: int | None) -> None:
    """Annex A.2; None is "out of band"."""
    previous = 1

    def put(bit: int) -> None:
        nonlocal previous
        writer.bit((kind, previous), bit)
        previous = previous << 1 | bit if previous < 256 else ((previous << 1 | bit) & 511) | 256

    put(1 if value is None or value < 0 else 0)
    size = abs(value or 0)
    for i, (width, base, end) in enumerate([(2, 0, 4), (4, 4, 20), (6, 20, 84), (8, 84, 340), (12, 340, 4436), (32, 4436, 1 << 32)]):
        if size < end:
            for _ in range(i):
                put(1)
            if i < 5:
                put(0)
            for b in range(width - 1, -1, -1):
                put((size - base) >> b & 1)
            return


def free_bytes(free: list[tuple[int, int]]) -> bytes:
    return b"".join(bytes([dx & 255, dy & 255]) for dx, dy in free)


def segment(number: int, kind: int, body: bytes, refers: list[int] = []) -> bytes:
    return number.to_bytes(4, "big") + bytes([kind, len(refers) << 5, *refers, 1]) + len(body).to_bytes(4, "big") + body


def box(width: int, height: int, x: int = 0, y: int = 0, how: int = 0) -> bytes:
    return b"".join(v.to_bytes(4, "big") for v in (width, height, x, y)) + bytes([how])


def long_number(data: bytes) -> bytes:
    """The same segment with the number of its page in four bytes."""
    refers = data[5] >> 5
    return data[:4] + bytes([data[4] | 64]) + data[5 : 6 + refers] + bytes(3) + data[6 + refers :]


def page_start(width: int, height: int, black: bool = False) -> bytes:
    return segment(1, 48, width.to_bytes(4, "big") + height.to_bytes(4, "big") + bytes(8) + bytes([4 if black else 0]) + b"\0\0")


def region(number: int, px: Bits, template: int = 0, typical: bool = False, free: list[tuple[int, int]] | None = None, x: int = 0, y: int = 0, how: int = 0) -> bytes:
    writer = ArithmeticWriter(STATES)
    free = free or FREE[template]
    put_region(writer, px, template, free, typical)
    return segment(number, 38, box(len(px[0]), len(px), x, y, how) + bytes([template << 1 | (8 if typical else 0)]) + free_bytes(free) + writer.end())


def dictionary(number: int, symbols: list[Bits], template: int = 0, refers: list[int] = [], old: int = 0, shown: list[tuple[int, int]] | None = None) -> bytes:
    """`symbols` by height; `shown` are the runs of (kept back, given on), all new ones by default."""
    writer = ArithmeticWriter(STATES)
    height = 0
    for tall in sorted({len(s) for s in symbols}):
        put_number(writer, "height", tall - height)
        height, width = tall, 0
        for s in (s for s in symbols if len(s) == tall):
            put_number(writer, "width", len(s[0]) - width)
            width = len(s[0])
            put_region(writer, s, template, FREE[template])
        put_number(writer, "width", None)
    runs = shown or [(old, len(symbols))]
    for back, on in runs:
        put_number(writer, "export", back)
        put_number(writer, "export", on)
    given = sum(on for _, on in runs)
    return segment(number, 0, (template << 10).to_bytes(2, "big") + free_bytes(FREE[template]) + given.to_bytes(4, "big") + len(symbols).to_bytes(4, "big") + writer.end(), refers)


def text(number: int, refers: list[int], symbols: list[Bits], placed: list[tuple[int, int, int]], size: tuple[int, int], corner: int = 1, transposed: bool = False, strips: int = 0, offset: int = 0, how: int = 0, black: bool = False) -> bytes:
    """`placed` holds (symbol, left, top); `corner` 0 bottom left, 1 top left, 2 bottom right, 3 top right."""
    writer = ArithmeticWriter(STATES)
    code = max(1, len(symbols) - 1).bit_length() if len(symbols) > 1 else 0
    marks = []
    for name, x, y in placed:
        w, h = len(symbols[name][0]), len(symbols[name])
        across, down = x + (w - 1 if corner >= 2 else 0), y + (h - 1 if corner % 2 == 0 else 0)
        s, t = (down, across) if transposed else (across, down)
        long = h - 1 if transposed else w - 1
        # the place along the line is told before a symbol whose corner is at its far end moves it on
        far = corner % 2 == 0 if transposed else corner >= 2
        marks.append((t >> strips, s - (long if far else 0), t & ((1 << strips) - 1), name, long))
    marks.sort(key=lambda m: (m[0], m[1]))
    put_number(writer, "strip", 0)
    strip = first = along = 0
    opened = None
    for t, s, within, name, long in marks:
        if t != opened:
            if opened is not None:
                put_number(writer, "gap", None)
            put_number(writer, "strip", t - strip)
            put_number(writer, "first", s - first)
            strip = opened = t
            first = s
        else:
            put_number(writer, "gap", s - along - offset)
        if strips:
            put_number(writer, "within", within)
        node = 1
        for b in range(code - 1, -1, -1):
            bit = name >> b & 1
            writer.bit(("name", node), bit)
            node = node << 1 | bit
        along = s + long
    put_number(writer, "gap", None)
    flags = strips << 2 | corner << 4 | int(transposed) << 6 | how << 7 | int(black) << 9 | (offset & 31) << 10
    return segment(number, 6, box(*size) + flags.to_bytes(2, "big") + len(placed).to_bytes(4, "big") + writer.end(), refers)


def jbig2() -> None:
    file = File("jbig2")
    g = bilevel()
    px = bits_of(g)
    height, width = g.shape
    entries = b"/BitsPerComponent 1 /Filter /JBIG2Decode /ColorSpace /DeviceGray"
    grey = lambda bits: np.where(np.array(bits) != 0, 0, 255)
    head = page_start(width, height)

    def one(title: str, data: bytes, known: Bits, more: bytes = entries, answer: Grey | None = None) -> None:
        file.picture(title, (len(known[0]), len(known)), data, more, grey(known) if answer is None else answer)

    for template in range(4):
        one(f"template {template}", head + region(2, px, template), px)
        one(f"template {template}, lines that repeat", head + region(2, px, template, typical=True), px)
    # noise has every context, the one that says that a line repeats too
    noise = np.random.default_rng(11).integers(0, 2, (60, 90))
    noise[20:26] = noise[20]
    for template in range(4):
        one(f"noise, template {template}", page_start(90, 60) + region(2, noise.tolist(), template, typical=True), noise.tolist())
    one("page numbers of four bytes", long_number(head) + long_number(region(2, px)), px)
    one("template 0, free places", head + region(2, px, 0, free=[(-5, -3), (6, -4), (-8, 0), (4, -1)]), px)
    one("template 1, free place", head + region(2, px, 1, free=[(-7, -2)]), px)
    one("template 2, free place", head + region(2, px, 2, True, free=[(5, -6)]), px)
    one("template 3, free place", head + region(2, px, 3, free=[(-6, 0)]), px)
    # the runs called black are the ones of a picture whose 0 is white
    fax_data, meaning = tiff(g, "group4")
    fax_data = fax_data if meaning == 0 else tiff(255 - g, "group4")[0]
    one("coded as fax", head + segment(2, 38, box(width, height) + b"\1" + fax_data), px)

    # regions joined to what is there
    small = [row[10:70] for row in px[0:40]]
    under = [[(x // 6 + y // 5) % 2 for x in range(width)] for y in range(height)]
    for how, name in enumerate(("or", "and", "xor", "equal", "replace")):
        known = [row[:] for row in under]
        for y, row in enumerate(small):
            for x, v in enumerate(row):
                o = known[y + 9][x + 31]
                known[y + 9][x + 31] = [o | v, o & v, o ^ v, 1 - (o ^ v), v][how]
        one(f"joined by {name}", head + region(2, under) + region(3, small, 2, x=31, y=9, how=how), known)
    known = [[1] * width for _ in range(height)]
    for y, row in enumerate(small):
        known[y][: len(row)] = row
    one("a black page", page_start(width, height, True) + region(2, small, 1, how=4), known)

    # symbols, all of different sizes, some over one another
    font = ImageFont.load_default(size=15)
    letters = []
    for c in "agM.lQ,-":
        left, top, right, bottom = font.getbbox(c)
        im = Image.new("L", (int(right - left), int(bottom - top)), 255)
        ImageDraw.Draw(im).text((-left, -top), c, fill=0, font=font)
        letters.append(bits_of(np.array(im)))
    letters.sort(key=len)
    spots = [(i * 3 % len(letters), 2 + i * 9 % 100, 4 + 15 * (i // 11) + i % 3) for i in range(40)]

    def composed(spots: list[tuple[int, int, int]], size: tuple[int, int], how: int = 0, black: bool = False) -> Bits:
        page = [[int(black)] * size[0] for _ in range(size[1])]
        for name, x, y in spots:
            for v, row in enumerate(letters[name]):
                for u, b in enumerate(row):
                    if 0 <= y + v < size[1] and 0 <= x + u < size[0]:
                        o = page[y + v][x + u]
                        page[y + v][x + u] = [o | b, o & b, o ^ b, 1 - (o ^ b)][how]
        return page

    size = (width, height)
    known = composed(spots, size)
    symbols = dictionary(2, letters)
    for corner, name in enumerate(("bottom left", "top left", "bottom right", "top right")):
        for transposed in (False, True):
            one(f"symbols by the {name}{', in columns' if transposed else ''}", head + symbols + text(3, [2], letters, spots, size, corner, transposed, strips=corner), known)
    one("symbols with space told once", head + dictionary(2, letters, 2) + text(3, [2], letters, spots, size, offset=-7), known)
    one("symbols with more space told once", head + dictionary(2, letters, 1) + text(3, [2], letters, spots, size, strips=1, offset=11), known)
    one("symbols joined by xor", head + dictionary(2, letters, 3) + text(3, [2], letters, spots, size, how=2), composed(spots, size, 2))
    one("symbols on black", head + symbols + text(3, [2], letters, spots, size, how=2, black=True), composed(spots, size, 2, True))
    # numbers of every length: small gaps, and gaps of thousands
    broad = (9200, 40)
    far = [(4, 1, 2), (1, 9, 2), (2, 40, 3), (3, 160, 3), (0, 620, 2), (5, 4800, 2), (6, 9190 - 20, 2), (4, 4600, 20), (5, 9000, 22), (0, 0, 38 - len(letters[0]))]
    one("far apart", page_start(*broad) + symbols + text(3, [2], letters, far, broad), composed(far, broad))
    # a dictionary that builds on another one and gives on only some symbols
    first, second = letters[:5], letters[5:]
    chosen = [1, 2, 5, 6, 7]
    again = dictionary(3, second, refers=[2], old=5, shown=[(1, 2), (2, 3)])
    names = {old: new for new, old in enumerate(chosen)}
    some = [(names[n], x, y) for n, x, y in spots if n in names]
    one("symbols of two dictionaries", head + dictionary(2, first) + again + text(4, [3], [letters[i] for i in chosen], some, size), composed([s for s in spots if s[0] in names], size))
    both = text(4, [2, 3], letters, spots, size)
    one("symbols of both dictionaries", head + dictionary(2, first) + dictionary(3, second) + both, known)
    # shared symbols stand in a stream of their own
    shared = file.stream(dictionary(0, letters), b"")
    data = head + text(3, [0], letters, spots, size)
    one("shared symbols", data, known, entries + b" /DecodeParms << /JBIG2Globals %d 0 R >>" % shared)

    data = head + region(2, px)
    one("Decode turned round", data, px, entries + b" /Decode [1 0]", 255 - g)
    one("palette", data, px, entries.replace(b"/DeviceGray", b"[/Indexed /DeviceRGB 1 <1e1e1edcdcdc>]"), np.where(g == 0, 30, 220))
    file.write()


# ---- Samples as they are ----

def raw() -> None:
    file = File("raw")
    g = photograph(40, 30)
    size = (40, 30)
    tint = b"<< /FunctionType 2 /Domain [0 1] /C0 [1] /C1 [0] /N 1 >>"

    def one(title: str, data: bytes, bits: int, space: bytes, known: Grey, rendered: bool = True, most: int = 1, least: int = 0, extra: bytes = b"") -> None:
        file.picture(title, size, data, b"/BitsPerComponent %d /ColorSpace %s %s" % (bits, space, extra), known, least, most, most, rendered=rendered)

    def packed(values: Grey, bits: int) -> bytes:
        rows = np.unpackbits(values.astype(np.uint8)[..., None], axis=2)[:, :, 8 - bits :].reshape(values.shape[0], -1)
        return np.packbits(rows, axis=1).tobytes()

    one("grey", g.tobytes(), 8, b"/DeviceGray", g)
    one("grey turned round", g.tobytes(), 8, b"/DeviceGray", 255 - g, extra=b"/Decode [1 0]")
    one("grey at a quarter", g.tobytes(), 8, b"/DeviceGray", np.array([[g[y : y + 4, x : x + 4].mean() for x in range(0, 40, 4)] for y in range(0, 30, 4)]), rendered=False, least=10, most=2)
    for bits in (1, 2, 4):
        full = 255 // ((1 << bits) - 1)
        one(f"{bits} bits", packed(g >> (8 - bits), bits), bits, b"/DeviceGray", (g >> (8 - bits)) * full)
        palette = bytes((90 + i * 53) % 256 for i in range(1 << bits))
        one(f"palette of {bits} bits", packed(g >> (8 - bits), bits), bits, b"[/Indexed /DeviceGray %d <%s>]" % ((1 << bits) - 1, palette.hex().encode()), np.frombuffer(palette, np.uint8)[g >> (8 - bits)])
    palette = bytes((90 + i * 53) % 256 for i in range(16))
    one("palette turned round", packed(g >> 4, 4), 4, b"[/Indexed /DeviceGray 15 <%s>]" % palette.hex().encode(), np.frombuffer(palette, np.uint8)[15 - (g >> 4)], extra=b"/Decode [15 0]")
    one("16 bits", (g.astype(">u2") * 257).tobytes(), 16, b"/DeviceGray", g)
    one("RGB", np.dstack([g, 255 - g, np.roll(g, 5, 0)]).tobytes(), 8, b"/DeviceRGB", (0.299 * g + 0.587 * (255.0 - g) + 0.114 * np.roll(g, 5, 0)), rendered=False, most=2)
    k = np.roll(g, 7, 1) // 2
    one("CMYK", np.dstack([g, g, g, k]).tobytes(), 8, b"/DeviceCMYK", (255 - g.astype(int)) * (255 - k.astype(int)) / 255, rendered=False, most=2)
    one("Separation", g.tobytes(), 8, b"[/Separation /Black /DeviceGray %s]" % tint, 255 - g)
    one("Separation of 4 bits", packed(g >> 4, 4), 4, b"[/Separation /Black /DeviceGray %s]" % tint, 255 - (g >> 4) * 17)
    # the codecs of streams, with files written by libpng, libtiff and Python
    im = Image.fromarray(g)
    ink = Image.merge("RGB", (im, im, im))
    for name, picture, colours, space in (("grey", im, 1, b"/DeviceGray"), ("RGB", ink, 3, b"/DeviceRGB")):
        file.picture(f"rows of PNG, {name}", size, png_rows(picture), b"/BitsPerComponent 8 /ColorSpace %s /Filter /FlateDecode /DecodeParms << /Predictor 15 /Colors %d /Columns 40 >>" % (space, colours), g, mean=0.5, most=1)
        data, _ = tiff(picture, "tiff_lzw", predictor=2)
        file.picture(f"LZW of TIFF, {name}", size, data, b"/BitsPerComponent 8 /ColorSpace %s /Filter /LZWDecode /DecodeParms << /Predictor 2 /Colors %d /Columns 40 >>" % (space, colours), g, mean=0.5, most=1)
    noise = np.random.default_rng(3).integers(0, 256, (90, 101), dtype=np.uint8)
    # few values, so that the filters meet ties
    file.picture("rows of PNG, every filter", (101, 90), filtered(noise % 5 * 61), b"/BitsPerComponent 8 /ColorSpace /DeviceGray /Filter /FlateDecode /DecodeParms << /Predictor 12 /Columns 101 >>", noise % 5 * 61)
    data, _ = tiff(noise, "tiff_lzw")
    file.picture("LZW with full tables", (101, 90), data, b"/BitsPerComponent 8 /ColorSpace /DeviceGray /Filter /LZWDecode", noise)
    for cut in (1, 2, 3):
        # all but the last bytes, so that the last group is a short one; what is not there is not a row
        whole = noise[:, : 101 - cut]
        file.picture(f"ASCII85, {cut}", (101 - cut, 9), base64.a85encode(whole[:9].tobytes()) + b"~>", b"/BitsPerComponent 8 /ColorSpace /DeviceGray /Filter /ASCII85Decode", whole[:9])
    rows = np.where(g >= 128, 1, 0)
    file.picture("stencil", size, packed(rows, 1), b"/ImageMask true", rows * 255, rendered=False)
    file.write()


# ---- Against pdfium ----

CHECK = """
import sys, re, zlib
import pypdfium2 as pdfium
for path in sys.argv[1:]:
    data = open(path, "rb").read()
    offsets = [int(m[1]) for m in re.finditer(rb"(\\d{10}) 00000 n", data[data.rindex(b"xref\\n0 "):])]
    body = lambda n: data[offsets[n - 1]:]
    pages = [int(n) for n in re.findall(rb"(\\d+) 0 R", re.search(rb"/Kids \\[(.*?)\\]", data)[1])]
    doc = pdfium.PdfDocument(path)
    for i, n in enumerate(pages):
        picture = body(int(re.search(rb"/I (\\d+) 0 R", body(n)[:400])[1]))
        head = picture[:picture.index(b"stream\\n")]
        title = re.search(rb"/Title \\((.*?)\\)", head)[1].decode()
        if b"/Apart true" in head:
            continue
        answer = body(int(re.search(rb"/Known (\\d+) 0 R", head)[1]))
        at = answer.index(b"stream\\n") + 7
        known = zlib.decompressobj().decompress(answer[at:])
        im = doc[i].render(scale=1, may_draw_forms=False).to_pil().convert("L")
        got = im.tobytes()
        off = [abs(a - b) for a, b in zip(got, known)] if len(got) == len(known) else [999]
        mean, limit = sum(off) / len(off), int(re.search(rb"/Mean (\\d+)", head)[1]) / 100
        print("ok " if mean <= limit + 1 else "BAD", path.split("/")[-1], title, "mean %.2f most %d" % (mean, max(off)))
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--openjpeg", type=pathlib.Path)
    parser.add_argument("--check", metavar="PYTHON")
    args = parser.parse_args()
    if args.check:
        subprocess.run([args.check, "-c", CHECK, *map(str, sorted(OUT.glob("*.pdf")))], check=True)
        return
    jpeg()
    fax()
    jbig2()
    raw()
    if args.openjpeg:
        jpeg2000(args.openjpeg.resolve())


if __name__ == "__main__":
    main()
