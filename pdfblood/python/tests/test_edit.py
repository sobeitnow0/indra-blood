"""Tests of the functions that make new files, against the command. Only the standard library; run as test_pdfblood.py is."""

import hashlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
import warnings

import pdfblood
from test_pdfblood import case, many_pages


def form() -> bytes:
    """A form with a text field, a checkbox, a list of several values, and a field that cannot be written."""
    helvetica = b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"
    on = b"<</Type/XObject/Subtype/Form/BBox[0 0 10 10]/Length 14>>stream\n0 0 10 10 re f\nendstream"

    def widget(body: bytes, box: bytes) -> bytes:
        return b"<</Type/Annot/Subtype/Widget/P 3 0 R/F 4/Rect[%s]%s>>" % (box, body)

    objects = [
        b"<</Type/Catalog/Pages 2 0 R/AcroForm<</Fields[4 0 R 5 0 R 6 0 R 7 0 R]/DA(/Helv 0 Tf 0 g)/DR<</Font<</Helv 8 0 R>>>>>>>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 300]/Annots[4 0 R 5 0 R 6 0 R 7 0 R]>>",
        widget(b"/FT/Tx/T(name)/TU(Your name)/MaxLen 20", b"10 270 150 290"),
        widget(b"/FT/Btn/T(agree)/AS/Off/AP<</N<</On 9 0 R>>>>", b"10 110 20 120"),
        widget(b"/FT/Ch/Ff 2097152/T(days)/Opt[(Mon)(Tue)(Wed)]", b"10 30 110 75"),
        widget(b"/FT/Tx/T(fixed)/Ff 1/V(as it is)", b"10 140 110 160"),
        helvetica,
        on,
    ]
    out = bytearray(b"%PDF-1.7\n")
    places = []
    for n, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % p for p in places)
    return bytes(out + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start))


def texts(source: pdfblood.Source) -> "list[str]":
    with pdfblood.open(source) as pdf:
        return [page.extract_text() for page in pdf.pages]


def line(n: int) -> str:
    return f"page {n} of the file"


class Test(unittest.TestCase):
    def setUp(self) -> None:
        catcher = warnings.catch_warnings()
        catcher.__enter__()
        self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("error")
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        # what the functions put in the folder for temporary files has to be gone too
        self.temporary = self.folder / "temporary"
        self.temporary.mkdir()
        old, tempfile.tempdir = tempfile.tempdir, str(self.temporary)
        self.addCleanup(setattr, tempfile, "tempdir", old)
        self.ten = self.folder / "ten.pdf"
        self.ten.write_bytes(many_pages(10))
        self.before = hashlib.sha256(self.ten.read_bytes()).digest()

    def tearDown(self) -> None:
        self.assertEqual(hashlib.sha256(self.ten.read_bytes()).digest(), self.before, "a source was changed")
        self.assertEqual(os.listdir(self.temporary), [])

    def command(self, *arguments: str, **more: str) -> bytes:
        run = subprocess.run([pdfblood.find_program(), *arguments], capture_output=True, cwd=self.folder, env={**os.environ, **more}, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    # ---- One PDF ----

    def test_same_as_the_command(self) -> None:
        two = case("A8-two-pages.pdf")
        ten = str(self.ten)
        for arguments, call in (
            (["merge", ten, "--pages", "2-4", two], lambda out: pdfblood.merge([(ten, [2, 3, 4]), two], out)),
            (["rotate", ten, "--by", "90", "--pages", "1,3"], lambda out: pdfblood.rotate(ten, 90, out, pages=[1, 3])),
            (["pages", ten, "--keep", "3,1-2"], lambda out: pdfblood.select_pages(ten, out, keep=[3, 1, 2])),
            (["pages", ten, "--drop", "4-"], lambda out: pdfblood.select_pages(ten, out, drop="4-")),
        ):
            with self.subTest(arguments[0]):
                self.command(*arguments, "-o", "want.pdf", "--force")
                want = (self.folder / "want.pdf").read_bytes()
                self.assertEqual(call(None), want)
                path = self.folder / f"{arguments[0]}{arguments[3]}.pdf"
                self.assertEqual(call(path), path)
                self.assertEqual(path.read_bytes(), want)

    def test_merge(self) -> None:
        ten = self.ten.read_bytes()
        with self.ten.open("rb") as file:
            out = pdfblood.merge([(ten, 1), (io.BytesIO(ten), "3"), (self.ten, [5, 4]), (file, range(7, 9))])
        self.assertEqual(texts(out), [line(n) for n in (1, 3, 5, 4, 7, 8)])
        for wrong in (str(self.ten), ten, self.ten):
            with self.assertRaises(TypeError):
                pdfblood.merge(wrong)  # type: ignore[arg-type]
        with self.assertRaises(pdfblood.UsageError):
            pdfblood.merge([])

    def test_rotate(self) -> None:
        with pdfblood.open(pdfblood.rotate(pdfblood.rotate(self.ten, 90, pages=2), 180)) as pdf:
            self.assertEqual([page.rotation for page in pdf.pages[:3]], [180, 270, 180])
        with self.assertRaises(ValueError):
            pdfblood.rotate(self.ten, 45)

    def test_select(self) -> None:
        self.assertEqual(texts(pdfblood.select_pages(self.ten, keep=[9, 2, 2])), [line(n) for n in (9, 2, 2)])
        self.assertEqual(texts(pdfblood.select_pages(self.ten, keep="z-8")), [line(n) for n in (10, 9, 8)])
        for wrong in ({}, {"keep": 1, "drop": 2}, {"keep": []}, {"keep": 11}, {"keep": 0}, {"keep": -1}):
            with self.subTest(wrong), self.assertRaises(pdfblood.UsageError):
                pdfblood.select_pages(self.ten, **wrong)

    def test_outputs(self) -> None:
        out = self.folder / "out.pdf"
        pdfblood.rotate(self.ten, 90, out)
        first = out.read_bytes()
        with self.assertRaises(FileExistsError) as caught:
            pdfblood.rotate(self.ten, 180, out)
        self.assertIsInstance(caught.exception, pdfblood.OutputExistsError)
        self.assertIn("overwrite=True", str(caught.exception))
        self.assertEqual(out.read_bytes(), first)
        pdfblood.rotate(self.ten, 180, str(out), overwrite=True)
        self.assertNotEqual(out.read_bytes(), first)
        with self.assertRaises(pdfblood.UsageError):
            pdfblood.rotate(self.ten, 90, self.ten, overwrite=True)
        with self.assertRaises(pdfblood.PdfbloodError):
            pdfblood.rotate(self.ten, 90, self.folder / "no" / "such" / "folder.pdf")
        here = os.getcwd()
        os.chdir(self.folder)
        try:
            self.assertEqual(pdfblood.rotate("ten.pdf", 90, "-"), pathlib.Path("-"))
            self.assertEqual(pathlib.Path("-").read_bytes(), first)
        finally:
            os.chdir(here)

    # ---- Several files ----

    def test_split(self) -> None:
        parts = pdfblood.split(self.ten, self.folder / "parts", every=4)
        self.assertEqual([(p["first_page"], p["last_page"]) for p in parts], [(1, 4), (5, 8), (9, 10)])
        self.assertEqual([p["output"].parent for p in parts], [self.folder / "parts"] * 3)
        self.assertEqual([p["output"].stat().st_size for p in parts], [p["bytes"] for p in parts])
        want = json.loads(self.command("split", "ten.pdf", "--every", "4", "-o", "want", "--json"))["files"]
        self.assertEqual([p["output"].name for p in parts], [os.path.basename(p["output"]) for p in want])
        held = pdfblood.split(self.ten.read_bytes(), ranges=["1-2", (9, 10)])
        self.assertEqual([texts(p["data"]) for p in held], [[line(1), line(2)], [line(9), line(10)]])
        self.assertEqual(len(pdfblood.split(self.ten, pages="3-5")), 3)
        with self.assertRaises(FileExistsError):
            pdfblood.split(self.ten, self.folder / "parts", every=4)
        with self.assertRaises(pdfblood.UsageError):
            pdfblood.split(self.ten, bookmarks=True)

    def test_odd_directory(self) -> None:
        directory = self.folder / "ñ 文\\ '\""
        if os.name == "nt":
            directory = self.folder / "ñ 文 '"
        for part in pdfblood.split(self.ten, directory, pages=[1, 2]):
            self.assertTrue(part["output"].is_file())
        for image in pdfblood.extract_images(case("E1-inline-grey.pdf"), directory):
            assert image["path"] is not None
            self.assertTrue(image["path"].is_file())

    def test_images(self) -> None:
        name = case("E1-inline-grey.pdf")
        want = json.loads(self.command("images", name, "-o", "want", "--json"))["images"]
        self.assertTrue(want)
        written = pdfblood.extract_images(name, self.folder / "images")
        held = pdfblood.extract_images(pathlib.Path(name).read_bytes())
        for one, two, three in zip(want, written, held):
            data = (self.folder / one.pop("path")).read_bytes()
            path = two.pop("path")  # type: ignore[misc]
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(three.pop("data"), data)  # type: ignore[misc]
            self.assertEqual((one, one), (two, three))
        self.assertEqual((len(written), len(held)), (len(want), len(want)))
        with self.assertRaises(FileExistsError):
            pdfblood.extract_images(name, self.folder / "images")
        with self.assertWarns(pdfblood.PdfbloodWarning):
            self.assertEqual(pdfblood.extract_images(name, min_size=(1000, 1000)), [])

    # ---- Forms ----

    def test_forms(self) -> None:
        path = self.folder / "form.pdf"
        path.write_bytes(form())
        found = pdfblood.read_form(path)
        self.assertEqual(found, json.loads(self.command("form", "form.pdf", "--json")))
        self.assertEqual([f["name"] for f in found["fields"]], ["name", "agree", "days", "fixed"])
        values = {"name": "José (1)", "agree": True, "days": ["Mon", "Wed"]}
        (self.folder / "values.json").write_text(json.dumps(values))
        want = self.command("form", "form.pdf", "--fill", "values.json", "-o", "-")
        self.assertEqual(pdfblood.fill_form(path, values), want)
        self.assertEqual(pdfblood.fill_form(form(), values), want)
        out = pdfblood.fill_form(path, values, self.folder / "filled.pdf")
        self.assertEqual(out.read_bytes(), want)

        def value_of(source: pdfblood.Source) -> dict:
            return {f["name"]: f["value"] for f in pdfblood.read_form(source)["fields"]}

        self.assertEqual(value_of(out), {"name": "José (1)", "agree": "On", "days": ["Mon", "Wed"], "fixed": "as it is"})
        # what was read can be changed and given back
        again = pdfblood.read_form(out)
        again["fields"][0]["value"] = "Ada"
        self.assertEqual(value_of(pdfblood.fill_form(out, again))["name"], "Ada")
        flat = pdfblood.fill_form(out, flatten=True)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.assertEqual(pdfblood.read_form(flat)["fields"], [])
            self.assertIn("José (1)", texts(flat)[0])

    def test_values_that_do_not_fit(self) -> None:
        out = self.folder / "out.pdf"
        with self.assertRaises(ValueError) as caught:
            pdfblood.fill_form(form(), {"name": "x" * 21, "nam": 1, "fixed": "other", "days": "Sun"}, out)
        self.assertEqual(caught.exception.code, "bad_value")
        for words in ("at most 20", 'no field "nam"', "fixed", "days"):
            self.assertIn(words, str(caught.exception))
        self.assertFalse(out.exists())

    # ---- What the caller hears ----

    def test_encrypted(self) -> None:
        name = case("D7-password-latin1.pdf")
        with self.assertRaises(pdfblood.PasswordError) as caught:
            pdfblood.merge([name, self.ten])
        self.assertNotIn("PDFBLOOD_PASSWORD", str(caught.exception))
        with self.assertWarnsRegex(pdfblood.PdfbloodWarning, "the output is not") as seen:
            out = pdfblood.rotate(name, 90, password="contraseña")
        self.assertEqual(os.path.basename(seen.filename), os.path.basename(__file__))
        with pdfblood.open(out) as pdf:
            self.assertFalse(pdf.encrypted)

    def test_what_is_damaged(self) -> None:
        cut = self.ten.read_bytes()
        cut = cut[: cut.index(b"page 7 of")]
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            out = pdfblood.merge([self.ten, (cut, "1-2"), (cut, "1")])
        self.assertIn(pdfblood.PartialWarning, [w.category for w in seen])
        self.assertFalse([w for w in seen if str(self.temporary) in str(w.message)], "a message names a temporary file")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.assertEqual(texts(out)[10:], [line(1), line(2), line(1)])
        with self.assertRaises(pdfblood.PdfbloodError) as caught:
            pdfblood.merge([self.ten, b"no PDF"])
        self.assertEqual(caught.exception.code, "invalid_pdf")
        with self.assertRaises(FileNotFoundError):
            pdfblood.rotate(self.folder / "nothing.pdf", 90)


if __name__ == "__main__":
    unittest.main()
