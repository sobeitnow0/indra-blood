"""Tests of the Python package. Only the standard library: they run on every version of Python that the package supports.

  PDFBLOOD_BINARY=./pdfblood PYTHONPATH=python python3 python/tests/test_pdfblood.py

Without PYTHONPATH and PDFBLOOD_BINARY they test the installed package.
"""

import gc
import io
import json
import os
import pathlib
import pickle
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings

import pdfblood

CASES = pathlib.Path(os.environ.get("PDFBLOOD_CASES", pathlib.Path(__file__).resolve().parents[2] / "tests" / "cases"))


def case(name: str) -> str:
    return str(CASES / name)


def command(*arguments: str, **environment: str) -> str:
    env = {**os.environ, **environment}
    return subprocess.run([pdfblood.find_program(), *arguments], capture_output=True, env=env, timeout=60).stdout.decode("utf-8")


def text_page(n: int) -> bytes:
    return b"BT /F1 12 Tf 72 700 Td (page %d of the file) Tj ET" % n


def many_pages(count: int, damaged: int = 0) -> bytes:
    """A PDF with `count` pages of one line; the compressed content of page `damaged` breaks off."""
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"", b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    kids = []
    for n in range(1, count + 1):
        kids.append(b"%d 0 R" % (len(objects) + 1))
        objects.append(b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents %d 0 R>>" % (len(objects) + 2))
        content = text_page(n)
        if n == damaged:
            objects.append(b"<</Length 4/Filter/FlateDecode>>stream\nxxxx\nendstream")
        else:
            objects.append(b"<</Length %d>>stream\n%s\nendstream" % (len(content), content))
    objects[1] = b"<</Type/Pages/Count %d/Kids[%s]>>" % (count, b" ".join(kids))
    out, places = bytearray(b"%PDF-1.4\n"), []
    for n, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % p for p in places)
    out += b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
    return bytes(out)


class Counted:
    """Counts the programs started inside a `with`."""

    def __enter__(self) -> "Counted":
        self.started = []
        self.real = subprocess.Popen

        def start(arguments, *rest, **options):
            self.started.append(arguments[1:])
            return self.real(arguments, *rest, **options)

        subprocess.Popen = start
        return self

    def __exit__(self, *_: object) -> None:
        subprocess.Popen = self.real


class Test(unittest.TestCase):
    def setUp(self) -> None:
        # a warning nobody expects is a failure
        catcher = warnings.catch_warnings()
        catcher.__enter__()
        self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("error")

    # ---- What comes out ----

    def test_same_as_the_command(self) -> None:
        for name in ("A1-statement.pdf", "A3-invoice.pdf", "A8-two-pages.pdf", "M1-two-columns.pdf"):
            with self.subTest(name), pdfblood.open(case(name)) as pdf:
                for what, key, get in (
                    ("text", "text", lambda p: p.extract_text()),
                    ("words", "words", lambda p: p.extract_words()),
                    ("tables", "tables", lambda p: p.extract_tables()),
                    ("markdown", "markdown", lambda p: p.extract_markdown()),
                    ("chars", "chars", lambda p: p.chars),
                ):
                    want = [p[key] for p in json.loads(command(what, "--json", case(name)))["pages"]]
                    self.assertEqual([get(page) for page in pdf.pages], want, what)
                self.assertEqual(pdf.info(), json.loads(command("info", case(name))))
                self.assertEqual(pdf.inspect(), json.loads(command("inspect", "--json", case(name))))
                self.assertEqual([p.inspect() for p in pdf.pages], pdf.inspect()["pages"])
                self.assertEqual(pdf.extract_markdown(), command("markdown", case(name)))

    def test_settings(self) -> None:
        name = case("A3-invoice.pdf")
        with pdfblood.open(name) as pdf:
            page = pdf.pages[0]
            self.assertEqual(page.extract_text(layout=True) + "\n", command("text", "--layout", name))
            self.assertEqual(page.extract_text(x_tolerance=30.0) + "\n", command("text", "--set", "x_tolerance=30", name))
            self.assertEqual(page.extract_words(keep_blank_chars=True), json.loads(command("words", "--json", "--set", "keep_blank_chars=true", name))["pages"][0]["words"])
            settings: pdfblood.TableSettings = {"vertical_strategy": "explicit", "horizontal_strategy": "text", "explicit_vertical_lines": [50, 200.5, 400]}
            want = command("tables", "--json", "--set", "vertical_strategy=explicit", "--set", "horizontal_strategy=text", "--set", "explicit_vertical_lines=50,200.5,400", name)
            self.assertEqual(page.extract_tables(settings), json.loads(want)["pages"][0]["tables"])

    def test_crop(self) -> None:
        name = case("A3-invoice.pdf")
        with pdfblood.open(name) as pdf:
            page = pdf.pages[0]
            part = page.crop((0, 0, page.width, page.height / 2))
            self.assertEqual((part.width, part.height, part.bbox), (page.width, page.height / 2, (0.0, 0.0, page.width, page.height / 2)))
            self.assertEqual(part.extract_text() + "\n", command("text", "--crop", f"0,0,{page.width},{page.height / 2}", name))
            with self.assertRaises(ValueError) as caught:
                page.crop((0, 0, 9999, 9999)).extract_text()
            self.assertEqual((caught.exception.code, caught.exception.page), ("bad_crop", 1))

    def test_extract_table(self) -> None:
        with pdfblood.open(case("A9-separate.pdf")) as pdf:
            tables = pdf.pages[0].extract_tables()
            self.assertGreater(len(tables), 1)
            self.assertIn(pdf.pages[0].extract_table(), tables)
        with pdfblood.open(many_pages(1)) as pdf:
            self.assertIsNone(pdf.pages[0].extract_table())

    def test_compat(self) -> None:
        name = case("M1-two-columns.pdf")
        with pdfblood.open(name, compat="pdfplumber") as pdf:
            self.assertEqual(pdf.pages[0].extract_text() + "\n", command("text", "--compat", "pdfplumber", "--pages", "1", name))

    def test_results_are_the_callers(self) -> None:
        with pdfblood.open(case("A3-invoice.pdf")) as pdf:
            words = pdf.pages[0].extract_words()
            count = len(words)
            words.clear()
            self.assertEqual(len(pdf.pages[0].extract_words()), count)

    # ---- Ways to open ----

    def test_sources(self) -> None:
        path = pathlib.Path(case("A8-two-pages.pdf"))
        want = [p["text"] for p in json.loads(command("text", "--json", str(path)))["pages"]]
        moved = io.BytesIO(path.read_bytes())
        moved.seek(100)
        with path.open("rb") as file:
            for source in (path, str(path), path.read_bytes(), bytearray(path.read_bytes()), memoryview(path.read_bytes()), file, moved):
                with self.subTest(type(source)), pdfblood.open(source) as pdf:
                    self.assertEqual([p.extract_text() for p in pdf.pages], want)
        with self.assertRaises(TypeError):
            pdfblood.open(io.StringIO("%PDF"))  # type: ignore[arg-type]

    @unittest.skipIf(os.name == "nt", "no named pipes")
    def test_pipe(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            pipe = os.path.join(folder, "pipe.pdf")
            os.mkfifo(pipe)
            writer = threading.Thread(target=lambda: pathlib.Path(pipe).write_bytes(many_pages(3)))
            writer.start()
            with pdfblood.open(pipe) as pdf:
                self.assertEqual([p.extract_text() for p in pdf.pages], [f"page {n} of the file" for n in (1, 2, 3)])
            writer.join()

    def test_odd_names(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            here = os.getcwd()
            try:
                os.chdir(folder)
                for name in ("-", "--json", "a b.pdf", "ñ 文.pdf"):
                    with self.subTest(name):
                        shutil.copy(case("A8-two-pages.pdf"), os.path.join(folder, name))
                        with pdfblood.open(name) as pdf:
                            # the file is the same one after a change of directory
                            os.chdir(here)
                            self.assertEqual(len(pdf.pages[1].extract_text()) > 0, True)
                            os.chdir(folder)
            finally:
                os.chdir(here)

    def test_password(self) -> None:
        name = case("D7-password-latin1.pdf")
        for password, words in ((None, "needs a password"), ("wrong", "does not open")):
            with self.assertRaises(pdfblood.PasswordError) as caught:
                pdfblood.open(name, password=password)
            self.assertEqual(caught.exception.code, "encrypted")
            self.assertIn(words, str(caught.exception))
            self.assertNotIn("PDFBLOOD_PASSWORD", str(caught.exception))
        with pdfblood.open(name, password="contraseña") as pdf:
            self.assertTrue(pdf.encrypted)
            self.assertEqual(pdf.pages[0].extract_text() + "\n", command("text", name, PDFBLOOD_PASSWORD="contraseña"))

    def test_password_of_the_command_is_not_taken(self) -> None:
        os.environ["PDFBLOOD_PASSWORD"] = "contraseña"
        try:
            with self.assertRaises(pdfblood.PasswordError):
                pdfblood.open(case("D7-password-latin1.pdf"))
        finally:
            del os.environ["PDFBLOOD_PASSWORD"]

    def test_selected_pages(self) -> None:
        with pdfblood.open(many_pages(9), pages=[7, 2, 3, 2]) as pdf:
            self.assertEqual((pdf.page_count, len(pdf.pages), [p.page_number for p in pdf.pages]), (9, 3, [2, 3, 7]))
            self.assertEqual([p.extract_text() for p in pdf.pages], [f"page {n} of the file" for n in (2, 3, 7)])
            self.assertEqual([p["page"] for p in pdf.info()["pages"]], [2, 3, 7])
        for wrong in ([], [0], [10], [1, 10]):
            with self.subTest(wrong), self.assertRaises(pdfblood.UsageError) as caught:
                pdfblood.open(many_pages(9), pages=wrong)
            self.assertEqual(caught.exception.code, "bad_page_range")

    # ---- Page by page ----

    def test_pages(self) -> None:
        with pdfblood.open(many_pages(5)) as pdf:
            self.assertEqual((len(pdf.pages), pdf.pages[-1].page_number, [p.page_number for p in pdf.pages[1:3]]), (5, 5, [2, 3]))
            with self.assertRaises(IndexError):
                pdf.pages[5]
            self.assertEqual((pdf.pages[0].width, pdf.pages[3].height, pdf.pages[4].rotation), (612.0, 792.0, 0))

    def test_any_order(self) -> None:
        with pdfblood.open(many_pages(40)) as pdf:
            for n in (1, 2, 3, 9, 10, 11, 4, 40, 39, 38, 12, 12, 13, 1, 2, 4):
                self.assertEqual(pdf.pages[n - 1].extract_text(), f"page {n} of the file")

    def test_reads_on_in_one_run(self) -> None:
        with Counted() as counted, pdfblood.open(many_pages(300)) as pdf:
            texts = [p.extract_text() for p in pdf.pages]
        self.assertEqual(texts, [f"page {n} of the file" for n in range(1, 301)])
        self.assertEqual([c[0] for c in counted.started], ["info", "text", "text"])

    def test_one_page_leaves_nothing_running(self) -> None:
        with Counted() as counted, pdfblood.open(many_pages(300)) as pdf:
            pdf.pages[0].extract_text()
            pdf.pages[0].extract_text()
            self.assertEqual(len(counted.started), 2)
            self.assertFalse(pdf._file.live)

    def test_side_by_side(self) -> None:
        with Counted() as counted, pdfblood.open(many_pages(50)) as pdf:
            for n, page in enumerate(pdf.pages, 1):
                self.assertEqual(page.extract_text(), f"page {n} of the file")
                self.assertEqual(len(page.extract_words()), 5)
                self.assertEqual(page.extract_tables(), [])
                for x in range(6):
                    page.crop((x, 0, 612, 792)).extract_text()
            self.assertLessEqual(len(pdf._file.slots), 16)
            self.assertLessEqual(len(pdf._file.live), 4)

    def test_tables_that_go_on(self) -> None:
        """The page before is known in every way of getting to a page."""
        found = []
        for file in sorted(CASES.glob("*.pdf")):
            out = command("tables", "--json", str(file), PDFBLOOD_PASSWORD="contraseña")
            if "continues_page" in out:
                found.append((str(file), [p.get("continues_page") for p in json.loads(out)["pages"]]))
        self.assertTrue(found)
        warnings.simplefilter("ignore")
        for file, want in found:
            with pdfblood.open(file) as pdf:
                self.assertEqual([p.continues_page for p in pdf.pages], want)
            with pdfblood.open(file) as pdf:
                self.assertEqual([p.continues_page for p in reversed(pdf.pages)], want[::-1])
            with Counted() as counted, pdfblood.open(file) as pdf:
                for page, before in zip(pdf.pages, want):
                    page.extract_tables()
                    self.assertEqual(page.continues_page, before)
                self.assertLessEqual(len(counted.started), 3)

    # ---- Trouble ----

    def test_errors(self) -> None:
        with self.assertRaises(FileNotFoundError):
            pdfblood.open("there-is-no-such-file.pdf")
        with self.assertRaises(OSError):
            pdfblood.open(str(CASES))
        with self.assertRaises(pdfblood.PdfbloodError) as caught:
            pdfblood.open(b"no PDF at all")
        self.assertEqual(caught.exception.code, "invalid_pdf")
        with self.assertRaises(pdfblood.PdfbloodError):
            pdfblood.open(b"")
        with pdfblood.open(many_pages(1)) as pdf:
            with self.assertRaises(pdfblood.UsageError):
                pdf.pages[0].extract_tables({"nonsense": 1})  # type: ignore[typeddict-unknown-key]
            with self.assertRaises(ValueError):
                pdf.pages[0].extract_text(x_tolerance=-1)
            # and it goes on
            self.assertEqual(pdf.pages[0].extract_text(), "page 1 of the file")
        again = pickle.loads(pickle.dumps(caught.exception))
        self.assertEqual((type(again), str(again), again.code), (type(caught.exception), str(caught.exception), "invalid_pdf"))

    def test_partial_page(self) -> None:
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            with pdfblood.open(case("C7-truncated-flate.pdf")) as pdf:
                self.assertEqual(pdf.pages[0].extract_text(), "first line")
                pdf.pages[0].extract_words()
                self.assertEqual([(m.kind, m.code) for m in pdf.messages], [("error", "damaged_stream")])
        # said once, and for the line that asked
        self.assertEqual([(w.category, os.path.basename(w.filename)) for w in seen], [(pdfblood.PartialWarning, os.path.basename(__file__))])
        self.assertIn("page 1: part of the page could not be read", str(seen[0].message))

    def test_partial_in_the_middle(self) -> None:
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            with pdfblood.open(many_pages(6, damaged=4)) as pdf:
                counts = []
                for page in pdf.pages:
                    page.extract_text()
                    counts.append(len(seen))
        self.assertEqual(counts, [0, 0, 0, 1, 1, 1])
        self.assertIs(seen[0].category, pdfblood.PartialWarning)

    def test_notes_are_warnings_of_their_own(self) -> None:
        with self.assertWarns(pdfblood.PdfbloodWarning) as caught, pdfblood.open(case("F5-no-widths.pdf")) as pdf:
            self.assertEqual(pdf.pages[0].extract_text(), "ABC")
        self.assertNotIsInstance(caught.warning, pdfblood.PartialWarning)

    def test_warnings_as_errors(self) -> None:
        warnings.simplefilter("ignore")
        with pdfblood.open(many_pages(6, damaged=4)) as pdf:
            warnings.simplefilter("error")
            with self.assertRaises(pdfblood.PartialWarning):
                for page in pdf.pages:
                    page.extract_text()
            self.assertEqual(pdf.pages[4].extract_text(), "page 5 of the file")

    def test_closed(self) -> None:
        pdf = pdfblood.open(many_pages(30))
        page = pdf.pages[0]
        page.extract_text()
        pdf.close()
        pdf.close()
        with self.assertRaises(ValueError):
            page.extract_text()

    def test_file_changes(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.pdf")
            pathlib.Path(path).write_bytes(many_pages(3))
            with pdfblood.open(path) as pdf:
                os.unlink(path)
                with self.assertRaises(pdfblood.PdfbloodError) as caught:
                    pdf.pages[0].extract_text()
                self.assertEqual(caught.exception.code, "io_error")

    def test_no_program(self) -> None:
        old = os.environ.get("PDFBLOOD_BINARY")
        os.environ["PDFBLOOD_BINARY"] = os.path.join(tempfile.gettempdir(), "there-is-no-such-program")
        try:
            with self.assertRaises(FileNotFoundError):
                pdfblood.open(many_pages(1))
        finally:
            if old is None:
                del os.environ["PDFBLOOD_BINARY"]
            else:
                os.environ["PDFBLOOD_BINARY"] = old

    @unittest.skipIf(os.name == "nt", "a shell script stands in for the program")
    def test_program_that_fails(self) -> None:
        """Whatever becomes of the program, the caller gets an exception and can go on."""
        first = '{"file":"a","page":1,"result":"one","error":null}'
        limit = '{"file":"a","page":null,"result":null,"error":{"code":"limit_exceeded","message":"too much"}}'
        cases = {
            "killed": (f"echo '{first}'; kill -9 $$", "internal_error"),
            "half a line": (f"echo '{first}'; printf '{{\"file\":\"a\",\"pa'", "internal_error"),
            "at its ceiling": (f"echo '{first}'; echo '{limit}'; exit 6", "limit_exceeded"),
            "a fault it reports": (f"echo '{first}'; echo 'pdfblood: error[internal_error]: pdfblood itself failed on this file' >&2; exit 7", "internal_error"),
            "nothing": ("exit 0", "internal_error"),
        }
        info = '{"encrypted":false,"page_count":3,"pages":[{"page":1,"width":1.0,"height":1.0,"rotation":0,"has_text":true}]}'
        old = os.environ.get("PDFBLOOD_BINARY")
        with tempfile.TemporaryDirectory() as folder:
            program = pathlib.Path(folder, "pdfblood")
            os.environ["PDFBLOOD_BINARY"] = str(program)
            try:
                for name, (script, code) in cases.items():
                    with self.subTest(name):
                        program.write_text(f"#!/bin/sh\nif [ $1 = info ]; then echo '{info}'; exit 0; fi\n{script}\n")
                        program.chmod(0o755)
                        with pdfblood.open(case("A1-statement.pdf")) as pdf:
                            # Markdown reads on from the first page
                            if name != "nothing":
                                self.assertEqual(pdf.pages[0].extract_markdown(), "one")
                            with self.assertRaises(pdfblood.PdfbloodError) as caught:
                                pdf.pages[1].extract_markdown()
                            self.assertEqual(caught.exception.code, code)
                            self.assertEqual(pdf.pages[0].width, 1.0)
            finally:
                if old is None:
                    del os.environ["PDFBLOOD_BINARY"]
                else:
                    os.environ["PDFBLOOD_BINARY"] = old

    # ---- What is left behind ----

    def left(self) -> int:
        if not sys.platform.startswith("linux"):
            return 0
        own = os.path.realpath(pdfblood.find_program())
        count = 0
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                status = pathlib.Path(f"/proc/{pid}/status").read_text()
                if os.readlink(f"/proc/{pid}/exe") == own and "State:\tZ" not in status:
                    count += 1
            except OSError:
                pass
        return count

    def assert_nothing_left(self, before: int) -> None:
        for _ in range(100):
            if self.left() <= before:
                return
            time.sleep(0.02)
        self.fail("a program is still running")

    def test_nothing_runs_on(self) -> None:
        big = many_pages(20000)
        before = self.left()
        with pdfblood.open(big) as pdf:
            for page in pdf.pages[:3]:
                page.extract_text()
            self.assertTrue(pdf._file.live)
        self.assert_nothing_left(before)
        # and when nobody closes it
        pdf = pdfblood.open(big)
        for page in pdf.pages[:3]:
            page.extract_text()
        del pdf, page
        gc.collect()
        self.assert_nothing_left(before)

    def test_threads(self) -> None:
        wrong = []
        with pdfblood.open(many_pages(60)) as pdf:

            def read(first: int) -> None:
                for n in range(first, 61, 4):
                    if pdf.pages[n - 1].extract_text() != f"page {n} of the file":
                        wrong.append(n)

            threads = [threading.Thread(target=read, args=(k,)) for k in (1, 2, 3, 4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(wrong, [])

    def test_command_as_a_module(self) -> None:
        run = subprocess.run([sys.executable, "-m", "pdfblood", "--version"], capture_output=True, text=True, timeout=60)
        self.assertEqual((run.returncode, run.stdout), (0, f"pdfblood {pdfblood.__version__}\n"))


if __name__ == "__main__":
    unittest.main()
