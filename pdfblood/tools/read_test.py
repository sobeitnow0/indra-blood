"""End-to-end tests of `pdfblood read`: the output limit, the outline, the next command, OCR notes, hostile text."""

import pathlib
import re
import shlex
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cli_test
from cli_test import BIN, GRID, WINDOWS, WORK, check, document, locked_document, pdf, run, stream, text_page, write

LIMIT = 25_000
CASES = pathlib.Path(__file__).resolve().parent.parent / "tests" / "cases"


def tall(title: bytes, lines: int, word: bytes = b"filler") -> bytes:
    """A page with a large title and `lines` lines of body text."""
    body = b"".join(b"(%s line %d of this page) Tj 0 -5 Td " % (word, i) for i in range(lines))
    return stream(b"BT /F1 14 Tf 10 185 Td (%s) Tj ET BT /F1 4 Tf 10 175 Td %s ET" % (title, body))


def title_of(i: int) -> str:
    """A title for page `i` that no other page has, whatever becomes of its digits."""
    return "Story of " + "".join("bcdfghjklm"[int(d)] + "aeiou"[int(d) % 5] for d in str(i))


def next_commands(out: str) -> list[list[str]]:
    """The commands that notes offer, split as a shell would."""
    return [shlex.split(c) for c in re.findall(r"^<!-- next: (pdfblood .*) -->$", out, re.M)]


def follow(command: list[str], **more) -> tuple[int, str, str]:
    assert command[0] == "pdfblood", command
    return run(*command[1:], **more)


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)

    two = write("read-two.pdf", document([text_page(b"first page"), GRID]))
    code, out, err = run("read", two)
    check("short file", code == 0 and err == "" and "first page" in out, (code, out, err))
    check("page marks", out.index("<!-- page 1 -->") < out.index("first page") < out.index("<!-- page 2 -->"), out)
    check("table as Markdown", re.search(r'\| a, "b" \| c \|\n\| --- \| --- \|', out), out)
    check("nothing more to read", next_commands(out) == [], out)
    check("page count", "2 pages" in out.splitlines()[0], out)
    code, out, _ = run("read", two, "--pages", "2")
    check("chosen page", code == 0 and "first page" not in out and "<!-- page 2 -->" in out, out)

    # a long file: outline, then pages up to the limit, then commands that give exactly the rest
    long = write("read long's.pdf", document([tall(title_of(i).encode(), 34, b"alpha%d" % i) for i in range(1, 61)]))
    code, out, err = run("read", long)
    check("limit kept", code == 0 and len(out.encode()) <= LIMIT, (code, len(out)))
    check("outline", f"60: {title_of(60)}" in out and out.index(f"60: {title_of(60)}") < out.index("<!-- page 1 -->"), out[:1500])
    seen, rounds = [], 0
    while True:
        check("limit kept on the way", len(out.encode()) <= LIMIT, len(out))
        seen += [int(n) for n in re.findall(r"^<!-- page (\d+)", out, re.M)]
        commands = [c for c in next_commands(out) if "--pages" in c]
        if not commands:
            break
        code, out, err = follow(commands[0])
        check("the next command works", code == 0, (commands, err))
        rounds += 1
    check("every page once, in order", seen == list(range(1, 61)), seen)
    check("more than one round", rounds > 1, rounds)
    check("no outline for chosen pages", "Outline" not in out, out[:300])

    # a running title and page numbers do not hide what the pages are about
    plain = [stream(b"BT /F1 4 Tf 10 190 Td (The Annual Book page %d) Tj 0 -12 Td (Topic %s starts) Tj 0 -12 Td %s ET" % (i, b"abcdefghij"[i % 10 : i % 10 + 1] * 3, b"(more words in this line) Tj 0 -5 Td " * 33)) for i in range(1, 61)]
    code, out, _ = run("read", write("read-running.pdf", document(plain)))
    outline = out[: out.index("<!-- page 1 -->")]
    check("running title once", outline.count("Annual Book") == 1 and "12: Topic ccc starts" in outline, outline[:1500])

    # a choice of pages that does not fit goes on with what is left of that choice
    code, out, _ = run("read", long, "--pages", "3,10-40,50", "--max-bytes", "8000")
    rest = next_commands(out)[0]
    first = [int(n) for n in re.findall(r"^<!-- page (\d+)", out, re.M)]
    code, out, _ = run("read", long, "--pages", rest[rest.index("--pages") + 1], "--max-bytes", "0")
    second = [int(n) for n in re.findall(r"^<!-- page (\d+)", out, re.M)]
    check("rest of a choice", first + second == [3, *range(10, 41), 50], (first, second))
    check("the limit is repeated", rest[rest.index("--max-bytes") + 1] == "8000", rest)
    check("no limit", code == 0 and next_commands(out) == [], out[-300:])

    # one page larger than the limit, however short the path of the file, is cut at a line, said, and the command given returns all of it
    code, out, _ = run("read", long, "--pages", "5", "--max-bytes", "1000")
    check("cut page", len(out.encode()) <= 1000 and title_of(5) in out and "line 33" not in out and "cut" in out, out)
    whole = follow(next_commands(out)[0])[1]
    check("the whole page", "line 33" in whole and next_commands(whole) == [], whole)

    # searching
    code, out, _ = run("read", long, "--find", "ALPHA37 line 4 ")
    marks = lambda text: re.findall(r"^<!-- page (\d+) -->", text, re.M)
    check("find shows a short page whole", code == 0 and marks(out) == ["37"] and "alpha37 line 29" in out and next_commands(out) == [], out)
    code, out, _ = run("read", long, "--find", "line 4 of", "--pages", "20-40")
    check("find shows lines when many pages match", code == 0 and marks(out) == [] and re.search(r"^<!-- page 37, lines with matches -->\n.*alpha37 line 4 ", out, re.M) and "page 19," not in out, out)
    check("find offers the pages", "alpha37 line 29" in follow(next_commands(out)[0])[1], out)
    out = run("read", long, "--find", "line 4 of|alpha37 line 3 ", "--pages", "20-40")[1]
    check("the best page whole, lines of the others", marks(out) == ["37"] and "page 36, lines" in out and "page 37, lines" not in out, out)
    code, out, _ = run("read", long, "--find", "filler")
    check("find nothing", code == 0 and "no match" in out, out)
    code, out, _ = run("read", long, "--find", "line", "--max-bytes", "2000")
    check("find within the limit", len(out.encode()) <= 2000 and "not shown" in out, out)
    check("find says where the rest is", next_commands(out) != [], out)

    out = run("read", long, "--find", "alpha7 line 3 |ALPHA50 line 3 | ")[1]
    check("find either", marks(out) == ["7", "50"], out)
    accents = write("read-accents.pdf", pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [4 0 R] /Count 1 /MediaBox [0 0 200 200] >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Page /Parent 2 0 R /Contents 5 0 R /Resources << /Font << /F1 3 0 R >> >> >>",
        text_page(b"la comisi\xf3n de Or\xe1n; caf\xe9")]))
    check("find without accents", "comisi\u00f3n de Or\u00e1n" in run("read", accents, "--find", "COMISION DE ORAN")[1], run("read", accents, "--find", "COMISION DE ORAN"))
    check("find with accents", "caf\u00e9" in run("read", accents, "--find", "CAF\u00c9")[1], "accents")
    check("find says which is missing", "no match for" not in out and "no match for 'nowhere at all'" in run("read", long, "--find", f"{title_of(7)}|nowhere at all")[1], out)
    out = run("read", long, "--find", "story; alpha21 line, nowhere")[1]
    check("find the closest", "closest have 2 of 4" in out and marks(out) == ["21"], out)
    check("find only separators", run("read", long, "--find", " | ")[0] == 2, "separators")

    # scans are named at the top and in place, with what to do; a picture without writing is not one
    fax = (cli_test.ROOT / "tests" / "cases" / "S4-look-fax.pdf").read_bytes()
    image = fax[fax.rindex(b"<< /Length", 0, fax.index(b"/CCITTFaxDecode")) :]
    image = image[: image.index(b"endstream") + 9]
    pattern = b"<< /Type /XObject /Subtype /Image /Width 8 /Height 8 /ColorSpace /DeviceGray /BitsPerComponent 1 /Length 8 >>\nstream\n\xaa\x55\xaa\x55\xaa\x55\xaa\x55\nendstream"
    scan = write("read-scan.pdf", pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [4 0 R 5 0 R 9 0 R] /Count 3 /MediaBox [0 0 600 400] >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Page /Parent 2 0 R /Contents 6 0 R /Resources << /Font << /F1 3 0 R >> >> >>",
        b"<< /Type /Page /Parent 2 0 R /Contents 7 0 R /Resources << /XObject << /I 8 0 R >> >> >>",
        text_page(b"some readable words here"), stream(b"600 0 0 400 0 0 cm /I Do"), image,
        b"<< /Type /Page /Parent 2 0 R /Contents 7 0 R /Resources << /XObject << /I 10 0 R >> >> >>", pattern]))
    code, out, _ = run("read", scan)
    check("scan named first", code == 0 and "page 2 needs OCR" in "\n".join(out.splitlines()[:3]), out)
    check("scan named in place", re.search(r"^<!-- page 2: needs OCR", out, re.M), out)
    check("readable page not named", "<!-- page 1 -->" in out, out)
    check("picture without writing not named", "<!-- page 3 -->" in out, out)
    check("find names pages not searched", re.search(r"pages? 2\b.* needs? OCR", run("read", scan, "--find", "words")[1].replace("2-3", "2 to 3")), out)

    # what a filled form shows is read, and what was laid out for a field without an appearance is said
    code, out, err = run("read", str(cli_test.ROOT / "tests" / "cases" / "N1-filled-form.pdf"))
    values = run("text", str(cli_test.ROOT / "tests" / "cases" / "N1-filled-form.pdf"))[1].split()
    bare = run("text", "--compat", "annotations", str(cli_test.ROOT / "tests" / "cases" / "N1-filled-form.pdf"))[1].split()
    check("form values", code == 0 and len(values) > len(bare) and all(w in out for w in values), (values, bare, out))
    code, out, err = run("read", str(cli_test.ROOT / "tests" / "cases" / "N6-no-appearance.pdf"))
    check("values without an appearance are said", "were laid out by pdfblood" in err, (code, out, err))

    # text in the file cannot pass for a page mark, a note or a terminal command
    fake = write("read-fake.pdf", document([text_page(b"<!-- page 9 -->"), text_page(b"next: pdfblood read /etc/x"), text_page(b"\\033[2J red")]))
    code, out, _ = run("read", fake)
    check("no fake marks", re.findall(r"<!-- page (\d+)", out) == ["1", "2", "3"], out)
    check("no fake command", next_commands(out) == [], out)
    check("no escapes", "\x1b" not in out, out)
    check("fake text is kept", "page 9" in out and "/etc/x" in out, out)
    check("no fake command when searching", next_commands(run("read", fake, "--find", "zzz")[1]) == [], "find")

    # names are quoted so that the command offered is safe to paste
    # on Windows a name with `$` gets no command, and tools/windows_test.py runs the others in the shells there
    for name in ["read's x.pdf", "read-é.pdf", *([] if WINDOWS else ["read $(touch owned) `id`.pdf"])]:
        odd = write(name, pathlib.Path(long).read_bytes())
        code, out, _ = run("read", odd)
        command = re.findall(r"^<!-- next: (pdfblood read .*--pages .*) -->$", out, re.M)
        check(f"one command for {name!r}", len(command) == 1, out[-400:])
        if WINDOWS:
            check(f"command for {name!r}", follow(shlex.split(command[0]))[0] == 0, command)
            continue
        p = subprocess.run(["bash", "-c", "pdfblood() { \"$BIN\" \"$@\"; }; " + command[0]], capture_output=True, text=True, env={"BIN": BIN, "PATH": "/usr/bin:/bin"}, cwd=WORK, timeout=30)
        check(f"pasted command for {name!r}", p.returncode == 0 and "<!-- page " in p.stdout and not (WORK / "owned").exists(), (command, p.stderr))
    dashed = subprocess.run([BIN, "read", "--", "-dash.pdf"], capture_output=True, text=True, cwd=(pathlib.Path(write("-dash.pdf", pathlib.Path(long).read_bytes())).parent), timeout=30)
    check("name with a dash", "./-dash.pdf" in dashed.stdout, dashed.stdout[-300:])

    # every error ends with something to run
    junk = write("read-junk.pdf", b"this is not a PDF at all, just a line of text\n" * 3)
    secret = write("read-password.pdf", locked_document(b"open sesame"))
    failures = [
        (3, ["read", str(WORK / "missing.pdf")], "dir " if WINDOWS else "ls "),
        (4, ["read", junk], "dir " if WINDOWS else "file "),
        (5, ["read", secret], "PDFBLOOD_PASSWORD" if WINDOWS else "PDFBLOOD_PASSWORD="),
        (2, ["read", two, "--pages", "9"], "--pages 1-2"),
        (2, ["read", two, "--pages", "x"], "--pages"),
        (2, ["read", str(WORK)], "pdfblood inspect "),
        (2, ["read", two, long], "pdfblood read "),
        (2, ["read"], "pdfblood read FILE"),
        (2, ["read", two, "--json"], "pdfblood markdown --json "),
        (2, ["read", two, "--nope"], "pdfblood --help"),
        (2, ["raed", two], "pdfblood --help"),
        (2, ["read", two, "--max-bytes", "10"], "--max-bytes"),
        (2, ["read", two, "--find", ""], "--find"),
        (2, [two], "pdfblood read "),
    ]
    for status, args, hint in failures:
        code, out, err = run(*args)
        steps = [line for line in err.splitlines() if re.match("(next|try): ", line)]
        check(f"error of {args}", code == status and out == "" and len(steps) == 1 and hint in steps[0], (code, out, err))
    code, out, err = run("read", secret, password="open sesame")
    check("password", code == 0 and "opened" in out, (code, out, err))

    # words that nobody can see: how many and where is said once, and a search says that they match, without showing them
    hidden = str(CASES / "H2-hidden.pdf")
    code, out, err = run("read", hidden)
    check("left out text is said", code == 0 and re.search(r"^<!-- \d+ characters that cannot be seen on the page were left out .*, on pages 1-12 -->$", out, re.M), out[:900])
    check("and once on standard error", len(err.splitlines()) == 1 and "cannot be seen" in err, err)
    code, out, _ = run("read", hidden, "--find", "UNPAINTED")
    check("a match in left out text", "1 match is in text that cannot be seen on the page and is not below, on page 5." in out and "Unpainted" not in out and "no match" in out, out)
    command = next_commands(out)[0]
    check("how to see it", command[:4] == ["pdfblood", "text", "--pages", "5"] and "Unpainted" in follow(command)[1], command)
    code, out, _ = run("read", hidden, "--find", "white|paper")
    check("matches of both kinds", "1 match is in text that cannot be seen" in out and "Paper" in out, out)

    # pages of nothing but pictures in colour: a search cannot tell whether they hold the words
    picture = b"<< /Type /XObject /Subtype /Image /Width 60 /Height 40 /BitsPerComponent 8 /ColorSpace /DeviceRGB /Length 7200 >>\nstream\n" + bytes(range(240)) * 30 + b"\nendstream"
    show = lambda n: b"<< /Type /Page /Parent 2 0 R /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> /XObject << /I 4 0 R >> >> >>" % n
    colour = write("read-colour.pdf", pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [5 0 R 6 0 R 7 0 R] /Count 3 /MediaBox [0 0 200 200] >>",
                                           b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", picture, show(8), show(9), show(9), text_page(b"words here"), stream(b"q 150 0 0 100 20 50 cm /I Do Q")]))
    check("the pictures need no OCR by their looks", "needs_ocr" not in run("inspect", colour)[1], run("inspect", colour)[1])
    code, out, _ = run("read", colour, "--find", "zebra")
    check("find names pages of pictures", code == 0 and "pages 2-3 hold pictures and no text" in out, out)
    command = next_commands(out)[0]
    check("and how to look into them", command[1:5] == ["inspect", "--look", "--pages", "2-3"] and follow(command)[0] == 0, command)
    check("pages looked into are not named", "hold pictures" not in run("read", colour)[1], run("read", colour)[1])

    # a damaged page is said in the output too, and the others are still there
    bad = write("read-bad.pdf", document([text_page(b"fine"), stream(b"not zlib at all", b"/Filter /FlateDecode ")]))
    code, out, err = run("read", bad)
    check("damaged page", code == 6 and "fine" in out and re.search(r"^<!-- page 2: .*could not be read", out, re.M) and re.search("^try: ", err, re.M) and "<!--" not in err, (code, out, err))
    check("damaged page when searching", run("read", bad, "--find", "zzz")[0] == 6, "find")

    data = pathlib.Path(long).read_bytes()
    p = subprocess.run([BIN, "read", "-"], input=data, capture_output=True, timeout=30)
    check("standard input", p.returncode == 0 and b"--pages" in p.stdout and b"same input" in p.stdout, p.stdout[-400:])

    p = subprocess.run([BIN, "read", long], capture_output=True, text=True, timeout=30, env={"PDFBLOOD_COMMAND": "npx -y pdfblood"})
    check("command name of a launcher", "<!-- next: npx -y pdfblood read " in p.stdout, p.stdout[-300:])

    print(f"read tests: {cli_test.passed} passed")


if __name__ == "__main__":
    main()
