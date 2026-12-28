"""Writes the picture cases S1 to S12 in tests/cases/ (needs Pillow; the PDFs are committed).

Each is one page. The same few lines of text come as a picture in every codec that `inspect --look`
reads, next to a picture without text, a clean and a noisy text layer, text drawn as shapes, and
text that only an annotation shows.
"""

import io
import pathlib
import random

from PIL import Image, ImageDraw, ImageFont

OUT = pathlib.Path(__file__).resolve().parent.parent / "tests" / "cases"
LINES = ["The minutes of the last meeting", "were read and approved by all of", "the members who were present.", "The treasurer then gave a report", "on the accounts of the past year."]


def pdf(content: bytes, objects: list[bytes], resources: bytes, page: bytes = b"") -> bytes:
    body = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << %s >> %s >>" % (resources, page), stream(content), *objects]
    out = b"%PDF-1.7\n"
    offsets = []
    for number, item in enumerate(body, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, item)
    table = b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(body) + 1, table, len(body) + 1, len(out))


def stream(data: bytes, extra: bytes = b"") -> bytes:
    return b"<< /Length %d %s >>\nstream\n%s\nendstream" % (len(data), extra, data)


def written() -> Image.Image:
    im = Image.new("L", (800, 500), 255)
    draw = ImageDraw.Draw(im)
    for i, line in enumerate(LINES):
        draw.text((40, 40 + 80 * i), line, fill=20, font=ImageFont.load_default(size=36))
    return im


def picture(im: Image.Image, data: bytes, entries: bytes) -> tuple[bytes, bytes]:
    return b"q 500 0 0 312 56 300 cm /I Do Q", stream(data, b"/Type /XObject /Subtype /Image /Width %d /Height %d %s" % (*im.size, entries))


def encoded(im: Image.Image, kind: str, **options: object) -> bytes:
    out = io.BytesIO()
    im.save(out, kind, **options)
    return out.getvalue()


def fax(im: Image.Image) -> bytes:
    file = Image.open(io.BytesIO(encoded(im.convert("1"), "TIFF", compression="group4", tiffinfo={278: im.height})))
    start, length = file.tag_v2[273][0], file.tag_v2[279][0]
    return file.fp.getvalue()[start:start + length] if hasattr(file.fp, "getvalue") else b""


class ArithmeticWriter:
    """The encoder of T.88 annex E, enough for one generic region."""

    def __init__(self, table: list[tuple[int, int, int, int]]) -> None:
        self.table, self.a, self.c, self.count, self.out = table, 0x8000, 0, 12, bytearray([0])
        self.state: dict[int, tuple[int, int]] = {}

    def bit(self, context: int, bit: int) -> None:
        index, likely = self.state.get(context, (0, 0))
        q, after_likely, after_unlikely, turn = self.table[index]
        self.a -= q
        if bit == likely:
            if self.a & 0x8000:
                self.c += q
                return
            if self.a < q:
                self.a = q
            else:
                self.c += q
            self.state[context] = (after_likely, likely)
        else:
            if self.a < q:
                self.c += q
            else:
                self.a = q
            self.state[context] = (after_unlikely, 1 - likely if turn else likely)
        while not self.a & 0x8000:
            self.a <<= 1
            self.c <<= 1
            self.count -= 1
            if self.count == 0:
                self.byte()

    def byte(self) -> None:
        if self.out[-1] != 0xFF and self.c >= 0x8000000:
            self.out[-1] += 1
            self.c &= 0x7FFFFFF
        if self.out[-1] == 0xFF:
            self.out.append(self.c >> 20 & 0xFF)
            self.c &= 0xFFFFF
            self.count = 7
        else:
            self.out.append(self.c >> 19 & 0xFF)
            self.c &= 0x7FFFF
            self.count = 8

    def end(self) -> bytes:
        top = self.c + self.a
        self.c |= 0xFFFF
        if self.c >= top:
            self.c -= 0x8000
        for _ in range(2):
            self.c <<= self.count
            self.byte()
        return bytes(self.out[1:]) + b"\xff\xac"


# T.88 table E.1
STATES = [(0x5601, 1, 1, 1), (0x3401, 2, 6, 0), (0x1801, 3, 9, 0), (0x0AC1, 4, 12, 0), (0x0521, 5, 29, 0), (0x0221, 38, 33, 0), (0x5601, 7, 6, 1), (0x5401, 8, 14, 0),
          (0x4801, 9, 14, 0), (0x3801, 10, 14, 0), (0x3001, 11, 17, 0), (0x2401, 12, 18, 0), (0x1C01, 13, 20, 0), (0x1601, 29, 21, 0), (0x5601, 15, 14, 1), (0x5401, 16, 14, 0),
          (0x5101, 17, 15, 0), (0x4801, 18, 16, 0), (0x3801, 19, 17, 0), (0x3401, 20, 18, 0), (0x3001, 21, 19, 0), (0x2801, 22, 19, 0), (0x2401, 23, 20, 0), (0x2201, 24, 21, 0),
          (0x1C01, 25, 22, 0), (0x1801, 26, 23, 0), (0x1601, 27, 24, 0), (0x1401, 28, 25, 0), (0x1201, 29, 26, 0), (0x1101, 30, 27, 0), (0x0AC1, 31, 28, 0), (0x09C1, 32, 29, 0),
          (0x08A1, 33, 30, 0), (0x0521, 34, 31, 0), (0x0441, 35, 32, 0), (0x02A1, 36, 33, 0), (0x0221, 37, 34, 0), (0x0141, 38, 35, 0), (0x0111, 39, 36, 0), (0x0085, 40, 37, 0),
          (0x0049, 41, 38, 0), (0x0025, 42, 39, 0), (0x0015, 43, 40, 0), (0x0009, 44, 41, 0), (0x0005, 45, 42, 0), (0x0001, 45, 43, 0), (0x5601, 46, 46, 0)]


def jbig2(im: Image.Image) -> bytes:
    width, height = im.size
    px = [[1 if im.getpixel((x, y)) < 128 else 0 for x in range(width)] for y in range(height)]
    at = lambda x, y: px[y][x] if 0 <= x < width and y >= 0 else 0
    places = [(-1, 0), (-2, 0), (-3, 0), (-4, 0), (3, -1), (2, -1), (1, -1), (0, -1), (-1, -1), (-2, -1), (-3, -1), (2, -2), (1, -2), (0, -2), (-1, -2), (-2, -2)]
    writer = ArithmeticWriter(STATES)
    for y in range(height):
        for x in range(width):
            writer.bit(sum(at(x + dx, y + dy) << i for i, (dx, dy) in enumerate(places)), px[y][x])
    size = width.to_bytes(4, "big") + height.to_bytes(4, "big")
    region = size + bytes(8) + b"\0" + b"\0" + bytes([3, 255, 253, 255, 2, 254, 254, 254]) + writer.end()
    head = lambda number, kind, body: number.to_bytes(4, "big") + bytes([kind, 0, 1]) + len(body).to_bytes(4, "big") + body
    return head(0, 48, size + bytes(8) + b"\0\0\0") + head(1, 38, region)


def main() -> None:
    im = written()
    font = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    colour = Image.merge("RGB", (im, im, im))
    pictures = {
        "S1-look-jpeg": (encoded(colour, "JPEG", quality=70), b"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode"),
        "S2-look-progressive": (encoded(im, "JPEG", quality=70, progressive=True), b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /DCTDecode"),
        "S3-look-jpeg2000": (encoded(im, "JPEG2000", quality_mode="rates", quality_layers=[20], irreversible=True), b"/Filter /JPXDecode"),
        "S4-look-fax": (fax(im), b"/ColorSpace /DeviceGray /BitsPerComponent 1 /Filter /CCITTFaxDecode /DecodeParms << /K -1 /Columns 800 /BlackIs1 true >>"),
        "S5-look-jbig2": (jbig2(im), b"/ColorSpace /DeviceGray /BitsPerComponent 1 /Filter /JBIG2Decode"),
    }
    title = b"BT /F1 12 Tf 56 700 Td (A page with a title of its own that is long enough to count as text.) Tj ET\n"
    for name, (data, entries) in pictures.items():
        content, image = picture(im, data, entries)
        (OUT / f"{name}.pdf").write_bytes(pdf(title + content, [font, image], b"/Font << /F1 5 0 R >> /XObject << /I 6 0 R >>"))

    # clouds: a photograph's soft changes, and no writing
    rng = random.Random(4)
    small = Image.new("L", (20, 13))
    small.putdata([rng.randrange(60, 230) for _ in range(20 * 13)])
    clouds = small.resize((800, 500), Image.BICUBIC)
    content, image = picture(clouds, encoded(clouds, "JPEG", quality=70), b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /DCTDecode")
    (OUT / "S6-look-photograph.pdf").write_bytes(pdf(title + content, [font, image], b"/Font << /F1 5 0 R >> /XObject << /I 6 0 R >>"))

    # the picture as a whole page, with a text layer that reads well, and one that is noise
    noise = ["Tl~e m;n'tos 0f lhc 1a5l m^eet", "w?re r~ad d a;n;d 4pp r0v b y", "t h' mc|mb^rs wl~o w re p'es", "T'he fr~as r3r t|-en g ;ve 2", "o^n lh a((o~nts f t'e p s, y"]
    for name, lines in (("S7-layer-usable", LINES), ("S7-layer-poor", noise)):
        layer = b"BT /F1 22 Tf 3 Tr\n" + b"".join(b"1 0 0 1 82 %d Tm (%s) Tj\n" % (567 - 50 * i, line.replace("(", "\\(").encode()) for i, line in enumerate(lines)) + b"ET\n"
        content, image = picture(im, *pictures["S2-look-progressive"])
        (OUT / f"{name}.pdf").write_bytes(pdf(content + b"\n" + layer, [font, image], b"/Font << /F1 5 0 R >> /XObject << /I 6 0 R >>"))

    # letters as filled outlines: an L, a V and an O of straight strokes, in words
    shapes = {"L": "0 0 m 6 0 l 6 1.5 l 2 1.5 l 2 9 l 0 9 l h", "V": "3 0 m 5 0 l 8 9 l 6 9 l 4 3 l 2 9 l 0 9 l h", "O": "2 0 m 5 0 l 7 2 l 7 7 l 5 9 l 2 9 l 0 7 l 0 2 l h"}
    drawn = []
    for row in range(5):
        x = 72.0
        for i in range(36):
            if i % 6 != 5:
                drawn.append(f"q 1 0 0 1 {x} {600 - 20 * row} cm {shapes['LVO'[(i * 7 + row) % 3]]} f Q")
            x += 9
    (OUT / "S8-drawn-text.pdf").write_bytes(pdf("\n".join(drawn).encode(), [], b""))

    # what only an annotation shows
    shown = stream(b"BT /F1 12 Tf 10 40 Td (This remark stands on the page and in no text of it.) Tj ET", b"/Type /XObject /Subtype /Form /BBox [0 0 400 100] /Resources << /Font << /F1 5 0 R >> >>")
    note = b"<< /Type /Annot /Subtype /Stamp /Rect [72 500 472 600] /AP << /N 6 0 R >> >>"
    # small pictures with two lines of writing: one is a logo with its slogan, three are a page cut into clippings
    strip = Image.new("L", (800, 200), 255)
    for i in range(2):
        ImageDraw.Draw(strip).text((20, 20 + 80 * i), LINES[i], fill=20, font=ImageFont.load_default(size=46))
    _, image = picture(strip, encoded(strip, "JPEG", quality=70), b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /DCTDecode")
    for name, count in (("S10-look-logo", 1), ("S11-look-clippings", 3)):
        content = b"".join(b"q 240 0 0 60 56 %d cm /I Do Q\n" % (540 - 80 * i) for i in range(count))
        (OUT / f"{name}.pdf").write_bytes(pdf(title + content, [font, image], b"/Font << /F1 5 0 R >> /XObject << /I 6 0 R >>"))
    # a stencil over the picture: ones hide it, zeros show it
    content, image = picture(im, encoded(im, "JPEG", quality=70), b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /DCTDecode /Mask 7 0 R")
    for name, bits in (("S12-look-hidden", b"\xff"), ("S12-look-shown", b"\0")):
        mask = stream(bits * 8, b"/Type /XObject /Subtype /Image /ImageMask true /Width 8 /Height 8 /BitsPerComponent 1")
        (OUT / f"{name}.pdf").write_bytes(pdf(title + content, [font, image, mask], b"/Font << /F1 5 0 R >> /XObject << /I 6 0 R >>"))
    (OUT / "S9-annotation-text.pdf").write_bytes(pdf(b"", [font, shown, note], b"", b"/Annots [7 0 R]"))


if __name__ == "__main__":
    main()
