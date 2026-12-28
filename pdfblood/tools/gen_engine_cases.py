"""Writes the engine cases E1 to E45 in tests/cases/ (the PDFs are committed): inline images and where
they end, updated files read by scanning, odd character maps, content that is odd and complete, layers,
stamps over lines, fields whose appearance is out of date, compressed content that is odd or broken.
"""

import pathlib
import zlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "tests" / "cases"
FONT = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"


def stream(data: bytes, entries: bytes = b"") -> bytes:
    return b"<< /Length %d %s >>\nstream\n%s\nendstream" % (len(data), entries, data)


def lay_out(objects: dict[int, bytes], tail: bytes = b"") -> bytes:
    """The file; with `tail`, that in place of the cross-reference table."""
    out = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"
    offsets = {}
    for number, body in objects.items():
        offsets[number] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    if tail:
        return out + tail
    size = max(objects) + 1
    table = b"".join(b"%010d 00000 n \n" % offsets[n] if n in offsets else b"0000000000 65535 f \n" for n in range(1, size))
    return out + b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, table, size, len(out))


def write(name: str, content: bytes, more: dict[int, bytes] | None = None, page: bytes = b"", resources: bytes = b"", catalog: bytes = b"") -> None:
    objects = {1: b"<< /Type /Catalog /Pages 2 0 R %s >>" % catalog, 2: b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
               3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> %s >> %s >>" % (resources, page),
               4: stream(content), 5: FONT}
    objects.update(more or {})
    (OUT / f"{name}.pdf").write_bytes(lay_out(objects))


def line(y: float, words: bytes, x: float = 72, size: float = 12) -> bytes:
    return b"BT /F1 %g Tf %g %g Td (%s) Tj ET\n" % (size, x, y, words)


def inline(entries: bytes, data: bytes) -> bytes:
    return b"q 100 0 0 10 72 640 cm BI %s ID " % entries + data + b"\nEI Q\n"


def main() -> None:
    before, after = line(700, b"before"), line(600, b"after")
    # samples that look like the end of the image and the beginning of something else
    trap = b"\x81\x82 EI [\x90\x91 EI (\x92 EI %\x93"

    def filled(n: int) -> bytes:
        return (trap * (n // len(trap) + 1))[:n]

    write("E1-inline-grey", before + inline(b"/W 40 /H 3 /BPC 8 /CS /G", filled(120)) + after)
    several = b"".join([
        inline(b"/W 10 /H 4 /BPC 8 /CS /RGB", filled(120)),
        inline(b"/Width 10 /Height 3 /BitsPerComponent 8 /ColorSpace /DeviceCMYK", filled(120)),
        inline(b"/W 77 /H 9 /IM true", filled(90)),
        inline(b"/W 13 /H 12 /BPC 4 /CS [/I /RGB 15 <000000>]", filled(84)),
        inline(b"/W 25 /H 4 /BPC 8 /CS /Mine", filled(200)),
        inline(b"/W 25 /H 4 /BPC 8 /CS /Three", filled(300)),
        inline(b"/W 9 /H 9 /BPC 8 /CS /G /F /XX /L 99", filled(99)),
    ])
    write("E2-inline-kinds", before + several + after, {6: stream(b"", b"/N 3")}, resources=b"/ColorSpace << /Mine [/DeviceN [/A /B] /DeviceCMYK 6 0 R] /Three [/ICCBased 6 0 R] >>")
    # filters say where their data ends
    # stored, not compressed: the stream's own bytes hold the trap
    packed = zlib.compress(filled(120), 0)
    runs = bytes([len(trap) - 1]) + trap + b"\x80"
    filtered = b"".join([
        inline(b"/W 40 /H 3 /BPC 8 /CS /G /F /Fl", packed),
        inline(b"/W 40 /H 3 /BPC 8 /CS /G /Filter [/FlateDecode]", packed),
        inline(b"/W %d /H 1 /BPC 8 /CS /G /F /RL" % len(trap), runs),
        inline(b"/W 4 /H 1 /BPC 8 /CS /G /F /AHx", b"41 42 EI 43>"),
        inline(b"/W 4 /H 1 /BPC 8 /CS /G /F [/A85]", b"87cUR EI D]~>"),
        inline(b"/W 8 /H 8 /BPC 8 /CS /G /F /DCT", b"\xff\xd8\xff\xfe\x00\x0c EI [ EI (\xff\xda\x00\x02\x12\xff\x00 EI [ \xff\xd9"),
    ])
    write("E3-inline-filters", before + filtered + after)
    # sizes that say too much or too little: the end is looked for, and what follows is still read
    wrong = inline(b"/W 4000 /H 3000 /BPC 8 /CS /G", b"\x81\x82\x83") + inline(b"/W 2 /H 1 /BPC 8 /CS /G", b"\x81\x82\x83\x84\x85\x86") + inline(b"/BPC 8", b"\x81\x82")
    write("E4-inline-wrong", before + wrong + after)

    # of two versions of an object in object streams the newer counts, whatever the numbers of the streams;
    # and an object written plainly after them is newer still
    def packed_objects(items: list[tuple[int, bytes]]) -> bytes:
        head = body = b""
        for number, text in items:
            head += b"%d %d " % (number, len(body))
            body += text + b" "
        return stream(head + body, b"/Type /ObjStm /N %d /First %d" % (len(items), len(head)))

    leaf = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents %d 0 R >>"
    objects = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 5: FONT, 6: stream(line(700, b"page one")),
               10: packed_objects([(2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"), (3, leaf % 6), (9, b"(old)")]),
               7: stream(line(700, b"page two, added later")),
               20: packed_objects([(2, b"<< /Type /Pages /Kids [3 0 R 8 0 R] /Count 2 >>"), (8, leaf % 7)])}
    tail = b"trailer\n<< /Size 21 /Root 1 0 R >>\nstartxref\n7\n%%EOF\n"
    (OUT / "E5-update-scan.pdf").write_bytes(lay_out(objects, tail))
    newest = dict(objects)
    data = lay_out(newest, b"7 0 obj\n%s\nendobj\n" % stream(line(700, b"page two, as it is now")) + b"2 0 obj\n<< /Type /Pages /Kids [8 0 R] /Count 1 >>\nendobj\n" + tail)
    (OUT / "E6-update-scan-plain.pdf").write_bytes(data)
    # a plain object that a later object stream replaced
    older = {1: objects[1], 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", 3: leaf % 6, 5: FONT, 6: objects[6], 7: objects[7], 20: objects[20]}
    (OUT / "E7-update-scan-packed.pdf").write_bytes(lay_out(older, tail))

    def mapped(body: bytes) -> dict[int, bytes]:
        table = b"/CIDInit /ProcSet findresource begin begincmap 1 begincodespacerange <00> <ff> endcodespacerange\n%s\nendcmap end" % body
        return {5: b"<< /Type /Font /Subtype /TrueType /BaseFont /Arial /Encoding /WinAnsiEncoding /ToUnicode 6 0 R >>", 6: stream(table)}

    write("E8-one-byte-map", line(700, b"Total 100 EUR"), mapped(b"1 beginbfrange <00> <7f> <00> endbfrange"))
    write("E9-one-byte-chars", line(700, b"abc"), mapped(b"3 beginbfchar <61> <58> <62> <59> <63> <005A> endbfchar"))
    # a map that announces more than it holds: said only when a code that is shown is not in it
    write("E10-map-short", line(700, b"abc"), mapped(b"5 beginbfchar <61> <0058> <62> <0059> <63> <005A> endbfchar"))
    write("E11-map-lost", line(700, b"abcd"), mapped(b"5 beginbfchar <61> <0058> <62> <0059> <63> <005A> endbfchar"))

    # odd, and complete: an extra name before a tag, blanks written as NUL, codes of nothing, a comment that is not there
    odd = line(700, b"tokens:") + b"/S/Span<</ActualText(x)>>BDC\nq " + line(680, b"x = 1") + b"Q EMC\n/P /Q /Span BMC q " + line(660, b"y = 2") + b"Q EMC\n" + bytes(300)
    odd += line(640, b"padded") + bytes(4096) + line(620, b"twice") + b"BT /F1 12 Tf 72 600 Td (\0\0\0\0\0\0\0\0) Tj (end) Tj ET"
    write("E12-odd-complete", odd, page=b"/Annots [90 0 R 91 0 R null]")
    # and incomplete: zeros over an operand, a word and a string
    write("E13-zeroed-operand", line(700, b"kept") + b"BT /F1 12 Tf 72 " + bytes(64) + b"d (moved) Tj ET " + line(660, b"end"))
    write("E14-zeroed-string", line(700, b"kept") + b"BT /F1 12 Tf 72 680 Td (half of i" + bytes(64) + b"it) Tj ET " + line(660, b"end"))

    # a font chosen by a graphics state whose font is not there
    write("E15-state-font", b"BT /F1 12 Tf 72 700 Td (first) Tj /G1 gs 0 -20 Td (second) Tj ET", {6: b"<< /Type /ExtGState /Font [30 0 R 12] >>"}, resources=b"/ExtGState << /G1 6 0 R >>")
    write("E16-state-font-there", b"BT 72 700 Td /G1 gs (chosen by the state) Tj ET", {6: b"<< /Type /ExtGState /Font [5 0 R 12] >>"}, resources=b"/ExtGState << /G1 6 0 R >>")

    # layers: off, on, off by default with one on, a group of layers with a policy, and an unknown one
    def layered(name: str, order: bytes) -> None:
        form = lambda words, more: stream(line(6, words, 2), b"/Type /XObject /Subtype /Form /BBox [0 0 300 20] /Resources << /Font << /F1 5 0 R >> >> " + more)
        content = line(700, b"always")
        for i, key in enumerate((b"Off", b"On", b"AnyOn", b"AllOn", b"NotOff", b"Nameless")):
            content += b"/OC /%s BDC %sEMC\n" % (key, line(680 - 20 * i, b"tag " + key))
        content += b"/OC /Off BDC /Span << >> BDC %sEMC %sEMC\n" % (line(540, b"inside"), line(520, b"inside too")) + line(500, b"after")
        content += b"q 1 0 0 1 72 470 cm /X1 Do Q q 1 0 0 1 72 450 cm /X2 Do Q "
        note = b"<< /Type /Annot /Subtype /Stamp /Rect [72 %d 372 %d] /OC %d 0 R /AP << /N %d 0 R >> >>"
        write(name, content, {6: b"<< /Type /OCG /Name (off) >>", 7: b"<< /Type /OCG /Name (on) >>", 8: b"<< /Type /OCMD /OCGs [6 0 R 7 0 R] >>",
                              9: b"<< /Type /OCMD /OCGs [6 0 R 7 0 R] /P /AllOn >>", 10: b"<< /Type /OCMD /OCGs 6 0 R /VE [/Not 6 0 R] >>",
                              11: form(b"form off", b"/OC 6 0 R"), 12: form(b"form on", b"/OC 7 0 R"), 13: note % (400, 420, 6, 15), 14: note % (370, 390, 7, 16),
                              15: form(b"stamp off", b""), 16: form(b"stamp on", b"")},
              page=b"/Annots [13 0 R 14 0 R]", resources=b"/XObject << /X1 11 0 R /X2 12 0 R >> /Properties << /Off 6 0 R /On 7 0 R /AnyOn 8 0 R /AllOn 9 0 R /NotOff 10 0 R >>",
              catalog=b"/OCProperties << /OCGs [6 0 R 7 0 R] /D << %s >> >>" % order)
    layered("E17-layers", b"/OFF [6 0 R]")
    layered("E18-layers-base-off", b"/BaseState /OFF /ON [7 0 R]")

    # what stands over a line of the page is read apart from it, whatever the distance of the two lines
    def noted(name: str, content: bytes, notes: list[tuple[bytes, bytes, bytes]], catalog: bytes = b"") -> None:
        more, names = {}, []
        for i, (entries, box, words) in enumerate(notes):
            more[20 + 2 * i] = b"<< /Type /Annot /AP << /N %d 0 R >> %s >>" % (21 + 2 * i, entries)
            more[21 + 2 * i] = stream(words, b"/Type /XObject /Subtype /Form /BBox [%s] /Resources << /Font << /F1 5 0 R >> >>" % box)
            names.append(b"%d 0 R" % (20 + 2 * i))
        write(name, content, more, page=b"/Annots [%s]" % b" ".join(names), catalog=catalog)

    rows = b"".join(line(700 - 40 * i, b"Invoice number 2024-001%d due 14 June 2026" % i) for i in range(8))
    stamps = [(b"/Subtype /Stamp /Rect [90 %d 290 %d]" % (690 - 40 * i + i, 730 - 40 * i + i), b"0 0 200 40", line(6, b"PAID %d May" % (20 + i), 2, 8 + 2 * i)) for i in range(8)]
    noted("E19-stamps", rows, stamps)
    signature = line(22, b"GRACE", 0, 18) + line(4, b"HOPPER", 0, 18) + line(30, b"Digitally signed by", 90, 7) + line(20, b"GRACE HOPPER", 90, 7) + line(10, b"Date: 2021.11.20", 90, 7)
    noted("E20-signature", line(700, b"Yours truly,") + line(680, b"For Example Networks Limited") + line(640, b"Grace Hopper") + line(620, b"Secretary"),
          [(b"/Subtype /Widget /FT /Sig /T (s) /Rect [72 648 272 692]", b"0 0 200 44", signature)])
    # a value of a field belongs to the line it stands in, and so does a note put into a gap of it
    noted("E21-in-line", line(700, b"Name:") + line(700, b"Date:", 300) + line(670, b"Total") + line(670, b"EUR", 200),
          [(b"/Subtype /Widget /FT /Tx /T (n) /V (Ada Lovelace) /Rect [118 694 290 714]", b"0 0 172 20", line(6, b"Ada Lovelace", 2)),
           (b"/Subtype /FreeText /Contents (1843) /Rect [340 694 400 714]", b"0 0 60 20", line(6, b"1843", 2)),
           (b"/Subtype /FreeText /Contents (12) /Rect [120 664 180 684]", b"0 0 60 20", line(6, b"12", 2))])

    # the file asks viewers to draw the values anew; without that, a value that is not the one shown is said
    stale = lambda value: (b"/Subtype /Widget /FT /Tx /T (a) /V (%s) /DA (/F1 11 Tf 0 g) /Rect [118 694 318 714]" % value, b"0 0 200 20", line(6, b"100.00", 2))
    form = b"/AcroForm << %s /Fields [20 0 R] >>"
    noted("E22-asked-anew", line(700, b"Amount:"), [stale(b"250.00")], form % b"/NeedAppearances true")
    noted("E23-stale", line(700, b"Amount:"), [stale(b"250.00")], form % b"")
    noted("E24-formatted", line(700, b"Amount:"), [stale(b"100")], form % b"")

    # two marks over the page, of which the second draws the first one again: each line is read once
    footer = line(29, b"Example Reporting, Inc.", 198) + line(17, b"Springfield", 202)
    mark = b"/Subtype /Watermark /Rect [0 0 612 792]"
    noted("E25-marks-again", line(700, b"The page itself"), [(mark, b"0 0 612 792", footer), (mark, b"0 0 612 792", footer + line(29, b"7", 551))])

    # compressed content that passed its checksum is what the writer wrote, however odd
    flate = lambda data: stream(zlib.compress(data), b"/Filter /FlateDecode")
    odd = b"BT /F1 12 Tf 1 0 0 1 72 700 Tm 0 0 0 Td (operands to spare) Tj ET BT /F1 12 Tf 72 " + bytes(64) + b"680 Td (zeros) Tj 0 -20 Td (a\000\000\000\000b) Tj ET"
    write("E26-odd-as-written", b"", {4: flate(odd.replace(bytes(64), b""))})
    write("E27-odd-unchecked", odd)
    # one that breaks: what comes before the break is there
    body = b"".join(line(700 - 14 * i, b"Line %d says %d and %d" % (i, i * 7919 % 1000, i * 104729 % 1000)) for i in range(40))
    packed = bytearray(zlib.compress(body))
    middle = len(packed) * 3 // 4
    packed[middle : middle + 24] = b"\xff" * 24
    write("E28-breaks-off", b"", {4: stream(bytes(packed), b"/Filter /FlateDecode")})
    # a palette whose colour space is written with a NUL for a space: nothing of the text depends on it
    write("E29-odd-picture", line(700, b"text") + b"q 100 0 0 100 72 500 cm /Im Do Q " + line(400, b"more text"),
          {6: stream(bytes(16), b"/Type /XObject /Subtype /Image /Width 4 /Height 4 /BitsPerComponent 8 /ColorSpace [/Indexed /DeviceRGB\x00255 <00>]")}, resources=b"/XObject << /Im 6 0 R >>")
    # a table that has one object under two numbers: the first was never written
    write("E30-never-written", line(700, b"text"), {8: b"<< /Type /Annot /Subtype /Link /Rect [0 0 9 9] >>"}, page=b"/Annots [7 0 R 8 0 R]")
    path = OUT / "E30-never-written.pdf"
    data = path.read_bytes()
    rows = data[data.index(b"xref\n0 9\n") + 9 :].split(b"\n")
    path.write_bytes(data.replace(b"\n".join(rows[:9]), b"\n".join(rows[:7] + [rows[8]] + rows[8:9]), 1))

    # values without an appearance, laid out by /Q and turned by /MK /R
    kinds = [(0, 0, (72, 640, 272, 660)), (1, 0, (72, 600, 272, 620)), (2, 0, (72, 560, 272, 580)), (0, 90, (72, 400, 92, 540)), (0, 180, (120, 500, 320, 520)), (2, 270, (340, 400, 360, 540))]
    fields = {20 + i: b"<< /Type /Annot /Subtype /Widget /FT /Tx /T (f%d) /V (Q%dR%d) /Q %d /MK << /R %d >> /DA (/F1 10 Tf 0 g) /Rect [%d %d %d %d] >>" % (i, q, r, q, r, *rect) for i, (q, r, rect) in enumerate(kinds)}
    write("E31-laid-out", line(700, b"Fields"), fields, page=b"/Annots [%s]" % b" ".join(b"%d 0 R" % n for n in fields), catalog=b"/AcroForm << /Fields [] >>")
    # the same word a line further down is another word
    noted("E32-same-below", line(700, b"42"), [(b"/Subtype /FreeText /Contents (42) /Rect [72 676 132 696]", b"0 0 60 20", line(6, b"42", 0))])
    # an operator that is not there any more: numbers, a string or a name are left over
    write("E33-left-over", b"BT /F1 12 Tf 72 700 Td (kept) Tj (lost) 0 -20 Td (next) Tj ET")
    write("E34-name-left", line(700, b"kept") + b"/Gs1 BT /F1 12 Tf 72 680 Td (next) Tj ET")
    # a page that has no content, one whose content is not in the file, and one with a part of it missing
    leaf = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> %s >>"
    write("E35-no-content", b"", {3: leaf % b""})
    write("E36-content-gone", b"", {3: leaf % b"/Contents 9 0 R"})
    write("E37-part-gone", line(700, b"first part"), {3: leaf % b"/Contents [4 0 R 9 0 R 6 0 R]", 6: stream(line(680, b"last part"))})

    # an inline JPEG whose comment holds an end marker and an `EI`
    comment = b"\xff\xd9 EI [ (not the end\n"
    picture = b"\xff\xd8\xff\xfe" + (len(comment) + 2).to_bytes(2, "big") + comment + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\x12\xff\x00 EI ( \x90\xff\xd9"
    write("E38-inline-jpeg", before + inline(b"/W 8 /H 8 /BPC 8 /CS /G /F /DCT", picture) + after)
    # a filter without a checksum proves nothing
    write("E39-odd-in-hex", b"", {4: stream(odd.replace(bytes(64), b"").hex().encode() + b">", b"/Filter /ASCIIHexDecode")})
    # more ways to say which layers show
    names = {b"AnyOff": b"<< /Type /OCMD /OCGs [6 0 R 7 0 R] /P /AnyOff >>", b"NoneOff": b"<< /Type /OCMD /OCGs [7 0 R] /P /AnyOff >>",
             b"AllOff": b"<< /Type /OCMD /OCGs [6 0 R 7 0 R] /P /AllOff >>", b"BothOff": b"<< /Type /OCMD /OCGs [6 0 R 8 0 R] /P /AllOff >>",
             b"And": b"<< /Type /OCMD /VE [/And 7 0 R [/Not 6 0 R]] >>", b"AndNot": b"<< /Type /OCMD /VE [/And 7 0 R 6 0 R] >>",
             b"Or": b"<< /Type /OCMD /VE [/Or 6 0 R 7 0 R] >>", b"OrNot": b"<< /Type /OCMD /VE [/Or 6 0 R [/Not 7 0 R]] >>",
             b"Screen": b"8 0 R", b"Paper": b"9 0 R"}
    write("E40-layer-rules", b"".join(b"/OC /%s BDC %sEMC\n" % (n, line(700 - 20 * i, n)) for i, n in enumerate(names)) + b"/OC /Paper BDC /P BMC " + line(480, b"one inside") + b"EMC " + line(460, b"after it") + b"EMC " + line(440, b"end"),
          {6: b"<< /Type /OCG /Name (off) >>", 7: b"<< /Type /OCG /Name (on) >>", 8: b"<< /Type /OCG /Name (not on the screen) /Usage << /View << /ViewState /OFF >> >> >>",
           9: b"<< /Type /OCG /Name (on paper, and on the screen) /Usage << /Print << /PrintState /ON >> /View << /ViewState /ON >> >> >>"},
          resources=b"/Properties << %s >>" % b" ".join(b"/%s %s" % item for item in names.items()),
          catalog=b"/OCProperties << /OCGs [6 0 R 7 0 R 8 0 R 9 0 R] /D << /OFF [6 0 R 9 0 R] /AS [<< /Event /View /Category [/View] /OCGs [8 0 R 9 0 R] >>] >> >>")
    # a stamp that covers a little less than half of a letter, and two over the same line, a little apart
    noted("E41-stamp-aside", line(700, b"Total due"), [(b"/Subtype /Stamp /Rect [119 694 219 714]", b"0 0 100 20", line(7, b"PAID", 0))])
    noted("E42-two-stamps", line(700, b"Invoice number 2024-0017 due 14 June 2026"),
          [(b"/Subtype /Stamp /Rect [90 690 290 720]", b"0 0 200 30", line(12, b"PAID IN FULL", 0)), (b"/Subtype /Stamp /Rect [94 690 294 720]", b"0 0 200 30", line(12, b"APPROVED", 0))])
    # capitals are how an appearance shows a value, not another value
    noted("E43-capitals", line(700, b"Name:"), [(b"/Subtype /Widget /FT /Tx /T (n) /V (Ada Lovelace) /Rect [118 694 290 714]", b"0 0 172 20", line(6, b"ADA LOVELACE", 2))])
    # rows of an appearance above and below the box that shows it
    noted("E44-scrolled", line(740, b"Remarks"), [(b"/Subtype /Widget /FT /Tx /T (n) /Rect [72 640 272 660]", b"0 0 200 20", line(46, b"above", 2) + line(6, b"shown", 2) + line(-34, b"below", 2))])
    # a range of characters whose ends are of different lengths, which are the same numbers
    write("E45-odd-range", line(700, b"abc"), mapped(b"2 beginbfrange <61> <0063> <0058> <62> <62> <0059> endbfrange"))


if __name__ == "__main__":
    main()
