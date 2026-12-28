"""Writes the annotation cases N1 to N15 in tests/cases/ (the PDFs are committed).

Each is one page with a line or two of its own and annotations: filled fields, notes, stamps,
states, flags, a matrix, nested forms, fields without an appearance, repeats and damage.
"""

import pathlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "tests" / "cases"
FONT = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
USE = b"/Resources << /Font << /Helv 5 0 R >> >>"


def stream(data: bytes, entries: bytes = b"") -> bytes:
    return b"<< /Length %d %s >>\nstream\n%s\nendstream" % (len(data), entries, data)


class File:
    """Objects 1 to 5 are the catalog, the pages, the page, its content and Helvetica."""

    def __init__(self) -> None:
        self.objects: list[bytes] = []

    def add(self, body: bytes) -> bytes:
        self.objects.append(body)
        return b"%d 0 R" % (5 + len(self.objects))

    def form(self, content: bytes, box: bytes = b"0 0 200 20", entries: bytes = USE) -> bytes:
        return self.add(stream(content, b"/Type /XObject /Subtype /Form /BBox [%s] %s" % (box, entries)))

    def says(self, words: bytes, box: bytes = b"0 0 200 20", entries: bytes = USE) -> bytes:
        return self.form(b"/Tx BMC q BT /Helv 12 Tf 0 g 2 6 Td (%s) Tj ET Q EMC" % words, box, entries)

    def write(self, name: str, content: bytes, notes: list[bytes], page: bytes = b"", catalog: bytes = b"") -> None:
        body = [b"<< /Type /Catalog /Pages 2 0 R %s >>" % catalog, b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> /Annots [%s] %s >>" % (b" ".join(notes), page),
                stream(content), FONT, *self.objects]
        out = b"%PDF-1.7\n"
        offsets = []
        for number, item in enumerate(body, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n%s\nendobj\n" % (number, item)
        table = b"".join(b"%010d 00000 n \n" % o for o in offsets)
        out += b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(body) + 1, table, len(body) + 1, len(out))
        (OUT / f"{name}.pdf").write_bytes(out)


def line(x: float, y: float, words: bytes) -> bytes:
    return b"BT /F1 12 Tf %g %g Td (%s) Tj ET\n" % (x, y, words)


def field(rect: bytes, entries: bytes, appearance: bytes = b"") -> bytes:
    ap = b"/AP << /N %s >>" % appearance if appearance else b""
    return b"<< /Type /Annot /Subtype /Widget /Rect [%s] %s %s >>" % (rect, ap, entries)


def main() -> None:
    text = b"/FT /Tx /DA (/Helv 12 Tf 0 g) /T (t)"

    # a filled form: each value stands beside its label
    f = File()
    notes = [f.add(field(b"118 694 318 714", text + b" /V (Ada Lovelace)", f.says(b"Ada Lovelace"))),
             f.add(field(b"118 664 318 684", b"/FT /Ch /DA (/Helv 12 Tf 0 g) /T (c) /V (London)", f.says(b"London")))]
    f.write("N1-filled-form", line(72, 700, b"Name:") + line(72, 670, b"City:") + line(72, 640, b"Signed below."), notes, catalog=b"/AcroForm << /Fields [%s] >>" % b" ".join(notes))

    # flags: hidden (2), not on screen (32), an unknown kind that asks not to be shown (1); printing (4) says nothing about the screen
    f = File()
    kinds = [(2, b"Stamp", b"hidden"), (32, b"Stamp", b"noview"), (1, b"Mystery", b"invisible"), (4, b"Stamp", b"printed"), (0, b"Popup", b"popup"), (1, b"Stamp", b"known")]
    notes = [f.add(b"<< /Type /Annot /Subtype /%s /F %d /Rect [72 %d 272 %d] /Contents (never this) /AP << /N %s >> >>" % (kind, flag, 600 - 30 * i, 620 - 30 * i, f.says(words)))
             for i, (flag, kind, words) in enumerate(kinds)]
    notes.append(f.add(b"<< /Type /Annot /Subtype /Text /Rect [300 600 320 620] /Contents (a remark kept in its pop-up) >>"))
    f.write("N2-flags", line(72, 700, b"Page."), notes)

    # states: the one /AS names is shown; without /AS, or with a name that is not there, nothing is
    f = File()
    states = b"<< /Yes %s /Off %s >>" % (f.says(b"chosen"), f.says(b"not chosen"))
    notes = [f.add(field(b"72 600 272 620", b"/FT /Btn /AS /Yes", states)), f.add(field(b"72 570 272 590", b"/FT /Btn /AS /Off", states)),
             f.add(field(b"72 540 272 560", b"/FT /Btn", states)), f.add(field(b"72 510 272 530", b"/FT /Btn /AS /Other", states))]
    f.write("N3-states", line(72, 700, b"Page."), notes)

    # the box, turned by the matrix, is fitted to the rectangle: here a quarter turn and twice the size
    f = File()
    turned = f.form(b"BT /Helv 10 Tf 10 5 Td (UP) Tj ET", b"0 0 100 20", b"/Matrix [0 1 -1 0 0 0] " + USE)
    moved = f.form(b"BT /Helv 10 Tf 110 205 Td (moved) Tj ET", b"100 200 200 220")
    notes = [f.add(b"<< /Type /Annot /Subtype /Stamp /Rect [340 600 300 400] /AP << /N %s >> >>" % turned),
             f.add(b"<< /Type /Annot /Subtype /Stamp /Rect [72 500 172 520] /AP << /N %s >> >>" % moved)]
    f.write("N4-matrix", line(72, 700, b"Page."), notes)

    # a signature: forms within forms, the innermost without resources of its own
    f = File()
    inner = f.form(b"BT /Helv 12 Tf 2 6 Td (Signed by Grace) Tj ET", entries=b"")
    middle = f.form(b"q 1 0 0 1 0 0 cm /n2 Do Q", entries=b"/Resources << /Font << /Helv 5 0 R >> /XObject << /n2 %s >> >>" % inner)
    outer = f.form(b"q /FRM Do Q", entries=b"/Resources << /XObject << /FRM %s >> >>" % middle)
    f.write("N5-nested", line(72, 700, b"Page."), [f.add(field(b"72 600 272 620", b"/FT /Sig /T (s)", outer))])

    # values without an appearance: laid out simply, and said. The kind, the value and the flags come from the parent of a box
    f = File()
    parent = f.add(b"<< /FT /Tx /T (p) /V (inherited) /DA (/Helv 10 Tf 0 g) /Ff 0 >>")
    notes = [f.add(field(b"118 694 318 714", text + b" /V (typed)")), f.add(field(b"118 664 318 684", b"/Parent %s" % parent)),
             f.add(field(b"118 634 318 654", b"/FT /Ch /T (c) /DA (/Helv 0 Tf) /V (gb) /Opt [[(fr) (France)] [(gb) (Great Britain)]]")),
             f.add(field(b"118 560 318 624", text + b" /Ff 4096 /V (first line\\rsecond line)")),
             f.add(field(b"118 530 318 550", text + b" /Ff 8192 /V (secret)")),
             f.add(field(b"118 500 318 520", text + b" /V <FEFF005A00FC0072006900630068>", f.form(b"/Tx BMC EMC"))),
             f.add(b"<< /Type /Annot /Subtype /FreeText /Rect [118 470 318 490] /DA (0 g /Helv 11 Tf) /Contents (a free note) >>"),
             f.add(field(b"118 440 318 460", text + b" /F 2 /V (hidden)"))]
    f.write("N6-no-appearance", b"".join(line(72, 700 - 30 * i, b"%s:" % label) for i, label in enumerate((b"One", b"Two", b"Three", b"Four"))), notes)

    # repeats: a box named twice in /Annots, and a value that the page's own content also draws in the same place
    f = File()
    once = f.add(field(b"118 694 318 714", text + b" /V (only once)", f.says(b"only once")))
    flat = f.add(field(b"118 664 318 684", text + b" /V (flattened)", f.says(b"flattened")))
    f.write("N7-repeats", line(72, 700, b"Name:") + line(120, 670, b"flattened"), [once, once, flat])

    # a page turned on its side, its form turned with it
    f = File()
    side = f.form(b"BT /Helv 12 Tf 2 6 Td (sideways) Tj ET", b"0 0 100 20", b"/Matrix [0 1 -1 0 0 0] " + USE)
    f.write("N8-rotated-page", b"BT /F1 12 Tf 0 1 -1 0 300 72 Tm (Label:) Tj ET", [f.add(field(b"286 118 306 218", text + b" /V (sideways)", side))], page=b"/Rotate 90")

    # a table whose cells are fields: the borders of the fields are no rules of it
    f = File()
    rules = b"".join(b"72 %d m 372 %d l S\n" % (y, y) for y in (600, 630, 660)) + b"".join(b"%d 600 m %d 660 l S\n" % (x, x) for x in (72, 222, 372))
    boxed = lambda words: f.form(b"0.9 g 0 0 140 20 re f 0 G 0.5 0.5 139 19 re S BT /Helv 12 Tf 0 g 2 6 Td (%s) Tj ET" % words, b"0 0 140 20")
    notes = [f.add(field(b"227 635 367 655", text + b" /V (12)", boxed(b"12"))), f.add(field(b"227 605 367 625", text + b" /V (34)", boxed(b"34")))]
    f.write("N9-table", rules + line(80, 641, b"apples") + line(80, 611, b"pears"), notes)

    # damage: each of these loses what it would have shown and nothing else
    f = File()
    good = f.add(field(b"118 694 318 714", text + b" /V (kept)", f.says(b"kept")))
    loop = f.add(b"<< /Type /Annot /Subtype /Widget /Rect [118 400 318 420] /Parent %d 0 R >>" % (6 + len(f.objects)))
    bad = [f.add(field(b"118 664 318 684", b"/FT /Tx", f.add(stream(b"this is no zlib stream", b"/Subtype /Form /BBox [0 0 200 20] /Filter /FlateDecode")))),
           f.add(field(b"118 634 318 654", b"/FT /Tx", f.add(stream(b"x", b"/Subtype /Form /BBox [0 0 200 20] /Filter /NoSuchDecode"))))]
    f.write("N10-damaged", line(72, 700, b"Name:") + line(72, 640, b"After."), [b"null", b"99 0 R", b"17", *bad, loop, good])

    # a cut appearance, one without a box, one with an empty box, one whose rectangle is no rectangle, one with an endless form
    f = File()
    endless = f.form(b"BT /Helv 12 Tf 2 6 Td (once) Tj ET /Me Do", entries=b"/Resources << /Font << /Helv 5 0 R >> /XObject << /Me %d 0 R >> >>" % (6 + len(f.objects)))
    notes = [f.add(field(b"72 600 272 620", b"/FT /Btn", f.add(stream(b"BT /Helv 12 Tf 2 6 Td (no box) Tj ET", b"/Subtype /Form " + USE)))),
             f.add(field(b"72 570 272 590", b"/FT /Btn", f.says(b"flat box", b"0 0 0 0"))),
             f.add(field(b"72 540 (a) 560", b"/FT /Btn", f.says(b"nowhere"))),
             f.add(field(b"72 510 272 530", b"/FT /Btn", endless))]
    f.write("N11-odd-boxes", line(72, 700, b"Page."), notes)

    # marks on the page's own words change nothing
    f = File()
    mark = f.form(b"1 1 0 rg 72 640 468 72 re f 72 640 468 1 re f", b"72 640 540 712", b"")
    quads = b"/QuadPoints [72 712 540 712 72 640 540 640] /Rect [72 640 540 712]"
    notes = [f.add(b"<< /Type /Annot /Subtype /Highlight /Contents (a comment) %s /AP << /N %s >> >>" % (quads, mark)),
             f.add(b"<< /Type /Annot /Subtype /Link /Rect [72 690 200 712] /A << /S /URI /URI (http://example.org) >> >>")]
    f.write("N12-marks", line(72, 700, b"Marked words") + line(72, 660, b"and a link."), notes)

    # white letters on the dark ground of a stamp, and a picture in one
    f = File()
    dark = f.form(b"0.1 0.1 0.5 rg 0 0 200 20 re f BT /Helv 12 Tf 1 g 2 6 Td (APPROVED) Tj ET")
    image = f.add(stream(bytes(100), b"/Type /XObject /Subtype /Image /Width 10 /Height 10 /ColorSpace /DeviceGray /BitsPerComponent 8"))
    shown = f.form(b"q 200 0 0 20 0 0 cm /I Do Q", entries=b"/Resources << /XObject << /I %s >> >>" % image)
    notes = [f.add(b"<< /Type /Annot /Subtype /Stamp /Rect [72 600 272 620] /AP << /N %s >> >>" % part) for part in (dark, shown)]
    f.write("N13-stamp", line(72, 700, b"Page."), notes)

    # a value longer than its box, beside another field: what the box hides is not on the page
    f = File()
    notes = [f.add(field(b"72 600 132 620", text + b" /V (0123456789 hidden)", f.says(b"0123456789 hidden", b"0 0 60 20"))), f.add(field(b"140 600 240 620", text + b" /V (next)", f.says(b"next", b"0 0 100 20")))]
    f.write("N14-too-long", line(72, 700, b"Page."), notes)


    # the order of reading: values in the columns of a page of two, and in the open table under them
    f = File()
    notes, words = [], b""
    prose = [b"the people who sign this form say", b"that they have read it from the first", b"line to the last, and that what they", b"have written is true and whole as far", b"as they know it on the day they sign"]
    for x, label, value in ((60, b"Tenant:", b"Ada Lovelace"), (330, b"Landlord:", b"Charles Babbage")):
        for k in range(12):
            words += line(x, 720 - 15 * k, label if k == 6 else prose[(k + x) % 5])
        notes.append(f.add(field(b"%d %d %d %d" % (x + 60, 624, x + 200, 640), text + b" /V (%s)" % value, f.says(value, b"0 0 140 16"))))
    for r, row in enumerate(((b"Room", b"Rent", b"Paid"), (b"Kitchen", b"120", b"yes"), (b"Attic", b"75", b"no"), (b"Cellar", b"40", b"yes"))):
        y = 480 - 18 * r
        words += line(60, y, row[0])
        for x, value in ((220, row[1]), (380, row[2])):
            if r == 0:
                words += line(x, y, value)
            else:
                notes.append(f.add(field(b"%d %d %d %d" % (x - 2, y - 5, x + 60, y + 11), text + b" /V (%s)" % value, f.says(value, b"0 0 62 16"))))
    words += b"60 474 m 440 474 l S 60 420 m 440 420 l S\n"
    f.write("N15-columns", words, notes, catalog=b"/AcroForm << /Fields [%s] >>" % b" ".join(notes))


if __name__ == "__main__":
    main()
