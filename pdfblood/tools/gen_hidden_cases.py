"""Writes tests/cases/H1-seen.pdf and H2-hidden.pdf (the PDFs are committed): white, unpainted and tiny words.

Each page of the first has a word that can be seen, on one kind of ground: its name says which. Each page of the second has
the word `Paper`, in black, and one that nobody can see.
"""

import pathlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "tests" / "cases"
RESOURCES = b"""<< /Font << /F1 5 0 R /Zd 6 0 R /T3 7 0 R >>
/Shading << /S 8 0 R >> /Pattern << /P 9 0 R /T 10 0 R >> /XObject << /Fm 11 0 R /Im 12 0 R /Off 15 0 R >>
/ExtGState << /Half << /ca 0.5 /CA 0.5 >> /None << /ca 0 /CA 0 >> /Diff << /BM /Difference >> /Thick << /LW 30 >> /Soft << /SMask << /S /Luminosity /G 11 0 R >> >> >> >>"""


def stream(data: bytes, entries: bytes = b"") -> bytes:
    return b"<< /Length %d %s >>\nstream\n%s\nendstream" % (len(data), entries, data)


def word(name: bytes, before: bytes = b"1 g", x: float = 100, y: float = 100, size: float = 12, font: bytes = b"F1") -> bytes:
    return b"q %s BT /%s %g Tf %g %g Td (%s) Tj ET Q\n" % (before, font, size, x, y, name)


SHADING = b"<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 0 200] /Extend [true true] /Function << /FunctionType 2 /Domain [0 1] /C0 [0 0.1 0.3] /C1 [0 0.3 0.1] /N 1 >> >>"
SHARED = {
    5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    6: b"<< /Type /Font /Subtype /Type1 /BaseFont /ZapfDingbats >>",
    # a glyph with a colour of its own, whatever the text is set in
    7: b"<< /Type /Font /Subtype /Type3 /FontBBox [0 0 10 10] /FontMatrix [0.1 0 0 0.1 0 0] /CharProcs << /A 13 0 R /B 13 0 R >> /Encoding << /Differences [65 /A /B] >> /FirstChar 65 /LastChar 66 /Widths [10 10] >>",
    8: SHADING,
    9: b"<< /Type /Pattern /PatternType 2 /Shading %s >>" % SHADING,
    10: stream(b"0 0.2 0.1 rg 0 0 10 10 re f", b"/Type /Pattern /PatternType 1 /PaintType 1 /TilingType 1 /BBox [0 0 10 10] /XStep 10 /YStep 10 /Resources << >>"),
    11: stream(b"q 80 90 100 30 re W n /S sh Q", b"/Type /XObject /Subtype /Form /BBox [0 0 300 200] /Resources << /Shading << /S 8 0 R >> >>"),
    12: stream(b"\x20", b"/Type /XObject /Subtype /Image /Width 1 /Height 1 /BitsPerComponent 8 /ColorSpace /DeviceGray"),
    13: stream(b"10 0 d0 1 0 0 rg 0 0 8 8 re f"),
    14: stream(b"0 0.2 0.1 rg 0 0 100 30 re f", b"/Type /XObject /Subtype /Form /BBox [0 0 100 30]"),
    15: stream(b"0 0 300 200 re f", b"/Type /XObject /Subtype /Form /BBox [0 0 300 200] /OC 16 0 R"),
    16: b"<< /Type /OCG /Name (off) >>",
}
HATCH = b"0 G 0.8 w " + b"".join(b"80 %g m 180 %g l " % (90 + k, 90 + k) for k in range(30)) + b"S\n"
DISC = b"q 0 g 105 104 m 105 88 129 88 129 104 c 129 120 105 120 105 104 c f Q\n"

SEEN = [
    (b"Fill", b"0 0.2 0.1 rg 80 90 100 30 re f\n"),
    (b"Shading", b"q 80 90 100 30 re W n /S sh Q\n"),
    (b"Stroke", b"0 0.2 0.1 RG 40 w 60 104 m 200 104 l S\n"),
    (b"Slanted", b"0 0.2 0.1 RG 60 w 60 60 m 200 160 l S\n"),
    (b"Thick", b"q /Thick gs 0 G 60 104 m 200 104 l S Q\n"),
    (b"Hatch", HATCH),
    (b"Pattern", b"/Pattern cs /P scn 80 90 100 30 re f\n"),
    (b"Tiling", b"/Pattern cs /T scn 80 90 100 30 re f\n"),
    (b"Form", b"/Fm Do\n"),
    (b"Picture", b"q 100 0 0 30 80 90 cm /Im Do Q\n"),
    (b"Half", b"q /Half gs 0 g 80 90 100 30 re f Q\n"),
    (b"Softly", b"q /Soft gs 0 g 80 90 100 30 re f Q\n"),
    # curves that end at the edge of the word and reach over it
    (b"In", DISC),
    (b"Later", b"", b"0 0.2 0.1 rg 80 90 100 30 re f\n" + word(b"Later")),
    # over the first letters only
    (b"Partly", b"0 g 80 90 40 30 re f\n"),
    # white letters with an outline that is drawn, and letters drawn in white
    (b"Outlined", b"", word(b"Outlined") + b"0 0 1 RG 0.4 w " + b"".join(b"%g 99.5 m %g 108 l %g 108 %g 104 %g 99.5 c S " % tuple(5.6 * k + x for x in (100, 101, 103, 104.5, 105)) for k in range(8))),
    (b"Whitened", b"0 0.2 0.1 rg 80 90 100 30 re f\n", word(b"Whitened", b"3 Tr") + b"1 g " + b"".join(b"%g 99.5 m %g 108 l %g 108 %g 104 %g 99.5 c f " % tuple(5.6 * k + x for x in (100, 101, 103, 104.5, 105)) for k in range(8))),
    (b"Digit", word(b"n", b"0 0.2 0.1 rg", 96, 92, 60, b"Zd")),
    (b"Letterform", word(b"A", b"1 g", 96, 92, 10, b"T3")),
    # the difference to white paint is black
    (b"Inverted", b"1 g 80 90 100 30 re f\n", word(b"Inverted", b"/Diff gs 1 g")),
    # letters that make a hole for what is painted next
    (b"Clipped", b"", b"q BT /F1 12 Tf 7 Tr 100 100 Td (Clipped) Tj ET /S sh Q\n"),
    (b"Scanned", b"q 100 0 0 30 80 90 cm /Im Do Q\n", word(b"Scanned", b"3 Tr")),
    # all of a page made small
    (b"Mini", word(b"text of a small poster", b"0 g", 100, 120, 1.6), word(b"Mini", b"0 g", 100, 100, 0.9)),
    (b"Note", b""),
]
HIDDEN = [
    (b"White", b"", word(b"White")),
    (b"Framed", b"0 G 1 w 60 60 200 90 re S 60 95 m 260 95 l S 60 115 m 260 115 l S\n", word(b"Framed")),
    (b"Panel", b"1 g 80 90 100 30 re f\n", word(b"Panel")),
    # a thin line across the page does not make the paper dark
    (b"Crossed", b"0 G 0.5 w 0 0 m 300 200 l S\n", word(b"Crossed", b"1 g", 40, 150)),
    (b"Unpainted", b"", word(b"Unpainted", b"3 Tr")),
    (b"Transparent", b"", word(b"Transparent", b"/None gs 0 g")),
    # nothing is painted through the letters
    (b"Hole", b"", b"q BT /F1 12 Tf 7 Tr 100 100 Td (Hole) Tj ET Q\n"),
    (b"Tiny", b"", word(b"Tiny", b"0 g", 100, 100, 0.5)),
    # behind letters of its own size
    (b"Under", b"", word(b"Under") + word(b"Paper", b"0 g", 101, 101)),
    (b"Clearfill", b"q /None gs 0 g 80 90 100 30 re f Q\n", word(b"Clearfill")),
    # what would be behind it is on a layer that is off
    (b"Offlayer", b"/Off Do\n", word(b"Offlayer")),
    # a gradient elsewhere on the page
    (b"Aside", b"q 80 20 100 30 re W n /S sh Q\n", word(b"Aside")),
]


def write(name: str, pages: list[tuple[bytes, bytes]]) -> None:
    objects = dict(SHARED)
    kids = []
    for n, (content, more) in enumerate(pages):
        at = 20 + 2 * n
        objects[at] = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents %d 0 R /Resources %s %s >>" % (at + 1, RESOURCES, more)
        objects[at + 1] = stream(content)
        kids.append(b"%d 0 R" % at)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R /OCProperties << /OCGs [16 0 R] /D << /OFF [16 0 R] >> >> >>"
    objects[2] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(kids))
    out = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"
    offsets = {}
    for number in sorted(objects):
        offsets[number] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, objects[number])
    size = max(objects) + 1
    table = b"".join(b"%010d 00000 n \n" % offsets[n] if n in offsets else b"0000000000 65535 f \n" for n in range(1, size))
    out += b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, table, size, len(out))
    (OUT / f"{name}.pdf").write_bytes(out)


def main() -> None:
    seen = []
    for name, ground, *rest in SEEN:
        # the ground of the last comes from an annotation
        note = b"/Annots [<< /Type /Annot /Subtype /Stamp /Rect [80 90 180 120] /AP << /N 14 0 R >> >>]" if name == b"Note" else b""
        seen.append((ground + (rest[0] if rest else word(name)), note))
    write("H1-seen", seen)
    write("H2-hidden", [(word(b"Paper", b"0 g", 40, 170 if name != b"Crossed" else 20) + ground + text, b"") for name, ground, text in HIDDEN])


if __name__ == "__main__":
    main()
