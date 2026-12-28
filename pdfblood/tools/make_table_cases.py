"""Writes the small PDFs of tests/cases/A*.pdf, which cases.py checks for the default table finder.

Text is set in Courier 10, six points a character, so that every position can be read off this file.
"""

import pathlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "tests" / "cases"


class Page:
    def __init__(self) -> None:
        self.ops: list[str] = []

    def text(self, x: float, y: float, s: str) -> None:
        s = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        self.ops.append(f"BT /F1 10 Tf {x} {y} Td ({s}) Tj ET")

    def right(self, x: float, y: float, s: str) -> None:
        self.text(x - 6 * len(s), y, s)

    def rule(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.ops.append(f"{x0} {y0} m {x1} {y1} l S")

    def shade(self, x: float, y: float, w: float, h: float) -> None:
        self.ops.append(f"0.9 0.9 1 rg {x} {y} {w} {h} re f 0 g")


def write(name: str, *pages: Page) -> None:
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    for i, page in enumerate(pages):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>"
        )
        body = "\n".join(page.ops)
        objects.append(f"<< /Length {len(body)} >>\nstream\n{body}\nendstream")
    data = b"%PDF-1.7\n"
    offsets = []
    for n, o in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{n} 0 obj\n{o}\nendobj\n".encode("latin-1")
    start = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    data += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    data += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
    (OUT / f"{name}.pdf").write_bytes(data)


def statement() -> None:
    """Figures without rules: leaders, currency signs apart, a wrapped label, a title of a group."""
    p = Page()
    p.text(358, 700, "Year ended June 30,")
    p.right(380, 685, "2024")
    p.right(480, 685, "2023")
    rows = [
        ("Revenue:", "", ""),
        ("Products ..............", "1,200", "1,100"),
        ("Services ..............", "300", "250"),
        ("Income before taxes and other", "", ""),
        ("  charges .............", "(40)", "75"),
    ]
    y = 665
    for label, a, b in rows:
        p.text(72, y, label)
        if a:
            p.right(380, y, a)
            p.right(480, y, b)
        y -= 12
    p.text(72, y, "Total")
    p.text(326, y, "$")
    p.right(380, y, "1,460")
    p.text(426, y, "$")
    p.right(480, y, "1,425")
    write("A1-statement", p)


def headings() -> None:
    """Rules across the page and under groups of headings only."""
    p = Page()
    p.rule(72, 700, 500, 700)
    p.text(230, 688, "Men")
    p.text(400, 688, "Women")
    p.rule(180, 684, 310, 684)
    p.rule(350, 684, 480, 684)
    p.text(72, 672, "Age")
    for x, s in ((230, "Number"), (310, "Share"), (400, "Number"), (480, "Share")):
        p.right(x, 672, s)
    p.rule(72, 667, 500, 667)
    for y, row in ((655, ("0-14", "120", "30.0", "118", "29.1")), (643, ("15-64", "210", "52.5", "215", "53.1")), (631, ("65+", "70", "17.5", "72", "17.8"))):
        p.text(72, y, row[0])
        for x, s in zip((230, 310, 400, 480), row[1:]):
            p.right(x, y, s)
    p.rule(72, 626, 500, 626)
    write("A2-headings", p)


def invoice() -> None:
    """A description of several lines, and totals that stand apart."""
    p = Page()
    p.shade(72, 696, 440, 16)
    for x, s in ((76, "Item"), (360, "Qty"), (440, "Price"), (508, "Amount")):
        if x == 76:
            p.text(x, 700, s)
        else:
            p.right(x, 700, s)
    y = 680
    for name, more, qty, price, amount in (("Router", ["with two aerials"], "2", "40.00", "80.00"), ("Cable", [], "10", "1.50", "15.00"), ("Support", [], "1", "99.00", "99.00")):
        p.text(76, y, name)
        p.right(360, y, qty)
        p.right(440, y, price)
        p.right(508, y, amount)
        y -= 12
        for line in more:
            p.text(76, y, line)
            y -= 12
        y -= 6
    y -= 14
    p.text(380, y, "Total")
    p.right(508, y, "194.00")
    write("A3-invoice", p)


def lists() -> None:
    """What lines up without being a table: contents, a numbered list, bullets."""
    p = Page()
    for y, (a, b) in zip(range(700, 600, -14), (("Preface", "1"), ("Methods", "3"), ("Results", "12"), ("Discussion", "20"), ("Notes", "31"), ("Index", "40"))):
        p.text(72, y, a + " " + "." * 20)
        p.right(400, y, b)
    for y, (a, b) in zip(range(560, 500, -14), (("1.", "Open the lid."), ("2.", "Pour the water."), ("3.", "Close the lid."), ("4.", "Wait."))):
        p.text(72, y, a)
        p.text(110, y, b)
    for y, b in zip(range(460, 400, -14), ("red paint", "blue paint", "a brush")):
        p.text(72, y, "*")
        p.text(110, y, b)
    write("A4-lists", p)


LEFT = ["The first column holds a text that", "fills its lines, so that the word", "which starts a line would not have", "fitted at the end of the one above", "it, and a reader goes down it."]
RIGHT = ["The second column stands beside the", "first and is read after it, for the", "gap between them runs from the top", "to the bottom of the page and there", "is nothing that ties their lines."]


def prose() -> None:
    """Two columns of text between two rules are not a table."""
    p = Page()
    p.rule(72, 720, 540, 720)
    for i in range(10):
        p.text(72, 700 - 12 * i, LEFT[i % 5])
        p.text(320, 700 - 12 * i, RIGHT[i % 5])
    p.rule(72, 570, 540, 570)
    write("A5-prose", p)


def group_rules() -> None:
    """A grid ruled only around its heading and its body."""
    p = Page()
    for y in (700, 684, 620):
        p.rule(72, y, 372, y)
    for x in (72, 172, 272, 372):
        p.rule(x, 700, x, 620)
    for y, row in ((688, ("Port", "Ships", "Tons")), (670, ("Vigo", "12", "340")), (655, ("Bilbao", "31", "980")), (640, ("Gijon", "7", "150")), (625, ("Cadiz", "15", "410"))):
        for x, s in zip((76, 176, 276), row):
            p.text(x, y, s)
    write("A6-group-rules", p)


def turned() -> None:
    """The same grid on a page to be held sideways."""
    p = Page()
    p.ops.append("0 1 -1 0 500 100 cm")
    p.rule(0, 200, 300, 200)
    p.rule(0, 184, 300, 184)
    p.rule(0, 130, 300, 130)
    for y, row in ((188, ("Port", "Ships", "Tons")), (170, ("Vigo", "12", "340")), (155, ("Bilbao", "31", "980")), (140, ("Gijon", "7", "150"))):
        p.text(4, y, row[0])
        p.right(180, y, row[1])
        p.right(290, y, row[2])
    write("A7-turned", p)


def two_pages() -> None:
    pages = []
    for n, rows in enumerate(([("Ann", "10"), ("Bob", "20"), ("Cyd", "35")], [("Dan", "41"), ("Eve", "57"), ("Fay", "60")])):
        p = Page()
        p.text(72, 750, "Members and points")
        top = 100 if n == 0 else 700
        for x in (72, 200, 300):
            p.rule(x, top, x, top - 45)
        for i in range(4):
            p.rule(72, top - 15 * i, 300, top - 15 * i)
        for i, (a, b) in enumerate(rows):
            p.text(76, top - 12 - 15 * i, a)
            p.right(290, top - 12 - 15 * i, b)
        p.text(300, 30, str(n + 1))
        pages.append(p)
    write("A8-two-pages", *pages)


def separate() -> None:
    """Two tables with the same columns, parted by a sentence."""
    p = Page()
    y = 700
    for part in (("Paid in 2023 by each of the towns:", (("Lugo", "10", "12"), ("Soria", "14", "9"), ("Teruel", "3", "5"))), ("Paid in 2024 by each of the towns:", (("Lugo", "11", "13"), ("Soria", "15", "8"), ("Teruel", "4", "6")))):
        p.text(72, y, part[0])
        y -= 16
        for a, b, c in part[1]:
            p.text(72, y, a)
            p.right(200, y, b)
            p.right(260, y, c)
            y -= 12
        y -= 4
    write("A9-separate", p)


def one_column() -> None:
    """Several texts on a line of a region with one column; this once read past its only column."""
    p = Page()
    p.text(192, 704, "question:  Rents are low.  true, false, or both?")
    p.text(192, 692, "answer:")
    p.rule(72, 687, 540, 687)
    p.text(72, 674, "Target completion")
    p.text(192, 674, "false")
    write("A10-one-column", p)


def boxed_headings() -> None:
    """A ruled heading with a line of its own for each column, and a corner that no rule closes."""
    p = Page()
    p.rule(172, 720, 412, 720)
    p.rule(172, 720, 172, 600)
    p.rule(412, 720, 412, 600)
    p.text(82, 704, "Income")
    p.text(222, 708, "Number of children")
    for i, n in enumerate(("0", "1", "2", "3")):
        p.text(199 + 60 * i, 692, n)
    p.rule(72, 684, 412, 684)
    p.rule(72, 684, 72, 600)
    for i, row in enumerate((("$100", "85", "442", "731", "823"), ("$200", "81", "443", "732", "824"), ("$300", "78", "444", "733", "825"), ("$400", "74", "445", "734", "826"))):
        y = 670 - 18 * i
        p.text(82, y, row[0])
        for k, v in enumerate(row[1:]):
            p.right(214 + 60 * k, y, v)
    p.rule(72, 600, 412, 600)
    write("A11-boxed-headings", p)


def pairs() -> None:
    """Two headings a space apart, each over its own column of figures."""
    p = Page()
    p.rule(72, 716, 420, 716)
    p.text(76, 704, "Model")
    p.text(200, 704, "First")
    p.text(320, 704, "Second")
    p.text(191, 690, "MSE MAE")
    p.text(311, 690, "MSE MAE")
    p.rule(72, 685, 420, 685)
    for i, row in enumerate((("24", ".09", ".24", ".10", ".25"), ("48", ".15", ".31", ".16", ".32"), ("96", ".18", ".34", ".20", ".37"))):
        y = 672 - 14 * i
        for x, v in zip((76, 191, 215, 311, 335), row):
            p.text(x, y, v)
    p.rule(72, 638, 420, 638)
    write("A12-pairs", p)


def parts() -> None:
    """A statement ruled in two parts, cut at the title of its second group."""
    p = Page()
    y = 700
    for part in ((("", "2024", "2023"), ("Sales", "98", "91"), ("Services", "22", "19"), ("Gross margin", "40", "38")), "Expenses:", (("Research", "7", "6"), ("Rent", "6", "5"), ("Total", "13", "11"))):
        if isinstance(part, str):
            p.text(76, y - 12, part)
            y -= 16
            continue
        for x in (72, 200, 260, 320):
            p.rule(x, y, x, y - 16 * len(part))
        for i in range(len(part) + 1):
            p.rule(72, y - 16 * i, 320, y - 16 * i)
        for a, b, c in part:
            p.text(76, y - 12, a)
            p.right(250, y - 12, b)
            p.right(310, y - 12, c)
            y -= 16
    write("A13-parts", p)


def tariff() -> None:
    """Items set apart inside one ruled cell, their prices of several lines at mid-height."""
    p = Page()
    for x in (72, 320, 520):
        p.rule(x, 720, x, 560)
    for y in (720, 700, 580, 560):
        p.rule(72, y, 520, y)
    p.text(80, 706, "Service")
    p.text(330, 706, "Fee")
    p.text(80, 686, "1. Statements")
    p.text(92, 662, "Up to six months")
    p.text(330, 668, "0.02 for each entry,")
    p.text(330, 656, "7.50 at least")
    p.text(92, 630, "Up to one year")
    p.text(330, 636, "0.02 for each entry,")
    p.text(330, 624, "10.00 at least")
    p.text(92, 598, "Older ones")
    p.text(330, 604, "0.03 for each entry,")
    p.text(330, 592, "15.00 at least")
    p.text(80, 566, "2. Cards")
    p.text(330, 566, "20.00")
    write("A14-tariff", p)


def repeated() -> None:
    """The headings come again under the title of another part: two tables."""
    p = Page()
    y = 700
    for title, rows in (("Markets", (("Friday", "50.00", "52.00"), ("Saturday", "57.00", "59.00"))), ("Gardens", (("Key", "23.30", "24.50"), ("Water", "17.00", "17.90")))):
        for x, t in zip((72, 250, 350), (title, "Last year", "This year")):
            p.text(x, y, t)
        for a, b, c in rows:
            y -= 14
            p.text(72, y, a)
            p.text(250, y, b)
            p.text(350, y, c)
            p.rule(72, y - 4, 420, y - 4)
        y -= 14
    write("A15-repeated", p)


def order_form() -> None:
    """A blank form, and a table beyond the edge of the page that nobody sees."""
    p = Page()
    for i in range(4):
        p.rule(72, 700 - 20 * i, 372, 700 - 20 * i)
    for x in (72, 172, 272, 372):
        p.rule(x, 700, x, 640)
    for x, t in ((76, "Item"), (176, "Quantity"), (276, "Price")):
        p.text(x, 686, t)
    for i, row in enumerate((("Hidden", "1", "2"), ("Rows", "3", "4"), ("Here", "5", "6"))):
        for x, t in zip((72, 200, 300), row):
            p.text(x, -100 - 14 * i, t)
    write("A16-order-form", p)


def side_bar() -> None:
    """A letter beside a shaded bar of names, on a page that is painted from edge to edge."""
    p = Page()
    p.shade(0, 0, 440, 792)
    p.shade(440, 0, 172, 792)
    y = 700
    names = iter(("PRESIDENT", "ANN LEE", "", "TRUSTEES", "BOB HILL", "CYD MOON", "DAN FORD", "", "CLERK", "EVE KING", "", "Meetings are", "held the first", "Thursday of", "the month", "", "Office hours", "Monday to", "Friday"))
    for part in range(5):
        for k in range(4 + part % 2):
            p.text(50, y, ("We are glad to tell you that the bridge will be open again in", "the spring, and that the works in the park went on all winter", "without a day of rest for those who had to do them in the snow")[k % 3])
            name = next(names, "")
            if name:
                p.text(526 - 3 * len(name), y - 5, name)
            y -= 13
        y -= 13
    write("A17-side-bar", p)


def framed_list() -> None:
    """The items of one list, set in two columns inside a frame."""
    p = Page()
    p.rule(60, 720, 480, 720)
    p.rule(60, 520, 480, 520)
    p.rule(60, 720, 60, 520)
    p.rule(480, 720, 480, 520)
    words = "Attempt Amphibian Aim Not To Scorch Nonsense Crocodiles Game Educated Wolf Mangers Tug Den Conger Negative Oath Gamble Own City Dish How Legal Traders Tongue Close Allow Scraps".split()
    for i, w in enumerate(words):
        p.text(70 + 210 * (i // 14), 704 - 13 * (i % 14), f"{i + 1}. {w}")
    write("A18-framed-list", p)


for case in (statement, headings, invoice, lists, prose, group_rules, turned, two_pages, separate, one_column, boxed_headings, pairs, parts, tariff, repeated, order_form, side_bar, framed_list):
    case()
