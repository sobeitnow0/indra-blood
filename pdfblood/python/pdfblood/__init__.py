"""Read PDFs: text, words, tables, Markdown, and what needs OCR. Make new ones: merge, split, rotate, fill forms.

    import pdfblood

    with pdfblood.open("report.pdf") as pdf:
        for page in pdf.pages:
            print(page.extract_text())
            for table in page.extract_tables():
                print(table)

Every file is read by the pdfblood program that comes with this package, in a process of its own: a damaged or hostile
file can cost an exception, never the program that asked. What could not be read completely gives a `PartialWarning`.
"""

from ._document import PDF, Page, Pages, Source, open
from ._edit import extract_images, fill_form, merge, read_form, rotate, select_pages, split
from ._messages import Message, OutputExistsError, PartialWarning, PasswordError, PdfbloodError, PdfbloodWarning, UsageError
from ._program import find_program
from ._types import Char, Field, FieldPlace, Form, ImageData, ImageFile, ImagePlace, Info, Inspection, LargeImage, OcrArea, PageInfo, PageInspection, PartData, PartFile, Problem, Table, TableSettings, Word

__version__ = "0.2.0"

__all__ = [
    "PDF",
    "Char",
    "Field",
    "FieldPlace",
    "Form",
    "ImageData",
    "ImageFile",
    "ImagePlace",
    "Info",
    "Inspection",
    "LargeImage",
    "Message",
    "OcrArea",
    "OutputExistsError",
    "Page",
    "PageInfo",
    "PageInspection",
    "Pages",
    "PartData",
    "PartFile",
    "PartialWarning",
    "PasswordError",
    "PdfbloodError",
    "PdfbloodWarning",
    "Problem",
    "Source",
    "Table",
    "TableSettings",
    "UsageError",
    "Word",
    "__version__",
    "extract_images",
    "fill_form",
    "find_program",
    "merge",
    "open",
    "read_form",
    "rotate",
    "select_pages",
    "split",
]
