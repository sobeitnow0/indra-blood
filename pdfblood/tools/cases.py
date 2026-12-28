"""Regression cases: small PDFs in tests/cases/, each with what it must give by default and, where it
differs, with `--compat pdfplumber`.

  cases.py            run all
  cases.py NAME       run the cases whose name contains NAME
"""

import json
import os
import pathlib
import subprocess
import sys
import unicodedata
from collections import Counter

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from processes import BIN, ROOT

CASES = ROOT / "tests" / "cases"
COMPAT = ["--compat", "pdfplumber"]

failures: list[str] = []
passed = 0


def run(name: str, *args: str, password: str | None = None) -> tuple[int, str, str]:
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
    if password is not None:
        env["PDFBLOOD_PASSWORD"] = password
    p = subprocess.run([BIN, *args, str(CASES / f"{name}.pdf")], capture_output=True, timeout=30, env=env)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def check(label: str, condition: bool, detail: object) -> None:
    global passed
    if condition:
        passed += 1
    else:
        failures.append(f"{label}: {str(detail)[:400]}")


def page(name: str, command: str, *args: str, password: str | None = None, status: int = 0) -> dict:
    code, out, err = run(name, command, "--json", *args, password=password)
    check(f"{name} {command} {' '.join(args)} status", code == status, (code, err))
    try:
        return json.loads(out)["pages"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        check(f"{name} {command} output", False, (code, out, err))
        return {}


def text(name: str, default: str, compat: str | None = None, *, status: int = 0, error: str | None = None) -> None:
    got = page(name, "text", status=status)
    check(f"{name} text", got.get("text") == default, got)
    if error:
        check(f"{name} error", got.get("error", {}).get("code") == error, got)
    if compat is not None:
        got = page(name, "text", *COMPAT, status=status)
        check(f"{name} compat text", got.get("text") == compat, got)


def chars(name: str, expected: list, compat: bool = False, status: int = 0) -> None:
    """`expected` holds (text, x0, x1) or (text, x0, x1, top) per character."""
    got = page(name, "chars", *(COMPAT if compat else []), status=status).get("chars", [])
    same = len(got) == len(expected) and all(
        c["text"] == e[0]
        and abs(c["x0"] - e[1]) < 0.01
        and abs(c["x1"] - e[2]) < 0.01
        and (len(e) < 4 or abs(c["top"] - e[3]) < 0.01)
        for c, e in zip(got, expected)
    )
    check(f"{name} {'compat ' if compat else ''}chars", same, got)


def tables(name: str, default: list, compat: list, *args: str) -> None:
    got = page(name, "tables", *args)
    check(f"{name} tables", got.get("tables") == default, got)
    got = page(name, "tables", *args, *COMPAT)
    check(f"{name} compat tables", got.get("tables") == compat, got)


def page_text_cases() -> None:
    """What a reader of the page would copy: lines, layers, scripts, accents, fonts that say little, order."""
    text("Y1-overlaid", "Digestion of food\nLack of vitamins\nMURDER, drug use", "DLiagceks toiof nv itoafm foinosd\nMUR DER, d rug use")
    text("Y2-baselines", "Total due today\nfor 21 = 30 and more", "Total\ndue today\nfor 21 30 and more\n=")
    text("Y3-drop-capital", "Despite the noise most of them\nhave one sad message to give\nand they go on to give it.", "D\nespite the noise most of them\nhave one sad message to give\nand they go on to give it.")
    text("Y4-accents", "Röntgen André", "Ro¨ntgen Andre´")
    text("Y5-right-to-left", "שלם (עב) 12.5 שלום\nسلاם", "םולש 12.5 (בע) םלש\nםﻻﺳ")
    text("Y6-bitmap-font", "process of modification", "process of modi(cid:12)cation")
    text("Y7-usual-order", "the wind blows from a cold land", "(cid:87)(cid:75)(cid:72)(cid:3)(cid:90)(cid:76)(cid:81)(cid:71)(cid:3)(cid:69)(cid:79)(cid:82)(cid:90)(cid:86)(cid:3)(cid:73)(cid:85)(cid:82)(cid:80)(cid:3)(cid:68)(cid:3)(cid:70)(cid:82)(cid:79)(cid:71)(cid:3)(cid:79)(cid:68)(cid:81)(cid:71)")
    text("Y8-two-columns", "A title over both of the columns\nThe first column starts here and\ngoes on for a few more lines of\nplain text that a reader takes in\nfrom top to bottom before going\nover to the other side of the page\nand only then does the reader come\nto the second column, whose lines\nare set a little lower than those\nof the first one, as often happens\nwhen a heading takes some room.", "A title over both of the columns\nThe first column starts here and\nand only then does the reader come\ngoes on for a few more lines of\nto the second column, whose lines\nplain text that a reader takes in\nare set a little lower than those\nfrom top to bottom before going\nof the first one, as often happens\nover to the other side of the page\nwhen a heading takes some room.")
    text("Y9-tables", "Delivery\nWithin ten days after\nthe order was placed\nPayment\nOn the last day of the\nmonth of the invoice\nRent 1 200.00 1 150.00\nHeat 310.50 295.10\nWater 88.00 91.75\nTotal 1 598.50 1 536.85", "Delivery Within ten days after\nthe order was placed\nPayment On the last day of the\nmonth of the invoice\nRent 1 200.00 1 150.00\nHeat 310.50 295.10\nWater 88.00 91.75\nTotal 1 598.50 1 536.85")
    text("Y10-code-names", "Saint Paul wrote it", "(cid:1)(cid:2)(cid:3)(cid:4)(cid:5)(cid:6)(cid:7)(cid:2)(cid:8)(cid:9)(cid:6)(cid:10)(cid:11)(cid:12)(cid:5)(cid:13)(cid:6)(cid:3)(cid:5)")
    text("Y11-spread", "this page\na line that runs over the edge of the page", "this page the other page\na line that runs over the edge of the page")
    text("Y12-kerned-space", "water, electricity and gas are all in here\nbeads that commemorate", "water, electr icity and gas are all in here\nbeadsthatcommemorate")
    # the heading under the left list starts a new block after a blank line: it does not run on from beside the right list
    text("Y13-heading-under-list", "City & Community\nCultural Geographies\nEconomic Geography\nEnvironment & Planning\nEuropean Planning Studies\nGeoForum\nGeographical Analysis\nGeographical Perspectives\nGeographical Review\nInternational Journal of Urban and\nRegional Research\nJournal of Health & Place\nJournal of Planning Education\nSociety & Space\nSocial & Cultural Geography\nTheory, Culture, Society\nTijdschrift voor Economische\nen Sociale Geografie\nTown Planning Review\nTransactions, Institute of\nBritish Geographers\nUrban Affairs Review\nUrban Geography\nUrban Studies\nSocial Service Review\nBerkeley Planning Journal\nReviewer for Proposals Submitted to:\nEuropean Research Council Advanced Awards\nU.S. National Science Foundation (Committees on Geography and Regional Science).\nOntario Mental Health Foundation.", "City & Community Society & Space\nCultural Geographies Social & Cultural Geography\nEconomic Geography Theory, Culture, Society\nEnvironment & Planning Tijdschrift voor Economische\nEuropean Planning Studies en Sociale Geografie\nGeoForum Town Planning Review\nGeographical Analysis Transactions, Institute of\nGeographical Perspectives British Geographers\nGeographical Review Urban Affairs Review\nInternational Journal of Urban and Urban Geography\nRegional Research Urban Studies\nJournal of Health & Place Social Service Review\nJournal of Planning Education Berkeley Planning Journal\nReviewer for Proposals Submitted to:\nEuropean Research Council Advanced Awards\nU.S. National Science Foundation (Committees on Geography and Regional Science).\nOntario Mental Health Foundation.")
    # labels that wrap fill their narrow column, but each starts where what it names starts: rows
    text("Y14-wrapped-labels", "6. Accidental release measures\nPersonal precautions, protective Keep unnecessary personnel away. For personal protection, see section 8 of the sheet.\nequipment and emergency\nprocedures\nMethods and materials for Stop the flow of material, if this is without risk. Following recovery, flush area with water.\ncontainment and cleaning up For waste disposal, see section 13 of the sheet.\nEnvironmental precautions Avoid discharge into drains, water courses or onto the ground.\n7. Handling and storage\nPrecautions for safe handling Observe good industrial hygiene practices.\nConditions for safe storage, Store in original tightly closed container. Store away from incompatible materials, see Section 10\nincluding any incompatibilities of the sheet.", "6. Accidental release measures\nPersonal precautions, protective Keep unnecessary personnel away. For personal protection, see section 8 of the sheet.\nequipment and emergency\nprocedures\nMethods and materials for Stop the flow of material, if this is without risk. Following recovery, flush area with water.\ncontainment and cleaning up For waste disposal, see section 13 of the sheet.\nEnvironmental precautions Avoid discharge into drains, water courses or onto the ground.\n7. Handling and storage\nPrecautions for safe handling Observe good industrial hygiene practices.\nConditions for safe storage, Store in original tightly closed container. Store away from incompatible materials, see Section 10\nincluding any incompatibilities of the sheet.")
    # shading on every other row is no grid of cells: the plain rows between stay in their places
    text("Y15-shaded-rows", "18 124.55 96 type 0\n19 131.55 97 type 1\n20 138.55 98 type 2\n21 145.55 99 type 3\n22 152.55 100 type 4\n23 159.55 101 type 5\n24 166.55 102 type 6\n25 173.55 103 type 7", "18 124.55 96 type 0\n19 131.55 97 type 1\n20 138.55 98 type 2\n21 145.55 99 type 3\n22 152.55 100 type 4\n23 159.55 101 type 5\n24 166.55 102 type 6\n25 173.55 103 type 7")
    # an answer just across the gutter, much closer than the columns stand apart, belongs to its question
    text("Y16-answer-across", "Date : ________________\nBusiness License # ______________\nBusiness Information:\nName: ______________________\nStreet: _____________________\nTelephone: __________________\nPermit #_________________\nApplicant License # ______________\nProperty Owner Information:\nName: ______________________\nStreet: _____________________\nTelephone: __________________\nPhoto I.D. required / Copy of the Photo I.D. is attached: YES ____ NO ____\nBuilding Type:", "Date : ________________ Permit #_________________\nBusiness License # ______________ Applicant License # ______________\nBusiness Information: Property Owner Information:\nName: ______________________ Name: ______________________\nStreet: _____________________ Street: _____________________\nTelephone: __________________ Telephone: __________________\nPhoto I.D. required / Copy of the Photo I.D. is attached: YES ____ NO ____\nBuilding Type:")
    # a large title shares a baseline with a line of the column beside it, under that column's heading:
    # words side by side in two lines do not lie on each other, and the title is no overlaid text
    text("Y17-title-beside-column", "Sense of Space\nClock Machine\nListen to the song\nSense of Space from the\nnew record, played by\nthe band in the studio.\nClock Machine\nwas founded at the end of\nthe year by four friends\nwho play rock with a\nlittle funk in it. The band\nwon the main prizes at\nthe festival of young\nbands and at the contest\nof rock groups, and later\nplayed at the summer\nfestival by the sea.", "Sense of Space\nClock Machine\nwas founded at the end of\nthe year by four friends\nwho play rock with a\nClock Machine\nlittle funk in it. The band\nwon the main prizes at\nListen to the song the festival of young\nSense of Space from the bands and at the contest\nnew record, played by of rock groups, and later\nthe band in the studio. played at the summer\nfestival by the sea.")


def review_cases() -> None:
    got = page("D1-tie", "words", *COMPAT).get("words", [])
    check("D1 words", [(w["text"], w["x0"], w["x1"]) for w in got][:1] == [("sjpe", 104.64, 110.77199999999999)] and got[1]["x0"] == 113.772, got)
    code, out, _ = run("D1-tie", "info")
    check("D1 page size", code == 0 and '"width":595.32,"height":841.92' in out, out)
    text("D1-tie", "sjpe u", "sjpe u")
    text("D2-vertical-cmap", "安按", "安\n按")
    chars("D3-null-descendant", [("(cid:0)", 72, 72), ("⛳", 72, 72)])
    chars("D4-form-cm", [("s", 72, 78, 82.48), ("t", 78, 81.34, 82.48), ("a", 81.34, 88.01, 82.48), ("y", 88.01, 94.01, 82.48), ("s", 94.01, 100.01, 82.48)])
    chars("D4-form-cm", [("s", 72, 78), ("t", 78, 81.34), ("a", 81.34, 88.01), ("y", 88.01, 94.01), ("s", 94.01, 100.01)], compat=True)
    for depth, status, least in ((30, 0, 30), (600, 6, 512)):
        # characters, not text: some of these forms draw on the same spot
        got = page(f"D5-forms-{depth}", "chars", status=status)
        count = sum(c["text"] == "a" for c in got.get("chars", []))
        check(f"D5 {depth}", count >= least, count)
        check(f"D5 {depth} error", got.get("error", {}).get("code") == (None if status == 0 else "limit_exceeded"), got.get("error"))
    tables("D6-csv-empty-row", [[["top"], [""]]], [[["top"], [""]]], "--strategy", "lines")
    code, out, _ = run("D6-csv-empty-row", "tables", "--csv", "--strategy", "lines")
    check("D6 csv", (code, out) == (0, 'top\n""\n'), out)
    for name, password in (("D7-password-latin1", "contrase\u00f1a"), ("D7-password-pdfdoc", "pass\u20ac")):
        got = page(name, "text", password=password)
        check(name, got.get("text") == "opened with the password", got)
        code, out, err = run(name, "text")
        check(f"{name} without password", code == 5 and out == "" and "error[encrypted]" in err, (code, err))
        code, out, err = run(name, "text", password="\udcff\udcfe")
        check(f"{name} odd password", code == 5 and "does not open" in err, (code, err))
    for length in ("7", "-8"):
        code, out, err = run(f"D8-length-{length}", "text")
        check(f"D8 {length}", code == 4 and "error[invalid_pdf]" in err, (code, err))
    text("D9-broken-prev", "the newer section is enough", "the newer section is enough")
    _, _, err = run("D9-broken-prev", "text")
    check("D9 warning", "read by scanning" in err, err)


def working_cases() -> None:
    got = page("C1-resync", "chars").get("chars", [])
    check("C1", "".join(c["text"] for c in got) == "中A", got)
    got = page("C2-long-tj", "chars").get("chars", [])
    check("C2", len(got) == 30000, len(got))
    got = page("C3-deep-q", "chars").get("chars", [])
    check("C3", bool(got) and got[0]["x0"] == 72.0, got[:1])
    text("C4-unreadable-font", "x", status=6, error="damaged_stream")
    widths = {"a": 0.5, "b": 0.0012 * 1000, "c": 0.3}
    got = page("C5-odd-numbers", "chars", *COMPAT).get("chars", [])
    check("C5", [round(c["x1"] - c["x0"], 4) for c in got] == [6.0, 0.0144, 0.0036] * 2, [c["x1"] - c["x0"] for c in got])
    text("C6-double-spaces", "a a   z   a", "a a   z   a")
    text("C7-truncated-flate", "first line", "first line", status=6, error="damaged_stream")


def better_cases() -> None:
    text("R5-short-length", "first line\nsecond line")
    # pdfplumber cuts the content at the wrong length and says nothing; here the cut is said
    got = page("R5-short-length", "text", *COMPAT, status=6)
    check("R5 compat is not silent", got.get("text") == "" and got["error"]["code"] == "damaged_stream", got)
    text("R6-offsets-off-by-one", "first line\nsecond line")
    _, _, err = run("R6-offsets-off-by-one", "text")
    check("R6 warning", "read by scanning" in err, err)
    text("R7-damaged-update", "new revision", "old revision")
    code, out, _ = run("R9-untyped-page", "info")
    check("R9", code == 0 and json.loads(out)["page_count"] == 2, out)
    code, out, err = run("R9-untyped-page", "info", *COMPAT)
    check("R9 compat is not silent", code == 6 and "page tree" in err, (code, err))
    chars("F4-base14-widths", [("A", 72, 84), ("B", 84, 96)])
    chars("F4-base14-widths", [("A", 72, 80.004), ("B", 80.004, 88.008)], compat=True)
    chars("F5-no-widths", [("A", 72, 78), ("B", 78, 84), ("C", 84, 90)])
    chars("F5-no-widths", [("A", 72, 72), ("B", 72, 72), ("C", 72, 72)], compat=True)
    _, _, err = run("F5-no-widths", "chars")
    check("F5 flagged", "widths" in err, err)
    got = page("F6-missing-font", "chars", status=6)
    check("F6", [c["text"] for c in got.get("chars", [])] == ["A", "B"] and got["chars"][0]["x1"] > 72 and "Nope" in got["error"]["message"], got)
    text("F7-form-inherits-font", "inherited", "")
    text("F8-embedded-cmap", "XY")
    got = page("F8-embedded-cmap", "text", *COMPAT, status=6)
    check("F8 compat is not silent", got.get("text") == "" and got["error"]["code"] == "unsupported_feature", got)
    text("F9-unknown-escape", "aqb", "ab")
    text("F10-odd-hex", "AB@", "AB(cid:4)")
    text("F11-char-spacing", "A B C D", "A BC D")
    chars("F11-char-spacing", [("A", 72, 78.67), ("B", 83.67, 90.34), ("C", 95.34, 102.56), ("D", 107.56, 114.78)])
    chars("G1-offset-mediabox", [("A", 50, 56.67, 84.07)])
    chars("G1-offset-mediabox", [("A", 150, 156.67, -15.93)], compat=True)
    chars("G2-swapped-mediabox", [("A", 72, 78.67, 84.07)])
    chars("G2-swapped-mediabox", [("A", -540, -533.33, 876.07)], compat=True)
    text("G3-outside-cropbox", "cropped away", "cropped away")
    _, _, err = run("G3-outside-cropbox", "text")
    check("G3 flagged", "outside the crop box" in err, err)
    text("W1-empty-unicode", "a c", "a  c")
    got = page("W1-empty-unicode", "words").get("words", [])
    check("W1 words", [w["text"] for w in got] == ["a", "c"], got)
    text("W2-fake-bold", "Total", "TToottaall")
    text("W3-rotated-90", "Total", "latoT")
    text("W4-rotated-180", "Total", "latoT")
    text("W5-small-print", "hello world", "helloworld")
    text("W6-letter-spaced", "BIG", "B I G")
    text("W7-subscript", "H2O", "H O\n2")
    # two lines on either side are as likely the rows of a table: Y8 has columns
    text("W8-columns", "left one right one\nleft two right two", "left one right one\nleft two right two")


def damaged_cases() -> None:
    # reading /Length has the file scanned again, which leaves fewer objects than the one being read
    # (the object is there only for whoever has its offset, so the scan says that one lost its beginning)
    text("X1-rescan-shrinks", "mid-line", status=6)
    # a ToUnicode map that does not inflate: both pages that use the font say so
    for number in ("1", "2"):
        got = page("X2-damaged-tounicode", "text", "--pages", number, status=6)
        check(f"X2 page {number}", got.get("error", {}).get("code") == "damaged_stream", got)


def layout_cases() -> None:
    # spaced dashes, tracked letters beside plain cells, a mark over a letter, small figures under a word,
    # justified Japanese, a tall bracket beside a line
    text("X3-word-gaps", "- 17 -\nNorway NO 1875.0 Tracked\nab\u0303cd\nTotal\n12\n\u4e00\u4e01\u4e02\u4e03\u4e04\u4e05\u4e06\n- small line\n{")
    # rows of figures with a wide gap are rows, not two columns of prose
    got = page("X4-figure-columns", "text")
    check("X4", got.get("text", "").split("\n")[0] == "0.25 22.50 33.75 44.00 55.25 66.50 71.00 82.25 93.50 14.75 25.00 36.0", got)


def review_fix_cases() -> None:
    # a byte that cannot continue a code is read again, not dropped with the bytes before it
    text("V1-resync-utf8", "ABC\nAB", "ABC\nB")
    text("V2-resync-embedded", "AB\nCD")
    # whatever a page uses and cannot be read: what there is comes out, and the loss is said
    for name, kept in (
        ("V3-dangling-font", "(cid:0)+(cid:0)H(cid:0)D"),
        ("V4-dangling-xobject", "before\nafter"),
        ("V5-untyped-xobject", "before\nafter"),
        ("V6-checksum", "checked"),
        ("V8-garbled-page", ""),
        ("V9-zeroed-content", "keptgone"),
        ("V10-unclosed-text", "half"),
        ("V11-cut-stream", "first"),
    ):
        text(name, kept, status=6, error="damaged_stream")
    text("V7-checksum-good", "checked")
    # a superscript over a subscript stays on two lines
    text("V12-stacked-scripts", "A = w(k-1) 2m-2k + 1")
    # a footnote marker is a word of its own; an exponent and a subscript are not
    text("V13-footnote-markers", "mus\u00e9e 387 here\nnear 12\nm2\nH2O")
    # marks of a chart's grid are not scripts of the label they run along
    text("V14-grid-marks", "RATE\nI I I")
    # two Japanese characters half a size apart are one label; a whole size apart they are two
    text("V15-cjk-label", "\u7dcf\u6570\n\u7dcf\u6570\n\u7dcf \u6570")


def inspect_cases() -> None:
    # a scan under a fax header and a stamp: enough characters to look like a text page, none of them on the picture
    got = page("V16-scan-fax-header", "inspect")
    check("V16 needs OCR", got.get("needs_ocr") is True and got.get("characters") == 137, got)
    check("V16 large image", got.get("large_images") == [{"coverage": 1.0, "characters": 137, "type": "grey"}], got)


def reasons(got: dict) -> list[str]:
    return [area["reason"] for area in got.get("ocr_areas", [])]


def look_cases() -> None:
    """Writing that only pictures, shapes and annotations have (tools/gen_picture_cases.py)."""
    for name in ("S1-look-jpeg", "S2-look-progressive", "S3-look-jpeg2000", "S4-look-fax", "S5-look-jbig2"):
        got = page(name, "inspect", "--look")
        check(f"{name} finds the writing", reasons(got) == ["picture_text"], got)
        # the lines stand from 82 to about 490 across and 190 to 450 down
        x0, top, x1, bottom = got["ocr_areas"][0]["box"] if got.get("ocr_areas") else (0, 0, 0, 0)
        check(f"{name} box", 70 < x0 < 95 and 185 < top < 225 and 380 < x1 < 520 and 420 < bottom < 490, got)
    got = page("S6-look-photograph", "inspect", "--look")
    check("S6 no writing", got.get("needs_ocr") is False, got)
    got = page("S10-look-logo", "inspect", "--look")
    check("S10 a logo with its slogan", got.get("needs_ocr") is False, got)
    got = page("S11-look-clippings", "inspect", "--look")
    x0, top, x1, bottom = got["ocr_areas"][0]["box"] if got.get("ocr_areas") else (0, 0, 0, 0)
    check("S11 clippings count together", reasons(got) == ["picture_text"] and len(got["ocr_areas"]) == 1 and 185 < top < 215 and 380 < bottom < 415, got)
    got = page("S12-look-hidden", "inspect", "--look")
    check("S12 a stencil hides it", got.get("needs_ocr") is False, got)
    got = page("S12-look-shown", "inspect", "--look")
    check("S12 a stencil shows it", reasons(got) == ["picture_text"], got)
    got = page("S7-layer-usable", "inspect", "--look")
    check("S7 a sound layer is enough", got.get("text_layer") == "usable" and got.get("needs_ocr") is False, got)
    for option in ([], ["--look"]):
        got = page("S7-layer-poor", "inspect", *option)
        check("S7 a noisy layer", got.get("text_layer") == "poor" and "poor_layer" in reasons(got), got)
        got = page("S8-drawn-text", "inspect", *option)
        check("S8 drawn text", got.get("kind") == "scan" and reasons(got) == ["drawn_text"], got)
        got = page("S9-annotation-text", "inspect", *option)
        check("S9 read, so nothing to send", reasons(got) == [] and got.get("characters", 0) > 30, got)
        got = page("S9-annotation-text", "inspect", "--compat", "annotations", *option)
        check("S9 not read, so said", reasons(got) == ["annotation_text"] and got["ocr_areas"][0]["box"] == [72.0, 192.0, 472.0, 292.0], got)


def annotation_cases() -> None:
    """Text that annotations and form fields show (tools/gen_annotation_cases.py)."""
    text("N1-filled-form", "Name: Ada Lovelace\nCity: London\nSigned below.", "Name:\nCity:\nSigned below.")
    off = page("N1-filled-form", "text", "--compat", "annotations")
    check("N1 one rule turns it off", off.get("text") == "Name:\nCity:\nSigned below.", off)
    words = [w["text"] for w in page("N1-filled-form", "words").get("words", [])]
    check("N1 words", words == ["Name:", "Ada", "Lovelace", "City:", "London", "Signed", "below."], words)
    code, out, err = run("N1-filled-form", "markdown")
    check("N1 markdown", code == 0 and "Ada Lovelace" in out and out.count("London") == 1, (code, out, err))
    text("N2-flags", "Page.\nprinted\nknown", "Page.")
    text("N3-states", "Page.\nchosen\nnot chosen", "Page.")
    got = page("N4-matrix", "chars").get("chars", [])
    boxes = {c["text"]: [round(c[k], 1) for k in ("x0", "top", "x1", "bottom")] for c in got}
    # twice 10 points: U starts 20 above the foot of the rectangle and goes up
    check("N4 a quarter turn", boxes.get("U", [0] * 4)[3] == 372.0 and boxes["U"][0] >= 300 and boxes["U"][2] <= 340 and boxes["P"][3] < boxes["U"][3], boxes)
    check("N4 moved box", boxes.get("m", [0])[0] == 82.0, boxes)
    text("N5-nested", "Page.\nSigned by Grace", "Page.")
    check("N6 compat", page("N6-no-appearance", "text", *COMPAT).get("text") == "One:\nTwo:\nThree:\nFour:", "")
    got = page("N6-no-appearance", "text").get("text", "")
    check("N6 values stand beside their labels", got.startswith("One: typed\nTwo: inherited\nThree: Great Britain\n"), got)
    check("N6 lines, other letters and notes", all(got.split("\n").count(row) == 1 for row in ("second line", "Z\u00fcrich", "a free note")) and "first line" in got, got)
    check("N6 passwords and hidden values stay out", "secret" not in got and "hidden" not in got, got)
    code, out, err = run("N6-no-appearance", "text")
    check("N6 is said", code == 0 and "6 form values or notes without text in their appearance" in err, (code, err))
    text("N7-repeats", "Name: only once\nflattened", "Name:\nflattened")
    text("N8-rotated-page", "Label: sideways", "Label:")
    tables("N9-table", [[["apples", "12"], ["pears", "34"]]], [[["apples", ""], ["pears", ""]]])
    text("N10-damaged", "Name: kept\nAfter.", status=6, error="damaged_stream")
    text("N11-odd-boxes", "Page.\nno box\nonce", status=6, error="damaged_stream")
    got = page("N11-odd-boxes", "text", *COMPAT)
    check("N11 compat does not look", got.get("text") == "Page.", got)
    text("N12-marks", "Marked words\nand a link.", "Marked words\nand a link.")
    tables("N12-marks", [], [])
    text("N13-stamp", "Page.\nAPPROVED", "Page.")
    code, out, err = run("N13-stamp", "markdown")
    check("N13 white letters on their ground", "APPROVED" in out, out)
    got = page("N13-stamp", "inspect")
    text("N14-too-long", "Page.\n012345678 next", "Page.")
    code, out, err = run("N14-too-long", "text")
    check("N14 is said", code == 0 and "7 characters of form fields or notes lie outside their box" in err, err)
    # values in columns, and in a table without rules, stand where the page shows them
    _, out, _ = run("N15-columns", "text")
    check("N15 columns", "say\nTenant: Ada Lovelace\nline to" in out and "say\nLandlord: Charles Babbage\nline to" in out and out.index("Landlord") > out.rindex("Tenant") + 200, out)
    rows = [["Room", "Rent", "Paid"], ["Kitchen", "120", "yes"], ["Attic", "75", "no"], ["Cellar", "40", "yes"]]
    check("N15 table", page("N15-columns", "tables").get("tables") == [rows], page("N15-columns", "tables"))
    _, out, _ = run("N15-columns", "markdown")
    check("N15 markdown", "| Kitchen | 120 | yes |" in out and "Tenant: Ada Lovelace line to" in out, out)
    check("N13 a picture in a stamp", got.get("images") == 1 and got.get("ocr_areas") == [], got)


def markdown_cases() -> None:
    code, out, err = run("V17-markdown", "markdown")
    check("V17 status", code == 0, (code, err))
    headings = [line for line in out.splitlines() if line.startswith("#")]
    check("V17 only the title is a heading", headings == ["# A Real Title"], headings)
    check("V17 section mark", "\n\n* * *\n\n" in out, out)
    check("V17 hidden text", "invisible" not in out and "white words" not in out, out)
    entry = "continued on an indented line that also reaches the right hand margin here, and ends."
    check("V17 references stay whole", sum(row.startswith(who) and row.endswith(entry) for row in out.splitlines() for who in ("Adams", "Brown", "Clark", "Davis", "Evans")) == 5, out)
    code, out, err = run("V18-dense-form", "markdown")
    rows = [f"Left box {i}{k}: name of the taxpayer and address Right box {i}{k}: identifying number of the spouse" for i in range(3) for k in range(11)]
    check("V18 a form is read box by box, row by row", code == 0 and all(r in out.split("\n\n") for r in rows), (code, out[:200], err))
    layout_model_cases()


def blocks(name: str) -> list[str]:
    code, out, err = run(name, "markdown")
    check(f"{name} status", code == 0, (code, err))
    return out.strip().split("\n\n")


def in_order(name: str, out: list[str], starts: list[str]) -> None:
    """Each block starts as said, one after the other, and there are no more."""
    got = [b[:len(s)] for b, s in zip(out, starts)]
    check(f"{name} order", got == starts and len(out) == len(starts), [b[:40] for b in out])


def layout_model_cases() -> None:
    # two columns: the title across, the left column, the right one, then the note; levels hold on every page
    out = blocks("M1-two-columns")
    want: list[str] = []
    for n in (1, 2, 3):
        want += [f"<!-- page {n} -->"] if n > 1 else []
        want += [f"A Journal of Layout {n}"] + (["# The Title of the Paper"] if n == 1 else [])
        want += [f"## {n}. Section number {n}", f"Left{n} ", f"### {n}.1 Subsection of {n}", f"Right{n} ", f"{n} Note{n} "]
    in_order("M1", out, want)
    check("M1 a paragraph goes on in the next column", all("in the middle of a sentence go" in b for b in out if b.startswith("Left")), out[3][-200:])
    check("M1 notes stay whole", all(b.endswith("smaller than the text.") for b in out if " Note" in b[:8]), out[6])
    in_order("M2", blocks("M2-side-box"), ["# Report", "Before ", "Beside ", "## In brief", "Boxed ", "After "])
    out = blocks("M3-open-table")
    for r in range(6):
        for word in (f"name{r}", f"{r}1", f"{r}2", f"last{r}"):
            check(f"M3 {word} kept", "\n".join(out).count(word) == 1, out)
    in_order("M4", blocks("M4-headings"), ["# Manual", "## 1. First part", "One ", "### 1.1 Details", "Two ", "Run-in title of a paragraph that is long enough to fill the whole of the first line and more. The text",
                                           "## 2. Second part", "```\nint f(int x) {        // one\n    return x + 1;     // two\n}                     // end\n```", "Three ", "\\* a note"])
    in_order("M5", blocks("M5-initial"), ["This ", "Name of the firm", "12 Street of the long address line", "City", "Country"])
    in_order("M6", blocks("M6-turned"), ["# Table on its side", "| r0c0 | r0c1 | r0c2 |\n| --- | --- | --- |\n| r1c0 ", "Under "])
    in_order("M18", blocks("M18-turned-long"), ["| Ward | Type | Effective date | Key conduct regulations |\n| --- | --- | --- | --- |\n| Chiyoda | 1 + 2 | June 15, 2018 | Prior notification to neighbors |"])
    in_order("M7", blocks("M7-odd-sizes"), ["Bitmap letters are read", "Negative size reads forward", "Plain ", "STAMP"])
    in_order("M8", blocks("M8-framed-table"), ["Before ", "Panel with a table of its own", "| p0q0 | p0q1 |\n| --- | --- |\n| p1q0 | p1q1 |\n| p2q0 | p2q1 |", "After "])
    in_order("M9", blocks("M9-drawn-letters"), ["Plain ", "Drawn"])
    # text that runs down the page is read from the right to the left, tier by tier
    out = blocks("M10-running-down")
    text = "".join(out)
    check("M10 order", "".join(c for c in text if c in "一二三四五六七八") == "一二三四五六七八", out)
    check("M10 title across", any(b.startswith("#") and b.endswith("横書きの題名") for b in out), out)
    check("M10 figures set across", "15回目" in text, out)
    check("M10 lines across stay lines", all(any(c + "あい"[:0] in b and " " not in b for b in out) for c in "甲乙丙"), out)
    out = blocks("M11-set-under")
    check("M11 order", "".join(c for c in "".join(out) if c in "一二三四五六七八") == "一二三四五六七八", out)
    check("M11 columns stay whole", "一" + "いうえおかきくけこさし"[:0] in out[0] and len("".join(out)) == 96, out)
    out = blocks("M12-titles")
    heads = [b.lstrip("# ") for b in out if b.startswith("#")]
    # `5.4 End of membership`, set like the text over a line of five words, is not told from an item
    check("M12 headings", heads == ["3.3.2 Who can apply", "a) What the colour says", "Region 1", "Do",
                                    "The cost of a loan is likely to weigh on what people spend this year.", "3.4.2 Who can apply"], heads)
    check("M12 a telephone number is no item", not any(b.startswith("- (617)") for b in out), out)
    in_order("M13", [b.lstrip("# ") for b in blocks("M13-named-sections")], ["7.1 ", "Text1 ", "Photo A", "7.2 ", "Text2 ", "Photo B", "7.3 ", "Text3 ", "Photo C"])
    out = "".join(blocks("M15-tiers"))
    check("M15 order", "".join(c for c in out if c in "一二三四五六七八") == "一二三四五六七八", out)
    in_order("M16", blocks("M16-shadow"), ["# Spring Newsletter", "Once "])
    check("M16 once", "".join(blocks("M16-shadow")).count("Newsletter") == 1, "")
    in_order("M14", blocks("M14-numbered-notes"), [f"{n} Note{n} " for n in range(1, 16)])
    kept_whole()


def kept_whole() -> None:
    """The Markdown of the cases holds the letters of their words: none lost, none twice."""
    ink = lambda s: Counter(c for c in unicodedata.normalize("NFKC", s) if c.isalnum())
    for name in ("M1-two-columns", "M2-side-box", "M3-open-table", "M4-headings", "M5-initial", "M6-turned", "M7-odd-sizes", "M8-framed-table", "W8-columns", "V13-footnote-markers", "V18-dense-form", "T6-merged-cell"):
        words = Counter()
        _, out, _ = run(name, "words", "--json")
        for p in json.loads(out)["pages"]:
            words += ink("".join(w["text"] for w in p["words"]))
        _, out, _ = run(name, "markdown", "--json")
        text = Counter()
        for p in json.loads(out)["pages"]:
            text += ink(p["markdown"])
        check(f"{name} letters kept", words == text, (words - text, text - words))


def table_cases() -> None:
    tables("T1-diagonals", [], [[["", ""], ["x", ""]]])
    tables("T2-thick-rules", [[["a", "b"], ["c", "d"]]], [[["", "", "", "", ""], ["", "a", "", "b", ""], ["", "", "", "", ""], ["", "c", "", "d", ""], ["", "", "", "", ""]]])
    tables("T3-white-fills", [], [[["a", "b"]]])
    tables("T4-prose-text-strategy", [], [[["The quick", "brown"], ["Another lin", "e of o"], ["A third line", "ends"]]], "--strategy", "text")
    tables("T5-no-outer-border", [[["a", "b"], ["c", "d"]]], [])
    tables("T6-merged-cell", [[["title across", None], ["c", "d"]]], [[["title across", None], ["c", "d"]]])


def hidden_cases() -> None:
    """What can be seen stays, and what nobody can see is left out and said (tools/gen_hidden_cases.py)."""
    seen = ["Fill", "Shading", "Stroke", "Slanted", "Thick", "Hatch", "Pattern", "Tiling", "Form", "Picture", "Half", "Softly", "In", "Later", "Partly", "Outlined", "Whitened", "Digit", "A", "Inverted", "Clipped", "Scanned",
            "Mini", "Note"]
    code, out, err = run("H1-seen", "markdown", "--jsonl")
    pages = [json.loads(line)["result"] for line in out.splitlines()]
    check("H1 pages", code == 0 and len(pages) == len(seen), (code, len(pages), err))
    for word, text in zip(seen, pages):
        check(f"H1 {word}", word in text.replace("#", " ").split(), text)
    # a word larger than its glyph, whose own letters are white on paper
    check("H1 says no more than it must", [line for line in err.splitlines() if "cannot be seen" in line and "page 19: 10 characters" not in line] == [], err)
    hidden = ["White", "Framed", "Panel", "Crossed", "Unpainted", "Transparent", "Hole", "Tiny", "Under", "Clearfill", "Offlayer", "Aside"]
    code, out, err = run("H2-hidden", "markdown", "--jsonl")
    pages = [json.loads(line)["result"] for line in out.splitlines()]
    for n, (word, text) in enumerate(zip(hidden, pages), 1):
        check(f"H2 {word}", text.split() == ["Paper"] * (2 if word == "Under" else 1), text)
        check(f"H2 {word} is said", f"page {n}: {len(word)} characters that cannot be seen on the page were left out" in run("H2-hidden", "markdown", "--pages", str(n))[2], (n, word))
    check("H2 all in one line", len(err.splitlines()) == 1 and f"pages 1-12: {sum(map(len, hidden))} characters" in err, err)
    code, out, _ = run("H2-hidden", "text")
    check("H2 text has all", all(word in out for word in hidden if word != "Under"), out)


def found_table_cases() -> None:
    """The default finder; the files come from make_table_cases.py."""

    def found(name: str, *expected: list) -> dict:
        code, out, err = run(name, "tables", "--json")
        pages = json.loads(out)["pages"] if code == 0 else []
        got = [t for p in pages for t in p.get("tables", [])]
        check(f"{name} tables", got == list(expected), (got, err))
        return pages[-1] if pages else {}

    found("A1-statement", [
        ["", "Year ended June 30,", None], ["", "2024", "2023"], ["Revenue:", "", ""], ["Products", "1,200", "1,100"], ["Services", "300", "250"],
        ["Income before taxes and other\ncharges", "(40)", "75"], ["Total", "$ 1,460", "$ 1,425"],
    ])
    found("A2-headings", [
        ["", "Men", None, "Women", None], ["Age", "Number", "Share", "Number", "Share"], ["0-14", "120", "30.0", "118", "29.1"],
        ["15-64", "210", "52.5", "215", "53.1"], ["65+", "70", "17.5", "72", "17.8"],
    ])
    found("A3-invoice", [
        ["Item", "Qty", "Price", "Amount"], ["Router\nwith two aerials", "2", "40.00", "80.00"], ["Cable", "10", "1.50", "15.00"], ["Support", "1", "99.00", "99.00"],
    ])
    found("A4-lists")
    found("A5-prose")
    ports = [["Port", "Ships", "Tons"], ["Vigo", "12", "340"], ["Bilbao", "31", "980"], ["Gijon", "7", "150"]]
    found("A6-group-rules", ports + [["Cadiz", "15", "410"]])
    found("A7-turned", ports)
    last = found("A8-two-pages", [["Ann", "10"], ["Bob", "20"], ["Cyd", "35"]], [["Dan", "41"], ["Eve", "57"], ["Fay", "60"]])
    check("A8 says that it continues", last.get("continues_page") == 1, last)
    _, out, _ = run("A8-two-pages", "tables")
    check("A8 plain", "# page 2 table 1 (continues page 1 table 1)" in out, out)
    _, _, err = run("A8-two-pages", "tables", "--csv")
    check("A8 csv", "continues table 1 of page 1" in err, err)
    code, out, _ = run("A8-two-pages", "tables", "--jsonl", *COMPAT)
    check("A8 compat says nothing", "continues" not in out, out)
    found("A9-separate", [["Lugo", "10", "12"], ["Soria", "14", "9"], ["Teruel", "3", "5"]], [["Lugo", "11", "13"], ["Soria", "15", "8"], ["Teruel", "4", "6"]])
    found("A10-one-column")
    found("A11-boxed-headings", [
        ["Income", "Number of children", None, None, None], ["", "0", "1", "2", "3"], ["$100", "85", "442", "731", "823"],
        ["$200", "81", "443", "732", "824"], ["$300", "78", "444", "733", "825"], ["$400", "74", "445", "734", "826"],
    ])
    found("A12-pairs", [
        ["Model", "First", None, "Second", None], ["", "MSE", "MAE", "MSE", "MAE"], ["24", ".09", ".24", ".10", ".25"],
        ["48", ".15", ".31", ".16", ".32"], ["96", ".18", ".34", ".20", ".37"],
    ])
    found("A13-parts", [
        ["", "2024", "2023"], ["Sales", "98", "91"], ["Services", "22", "19"], ["Gross margin", "40", "38"], ["Expenses:", "", ""],
        ["Research", "7", "6"], ["Rent", "6", "5"], ["Total", "13", "11"],
    ])
    found("A14-tariff", [
        ["Service", "Fee"], ["1. Statements", ""], ["Up to six months", "0.02 for each entry,\n7.50 at least"],
        ["Up to one year", "0.02 for each entry,\n10.00 at least"], ["Older ones", "0.03 for each entry,\n15.00 at least"], ["2. Cards", "20.00"],
    ])
    found("A15-repeated", [["Markets", "Last year", "This year"], ["Friday", "50.00", "52.00"], ["Saturday", "57.00", "59.00"]],
        [["Gardens", "Last year", "This year"], ["Key", "23.30", "24.50"], ["Water", "17.00", "17.90"]])
    found("A16-order-form", [["Item", "Quantity", "Price"]])
    # prose and lists in frames, and a title that runs down beside lines
    found("A17-side-bar")
    found("A18-framed-list")
    found("M17-beside-lines")
    # from the fuzzer: a drawing far beyond any page, where tenths of a point are lost, and headings over rows that go
    for name in ("A19-far-out", "A20-empty-rows", "A21-many-cells", "A23-huge-letter"):
        code, _, err = run(name, "tables", "--json")
        check(f"{name} no trap", code in (0, 6), (code, err[-300:]))
    # text at places that are no numbers once took all the memory there was
    for command in ("text", "markdown", "tables"):
        code, _, err = run("A22-no-place", command)
        check(f"A22 {command}", code in (0, 6), (code, err[-300:]))
    # `lines` still finds only what is ruled, and turning the rule off gives it
    code, out, _ = run("A1-statement", "tables", "--json", "--strategy", "lines")
    check("A1 lines", json.loads(out)["pages"][0]["tables"] == [], out)
    code, out, _ = run("A6-group-rules", "tables", "--json", "--compat", "auto-tables")
    check("A6 rule off", [len(t) for t in json.loads(out)["pages"][0]["tables"]] == [2], out)


def engine_cases() -> None:
    """Text that was lost or mixed, and what is odd but complete (tools/gen_engine_cases.py)."""

    def said(name: str, words: str) -> None:
        code, _, err = run(name, "text")
        check(f"{name} is said", code == 0 and words in err, (code, err))

    def quiet(name: str) -> None:
        code, _, err = run(name, "text")
        check(f"{name} has nothing to say", code == 0 and err == "", (code, err))

    # inline images hold any bytes, `EI` too: what follows one is not lost
    for name in ("E1-inline-grey", "E2-inline-kinds", "E3-inline-filters", "E4-inline-wrong"):
        text(name, "before\nafter")
        quiet(name)
    got = page("E1-inline-grey", "text", *COMPAT, status=6)
    check("E1 compat", got.get("text") == "before", got)

    # an updated file read by scanning: the newest version of each object
    for name, args, pages in (
        ("E5-update-scan", [], ["page one", "page two, added later"]),
        ("E6-update-scan-plain", [], ["page two, as it is now"]),
        ("E7-update-scan-packed", [], ["page one", "page two, added later"]),
        ("E5-update-scan", COMPAT, ["page one"]),
    ):
        code, out, err = run(name, "text", "--json", *args)
        got = [p["text"] for p in json.loads(out)["pages"]]
        check(f"{name} {args} pages", code == 0 and got == pages, (code, got, err))

    # maps of characters whose codes are shorter than they announce
    text("E8-one-byte-map", "Total 100 EUR", "")
    text("E9-one-byte-chars", "XYZ", "Z")
    text("E10-map-short", "XYZ", "XYZ")
    quiet("E10-map-short")
    text("E11-map-lost", "XYZd", status=6, error="damaged_stream")

    # odd and complete says nothing; bytes that went missing do
    zeros = "(cid:0)"
    text("E12-odd-complete", "tokens:\nx = 1\ny = 2\npadded\ntwice\n" + 8 * zeros + "end")
    quiet("E12-odd-complete")
    text("E13-zeroed-operand", "kept\nend\nmoved", status=6, error="damaged_stream")
    text("E14-zeroed-string", "kept\nhalf of i" + 64 * zeros + "it\nend", status=6, error="damaged_stream")
    odd = "operands to spare\nzeros\na" + 4 * zeros + "b"
    text("E26-odd-as-written", odd, odd)
    quiet("E26-odd-as-written")
    text("E27-odd-unchecked", odd, odd, status=6, error="damaged_stream")
    text("E28-breaks-off", "\n".join(f"Line {i} says {i * 7919 % 1000} and {i * 104729 % 1000}" for i in range(28)), "", status=6, error="damaged_stream")
    text("E29-odd-picture", "text\nmore text")
    quiet("E29-odd-picture")
    text("E30-never-written", "text")
    quiet("E30-never-written")

    # a font set by a graphics state
    text("E15-state-font", "first\nsecond", status=6, error="damaged_stream")
    text("E16-state-font-there", "chosen by the state", "")

    # layers that are off are not read by any command, and that is said
    shown = "always\ntag On\ntag AnyOn\ntag NotOff\ntag Nameless\nafter\nform on\nstamp on"
    for name in ("E17-layers", "E18-layers-base-off"):
        text(name, shown, "always\ntag Off\ntag On\ntag AnyOn\ntag AllOn\ntag NotOff\ntag Nameless\ninside\ninside too\nafter\nform off\nform on")
        said(name, "44 characters are on layers that are switched off and were left out")
        letters = "".join(c["text"] for c in page(name, "chars").get("chars", []) if c["text"].strip())
        check(f"{name} chars", letters == "".join(shown.split()), letters)
        for command in ("words", "markdown"):
            code, out, err = run(name, command)
            check(f"{name} {command}", code == 0 and "always" in out and out.count("Off") == 1 and "inside" not in out and "AllOn" not in out and "off" not in out, (code, out, err))
    got = page("E17-layers", "text", "--compat", "layers")
    check("E17 one rule turns it off", "inside too" in got.get("text", "") and "stamp off" in got.get("text", ""), got)

    # what lies over the page's lines is read apart from them
    rows = [f"Invoice number 2024-001{i} due 14 June 2026" for i in range(8)]
    stamps = [f"PAID {20 + i} May" for i in range(8)]
    text("E19-stamps", "\n".join(rows + stamps), "\n".join(rows))
    code, out, err = run("E19-stamps", "markdown")
    check("E19 markdown", code == 0 and all(row in out.split("\n") for row in rows) and all(out.count(s) == 1 and out.index(s) > out.index(rows[-1]) for s in stamps), (code, out, err))
    words = [w["text"] for w in page("E19-stamps", "words").get("words", [])]
    check("E19 words", words == " ".join(rows + stamps).split(), words)
    text("E20-signature", "Yours truly,\nFor Example Networks Limited\nGrace Hopper\nSecretary\nGRACE\nHOPPER\nDigitally signed by\nGRACE HOPPER\nDate: 2021.11.20")
    words = [w["text"] for w in page("E20-signature", "words").get("words", [])]
    check("E20 letters of one size together", words[9:15] == ["GRACE", "HOPPER", "Digitally", "signed", "by", "GRACE"], words)
    text("E21-in-line", "Name: Ada Lovelace Date: 1843\nTotal 12 EUR", "Name: Date:\nTotal EUR")
    text("E25-marks-again", "The page itself\nExample Reporting, Inc. 7\nSpringfield", "The page itself")

    # values that are not the ones shown
    text("E22-asked-anew", "Amount: 250.00", "Amount:")
    said("E22-asked-anew", "1 form value was laid out anew by pdfblood")
    text("E23-stale", "Amount: 100.00", "Amount:")
    said("E23-stale", "1 form field shows something else than the value stored for it")
    text("E24-formatted", "Amount: 100.00", "Amount:")
    quiet("E24-formatted")

    # values laid out here: by the left, in the middle, by the right, and turned with their field
    marks = {}
    letters = page("E31-laid-out", "chars").get("chars", [])
    said_text = "".join(c["text"] for c in letters)
    for q, r in ((0, 0), (1, 0), (2, 0), (0, 90), (0, 180), (2, 270)):
        at = said_text.find(f"Q{q}R{r}")
        marks[q, r] = [letters[at], letters[at + len(f"Q{q}R{r}") - 1]] if at >= 0 else [dict.fromkeys(("x0", "x1", "top", "bottom"), 0)] * 2
    near = lambda a, b: abs(a - b) < 0.02
    a, b = marks[0, 0]
    check("E31 by the left", near(a["x0"], 74) and 132 < a["top"] < a["bottom"] < 152, (a, b))
    a, b = marks[1, 0]
    check("E31 in the middle", near(a["x0"] - 72, 272 - b["x1"]) and a["x0"] > 150, (a, b))
    a, b = marks[2, 0]
    check("E31 by the right", near(b["x1"], 270) and a["x0"] > 230, (a, b))
    a, b = marks[0, 90]
    check("E31 upwards", near(a["bottom"], 792 - 402) and b["top"] < a["top"] - 15 and 72 <= a["x0"] < a["x1"] <= 92, (a, b))
    a, b = marks[0, 180]
    check("E31 upside down", near(a["x1"], 318) and b["x0"] < a["x0"] - 15 and 272 <= a["top"] < a["bottom"] <= 292, (a, b))
    a, b = marks[2, 270]
    check("E31 downwards", near(b["bottom"], 792 - 402) and a["top"] < b["top"] - 15 and 340 <= a["x0"] < a["x1"] <= 360, (a, b))
    text("E38-inline-jpeg", "before\nafter")
    quiet("E38-inline-jpeg")
    text("E39-odd-in-hex", odd, odd, status=6, error="damaged_stream")
    text("E40-layer-rules", "AnyOff\nBothOff\nAnd\nOr\nPaper\none inside\nafter it\nend")
    said("E40-layer-rules", "30 characters are on layers that are switched off")
    text("E41-stamp-aside", "Total due\nPAID", "Total due")
    text("E42-two-stamps", "Invoice number 2024-0017 due 14 June 2026\nPAID IN FULL\nAPPROVED", "Invoice number 2024-0017 due 14 June 2026")
    text("E43-capitals", "Name: ADA LOVELACE", "Name:")
    quiet("E43-capitals")
    text("E44-scrolled", "Remarks\nshown", "Remarks")
    said("E44-scrolled", "10 characters of form fields or notes lie outside their box")
    text("E45-odd-range", "XYZ", "aYc")
    sizes = {c["size"] for c in page("E16-state-font-there", "chars").get("chars", [])}
    check("E16 size", {round(s, 3) for s in sizes} == {12}, sizes)
    text("E32-same-below", "42\n42", "42")

    text("E33-left-over", "kept\nnext", "kept\nnext", status=6, error="damaged_stream")
    text("E34-name-left", "kept\nnext", "kept\nnext", status=6, error="damaged_stream")
    text("E35-no-content", "", "")
    quiet("E35-no-content")
    text("E36-content-gone", "", "", status=6, error="damaged_stream")
    text("E37-part-gone", "first part\nlast part", "first part\nlast part", status=6, error="damaged_stream")


def main() -> None:
    for group in (review_cases, page_text_cases, working_cases, better_cases, damaged_cases, layout_cases, review_fix_cases, inspect_cases, look_cases, annotation_cases, engine_cases, markdown_cases, hidden_cases, table_cases, found_table_cases):
        group()
    for failure in failures:
        print("FAIL", failure)
    print(f"cases: {passed} checks passed, {len(failures)} failed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
