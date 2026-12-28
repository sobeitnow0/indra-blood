"""Does one task on one file with one Python engine and prints the seconds it took, start-up left out.

worker.py ENGINE TASK SMALL_FILE FOLDER FILE...

What a task writes goes into FOLDER. `merge` takes several files, the others one.

The engine is imported and used once on a small file first, so that loading code and models is not counted.
opendataloader starts a Java process for every call: the time of the call for the small file is taken off.
"""

import json
import logging
import pathlib
import sys
import tempfile
import time


def pymupdf_text():
    import pymupdf

    def work(path):
        with pymupdf.open(path) as pdf:
            return sum(len(page.get_text()) for page in pdf)

    return work


def pdfplumber_pages(task):
    import pdfplumber

    def work(path):
        size = 0
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                size += len(page.extract_text()) if task == "text" else sum(len(t) for t in page.extract_tables())
                page.close()
        return size

    return work


def pymupdf4llm_markdown():
    import pymupdf4llm

    return lambda path: len(pymupdf4llm.to_markdown(path, use_ocr=False, show_progress=False))


def markitdown_markdown():
    from markitdown import MarkItDown

    converter = MarkItDown()
    return lambda path: len(converter.convert(path).text_content)


def opendataloader_markdown():
    import opendataloader_pdf

    def work(path):
        with tempfile.TemporaryDirectory() as out:
            opendataloader_pdf.convert(path, output_dir=out, format="markdown", image_output="off", quiet=True)
            return sum(len(p.read_text()) for p in pathlib.Path(out).rglob("*.md"))

    return work


def pymupdf_pictures(out):
    import pymupdf

    def work(path):
        size, seen = 0, set()
        with pymupdf.open(path) as pdf:
            for page in pdf:
                for number, *_ in page.get_images():
                    if number not in seen:
                        seen.add(number)
                        picture = pdf.extract_image(number)
                        size += (out / f"{number}.{picture['ext']}").write_bytes(picture["image"])
        return size

    return work


def pypdf_edit(task, out):
    from pypdf import PdfReader, PdfWriter

    def merge(*paths):
        writer = PdfWriter()
        for path in paths:
            writer.append(path)
        writer.write(out / "new.pdf")

    def split(path):
        for i, page in enumerate(PdfReader(path).pages):
            writer = PdfWriter()
            writer.add_page(page)
            writer.write(out / f"{i}.pdf")

    def rotate(path):
        writer = PdfWriter(clone_from=path)
        for page in writer.pages:
            page.rotate(90)
        writer.write(out / "new.pdf")

    return {"merge": merge, "split": split, "rotate": rotate}[task]


def main() -> None:
    engine, task, small, folder, *paths = sys.argv[1:]
    out = pathlib.Path(folder)
    logging.disable(logging.CRITICAL)
    work = {
        "PyMuPDF": lambda: pymupdf_pictures(out) if task == "pictures" else pymupdf_text(),
        "pypdf": lambda: pypdf_edit(task, out),
        "pdfplumber": lambda: pdfplumber_pages(task),
        "PyMuPDF4LLM": pymupdf4llm_markdown,
        "MarkItDown": markitdown_markdown,
        "opendataloader": opendataloader_markdown,
    }[engine]()
    work(small)
    start = time.perf_counter()
    work(small)
    call = time.perf_counter() - start
    for made in out.iterdir():
        made.unlink()
    start = time.perf_counter()
    size = work(*paths)
    seconds = time.perf_counter() - start
    if engine == "opendataloader":
        seconds = max(0.0, seconds - call)
    print("\n" + json.dumps({"seconds": seconds, "size": size}))


if __name__ == "__main__":
    main()
