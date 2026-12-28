"""Writes the page layout cases of tests/cases (M*.pdf): small pages whose reading order and headings are known."""
import re
import sys
from pathlib import Path

WORDS = ("the page is read down one column and then down the next as a reader would do it with "
         "every line kept in its place and no word lost or said twice").split()


class Page:
    def __init__(self, width=612, height=792):
        self.size, self.ops = (width, height), []

    def text(self, x, top, s, size=10, font="F1", matrix=None):
        s = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        m = matrix or f"1 0 0 1 {x} {self.size[1] - top}"
        self.ops.append(f"BT /{font} {size} Tf {m} Tm ({s}) Tj ET")

    def cjk(self, x, top, s, size=10, font="J1", step=None):
        """J1 sets across, J2 down from the middle of the column at `x`; with `step` J1 sets one character under the other."""
        for i, c in enumerate(s if step else [s]):
            code = "".join(f"{ord(k):04X}" for k in c)
            self.ops.append(f"BT /{font} {size} Tf 1 0 0 1 {x} {self.size[1] - top - i * (step or 0)} Tm <{code}> Tj ET")

    def lines(self, x, top, rows, size=10, font="F1", step=12):
        for i, s in enumerate(rows):
            self.text(x, top + i * step, s, size, font)
        return top + len(rows) * step

    def rule(self, x0, top0, x1, top1):
        h = self.size[1]
        self.ops.append(f"0.5 w {x0} {h - top0} m {x1} {h - top1} l S")

    def box(self, x0, top0, x1, top1):
        self.ops.append(f"0.5 w {x0} {self.size[1] - top1} {x1 - x0} {top1 - top0} re S")


FONTS = {"F1": "Helvetica", "F2": "Helvetica-Bold", "F3": "Courier"}


def composite(pages):
    """The objects 3 to 6: a font for ideographs that is not embedded, set across (J1) and down (J2)."""
    codes = sorted({m for p in pages for op in p.ops if "> Tj" in op for m in re.findall("....", op.split("<")[1].split(">")[0])})
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /U def /CMapType 2 def\n"
            "1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
            f"{len(codes)} beginbfchar\n" + "\n".join(f"<{c}> <{c}>" for c in codes) + "\nendbfchar\nendcmap end end")
    kind = "<< /Type /Font /Subtype /Type0 /BaseFont /Mincho /Encoding /Identity-{} /DescendantFonts [5 0 R] /ToUnicode 6 0 R >>"
    return [kind.format("H"), kind.format("V"), "<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Mincho /DW 1000 /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>",
            f"<< /Length {len(cmap)} >>\nstream\n{cmap}\nendstream"]


def write(path, pages):
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None]
    extra = ""
    if any(op.endswith("> Tj ET") for p in pages for op in p.ops):
        objs += composite(pages)
        extra = " /J1 3 0 R /J2 4 0 R"
    fonts = " ".join(f"/{k} << /Type /Font /Subtype /Type1 /BaseFont /{v} /Encoding /WinAnsiEncoding >>" for k, v in FONTS.items()) + extra
    kids = []
    for p in pages:
        body = "\n".join(p.ops)
        kids.append(f"{len(objs) + 1} 0 R")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {p.size[0]} {p.size[1]}] /Contents {len(objs) + 2} 0 R /Resources << /Font << {fonts} >> >> >>")
        objs.append(f"<< /Length {len(body)} >>\nstream\n{body}\nendstream")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, at = "%PDF-1.4\n", []
    for i, o in enumerate(objs):
        at.append(len(out))
        out += f"{i + 1} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{x:010d} 00000 n \n" for x in at)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    Path(path).write_bytes(out.encode("latin-1"))


def prose(tag, rows, chars=44):
    """Lines of about `chars` letters; the first word names the paragraph and the last line ends it."""
    # each paragraph starts elsewhere in the words, so that no two pages repeat a line
    out, k = [], sum(map(ord, tag))
    for r in range(rows):
        line = tag if r == 0 else ""
        while len(line) < chars - 5:
            line = (line + " " + WORDS[k % len(WORDS)]).strip()
            k += 1
        out.append(line)
    out[-1] = out[-1][: chars // 2].rsplit(" ", 1)[0] + "."
    return out


def two_columns():
    pages = []
    for n in range(1, 4):
        p = Page()
        p.text(54, 40, "A Journal of Layout", 8)
        p.text(540, 40, str(n), 8)
        top = 80
        if n == 1:
            p.text(150, 80, "The Title of the Paper", 20, "F2")
            top = 120
        p.text(54, top, f"{n}. Section number {n}", 12, "F2")
        left = prose(f"Left{n}", 30)
        left[-1] = "the column ends in the middle of a sentence"
        p.lines(54, top + 20, left)
        right = ["goes on here"[: 4 + 4 * (n % 3)].strip() + " " + x if i == 0 else x for i, x in enumerate(prose(f"on{n}", 8))]
        end = p.lines(318, top, right)
        p.text(318, end + 14, f"{n}.1 Subsection of {n}", 10, "F2")
        p.lines(318, end + 32, prose(f"Right{n}", 26))
        p.rule(54, 640, 140, 640)
        p.lines(54, 652, [f"{n} Note{n} at the foot of the left column, smaller", "than the text."], 7, step=9)
        pages.append(p)
    return pages


def side_box():
    p = Page()
    p.text(54, 60, "Report", 18, "F2")
    p.lines(54, 90, prose("Before", 6, 100))
    p.box(360, 180, 560, 300)
    p.text(370, 200, "In brief", 10, "F2")
    p.lines(370, 220, prose("Boxed", 5, 34))
    p.lines(54, 190, prose("Beside", 12, 54))
    p.lines(54, 360, prose("After", 6, 100))
    return [p]


def open_table():
    """Ruled between its middle columns only: the first and last columns lie outside the grid."""
    p = Page()
    p.lines(54, 60, prose("Before", 4, 100))
    for r in range(6):
        top = 140 + 20 * r
        for x, s in ((60, f"name{r}"), (160, f"{r}1"), (240, f"{r}2"), (330, f"last{r}")):
            p.text(x, top, s)
        p.rule(54, top + 6, 400, top + 6)
    p.rule(54, 126, 400, 126)
    p.rule(150, 126, 150, 246)
    p.rule(230, 126, 230, 246)
    p.rule(310, 126, 310, 246)
    p.lines(54, 290, prose("After", 4, 100))
    return [p]


def framed_table():
    """A panel with a line of text over a ruled table: the table stands in the panel."""
    p = Page()
    p.lines(54, 60, prose("Before", 4, 100))
    p.box(54, 140, 400, 280)
    p.text(64, 160, "Panel with a table of its own")
    for r in range(3):
        for c in range(2):
            p.text(74 + 120 * c, 194 + 20 * r, f"p{r}q{c}")
    for r in range(4):
        p.rule(64, 180 + 20 * r, 304, 180 + 20 * r)
    for c in range(3):
        p.rule(64 + 120 * c, 180, 64 + 120 * c, 240)
    p.lines(54, 320, prose("After", 4, 100))
    return [p]


def headings():
    p = Page()
    p.text(54, 60, "Manual", 20, "F2")
    p.text(54, 100, "1. First part", 14, "F2")
    p.lines(54, 118, prose("One", 4, 100))
    p.text(54, 180, "1.1 Details", 11, "F2")
    p.lines(54, 196, prose("Two", 4, 100))
    p.text(54, 262, "Run-in title of a paragraph that is long enough to fill the whole of the first line", 10, "F2")
    p.text(54, 274, "and more.", 10, "F2")
    p.text(104, 274, "The text follows on the same line and goes on to the end of the line.")
    p.text(54, 300, "2. Second part", 14, "F2")
    p.lines(54, 318, ["int f(int x) {        // one", "    return x + 1;     // two", "}                     // end"], font="F3")
    p.lines(54, 370, prose("Three", 4, 100))
    p.text(54, 440, "* a note that a single asterisk marks")
    return [p]


def initial():
    p = Page()
    p.text(54, 92, "T", 34)
    rows = prose("his", 8, 60)
    p.lines(78, 70, rows[:2])
    p.lines(54, 94, rows[2:])
    p.lines(54, 210, ["Name of the firm", "12 Street of the long address line", "City", "Country"])
    return [p]


def turned():
    """The text runs up the page."""
    p = Page()

    def up(x, y, s, size=10, font="F1"):
        p.text(0, 0, s, size, font, f"0 1 -1 0 {x} {y}")

    up(60, 80, "Table on its side", 14, "F2")
    for r in range(5):
        for c in range(3):
            up(100 + 20 * r, 90 + 120 * c, f"r{r}c{c}")
    for r in range(6):
        p.ops.append(f"0.5 w {86 + 20 * r} 80 m {86 + 20 * r} 440 l S")
    for c in range(4):
        p.ops.append(f"0.5 w 86 {80 + 120 * c} m 186 {80 + 120 * c} l S")
    for i, s in enumerate(prose("Under", 6, 90)):
        up(220 + 12 * i, 80, s)
    return [p]


def turned_long():
    """The text runs up the page, and a table without upright rules is longer than the page is wide."""
    p = Page()
    at = (60, 220, 400, 600)
    rows = [("Ward", "Type", "Effective date", "Key conduct regulations"), ("Chiyoda", "1 + 2", "June 15, 2018", "Prior notification to neighbors"),
            ("Chuo", "1", "June 16, 2018", "Complaint record keeping"), ("Minato", "2", "June 17, 2018", "Proper waste disposal rules"),
            ("Koto", "1 + 2", "June 18, 2018", "Subject to guidance and orders")]
    for r, row in enumerate(rows):
        for y, s in zip(at, row):
            p.text(0, 0, s, 9, matrix=f"0 1 -1 0 {150 + 16 * r} {y}")
    for x in (138, 153, 217):
        p.ops.append(f"1 w {x} 60 m {x} 750 l S")
    return [p]


def odd_sizes():
    p = Page()
    # a font that says it is under a point high and is drawn wide
    p.text(0, 0, "Bitmap letters are read", 0.5, matrix=f"20 0 0 1 54 {792 - 60}")
    # a negative size in a flipped space is ordinary text
    p.text(0, 0, "Negative size reads forward", -10, matrix=f"-1 0 0 -1 54 {792 - 100}")
    p.lines(54, 130, prose("Plain", 6, 90))
    # a stamp across the page
    for i, c in enumerate("STAMP"):
        p.text(0, 0, c, 40, matrix=f"0.7 0.7 -0.7 0.7 {150 + 30 * i} {560 + 30 * i}")
    return [p]


def drawn_letters():
    """Letters drawn as curves with invisible text over them are read; invisible text alone is not."""
    p = Page()
    p.lines(54, 60, prose("Plain", 6, 90))
    p.ops.append("BT /F1 10 Tf 3 Tr 1 0 0 1 100 600 Tm (Drawn) Tj 0 Tr ET")
    for i in range(5):
        x, y = 101 + 6 * i, 601
        p.ops.append(f"{x} {y} m {x} {y + 6} {x + 4} {y + 6} {x + 4} {y} c h f")
    p.ops.append("BT /F1 10 Tf 3 Tr 1 0 0 1 100 500 Tm (Unseen) Tj 0 Tr ET")
    return [p]


KANA = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろ"


def down(columns, p, x, top, start, font="J2", rows=12):
    """Lines of text that run down, from the right to the left; the first character tells them apart."""
    for i in range(columns):
        s = "一二三四五六七八"[start + i] + "".join(KANA[(7 * (start + i) + k) % len(KANA)] for k in range(rows - 1))
        if font == "J2":
            p.cjk(x - 17 * i, top, s, 10, font)
        else:
            p.cjk(x - 17 * i - 5, top + 9, s, 10, font, 10.5)


def running_down():
    """Text that runs down in two tiers beside a title and a box of text that run across."""
    p = Page()
    p.cjk(200, 60, "横書きの題名", 20)
    down(4, p, 500, 120, 0)
    down(4, p, 500, 270, 4)
    # a number of two figures in the first column of the second tier, on one line
    p.text(495, 398, "15", 9)
    p.cjk(500, 402, "回目", 10, "J2")
    for i in range(3):
        p.cjk(60, 150 + 16 * i, "甲乙丙"[i] + KANA[9 * i:9 * i + 20], 10)
    return [p]


def set_under():
    """The same with a font for horizontal text: each character is placed under the last."""
    p = Page()
    down(4, p, 500, 120, 0, "J1")
    down(4, p, 500, 270, 4, "J1")
    return [p]


def titles():
    pages = []
    for n in (3, 4):
        p = Page()
        # large type at the top of two pages that differ in a figure: titles, not a running header
        p.text(54, 60, f"3.{n}.2 Who can apply", 16, "F2")
        p.lines(54, 90, prose(f"Who{n}", 3, 100))
        pages.append(p)
    p = pages[0]
    p.text(54, 140, "3 November 2023", 13)
    p.lines(54, 158, prose("Dated", 3, 100))
    p.ops.append("0 0.4 0.3 rg")
    p.text(54, 220, "a) What the colour says")
    p.ops.append("0 g")
    p.lines(54, 236, prose("Black", 3, 100))
    p.text(54, 300, "5.4 End of membership")
    p.text(54, 324, "Membership ends if a member")
    p.lines(70, 340, ["(a) resigns by written notice to the secretary;", "(b) does not pay the fee."], step=14)
    p.text(54, 392, "Region 1", 10, "F2")
    p.lines(54, 408, ["Boston Regional Office", "(617) 565-9860"])
    p.text(54, 470, "Do", 12, "F2")
    p.lines(54, 490, prose("Drink", 2, 100))
    p.text(54, 540, "The cost of a loan is likely to weigh on what people spend this year.", 10, "F2")
    p.lines(54, 556, prose("Because", 4, 100))
    p.text(200, 630, "Members by age", 14)
    for i, share in enumerate(("9%", "19%", "32%", "40%")):
        p.text(180 + 40 * i, 660 + 17 * i, share, 8)
    return pages


def named_sections():
    """Titles and captions on the left, each beside its text."""
    p = Page()
    for i in range(3):
        top = 80 + 150 * i
        p.text(54, top, f"7.{i + 1} Section{i + 1}", 12, "F2")
        p.lines(260, top + 26, prose(f"Text{i + 1}", 6, 60))
        p.text(54, top + 98, f"Photo {'ABC'[i]}: name", 8)
    return [p]


def numbered_notes():
    """Columns of notes whose numbers stand close to the column before."""
    p = Page()
    n = 1
    for c in range(3):
        top = 80
        for k in range(5):
            x = 54 + 178 * c
            p.text(x, top, str(n), 9)
            top = p.lines(x + 14, top, prose(f"Note{n}", 4 + (n * n) % 4, 36), 9, step=11) + 4
            n += 1
    return [p]


def tiers():
    """Text that runs down in three tiers; a picture takes the end of the first and the start of the second."""
    p = Page()
    down(3, p, 500, 120, 0)
    down(2, p, 449, 270, 3)
    down(3, p, 500, 420, 5)
    return [p]


def shadow():
    p = Page()
    p.text(56, 81.5, "Spring Newsletter", 24, "F2")
    p.text(54, 80, "Spring Newsletter", 24, "F2")
    p.lines(54, 110, prose("Once", 4, 100))
    return [p]


def beside_lines():
    """A title that runs down in the margin, one character beside each of the lines of a text between two rules."""
    p = Page()
    p.rule(50, 90, 400, 90)
    p.cjk(60, 111, KANA[:9], 14, "J1", 15)
    for i in range(9):
        p.cjk(90, 110 + 15 * i, KANA[(5 * i) % 30:(5 * i) % 30 + 12 + 3 * (i % 3)], 10)
    p.rule(50, 250, 400, 250)
    return [p]


CASES = {"M1-two-columns": two_columns, "M2-side-box": side_box, "M3-open-table": open_table, "M4-headings": headings,
         "M5-initial": initial, "M6-turned": turned, "M18-turned-long": turned_long, "M7-odd-sizes": odd_sizes, "M8-framed-table": framed_table, "M9-drawn-letters": drawn_letters,
         "M10-running-down": running_down, "M11-set-under": set_under, "M12-titles": titles, "M13-named-sections": named_sections, "M14-numbered-notes": numbered_notes, "M15-tiers": tiers, "M16-shadow": shadow, "M17-beside-lines": beside_lines}

if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "tests/cases")
    for name, make in CASES.items():
        write(out / f"{name}.pdf", make())
