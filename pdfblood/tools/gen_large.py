"""Writes a PDF of about the given size: pages with one incompressible image and a line of text.

  gen_large.py OUT MEGABYTES
"""

import os
import sys


def main() -> None:
    path, size = sys.argv[1], int(sys.argv[2])
    pages = max(1, size // 4)
    image_size = size * 1_000_000 // pages
    offsets: dict[int, int] = {}
    with open(path, "wb") as f:
        f.write(b"%PDF-1.7\n")

        def obj(number: int, body: bytes) -> None:
            offsets[number] = f.tell()
            f.write(b"%d 0 obj\n%s\nendobj\n" % (number, body))

        obj(1, b"<< /Type /Catalog /Pages 2 0 R >>")
        obj(2, b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % (4 + 3 * i) for i in range(pages)), pages))
        obj(3, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        for i in range(pages):
            page, content, image = 4 + 3 * i, 5 + 3 * i, 6 + 3 * i
            obj(page, b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> /XObject << /Im %d 0 R >> >> >>" % (content, image))
            text = b"q 500 0 0 500 50 100 cm /Im Do Q BT /F1 12 Tf 72 700 Td (scanned page %d with a caption) Tj ET" % i
            obj(content, b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text))
            data = os.urandom(image_size)
            obj(image, b"<< /Type /XObject /Subtype /Image /Width 1000 /Height 1000 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n%s\nendstream" % (len(data), data))
        start = f.tell()
        count = 4 + 3 * pages
        f.write(b"xref\n0 %d\n0000000000 65535 f \n" % count)
        for n in range(1, count):
            f.write(b"%010d 00000 n \n" % offsets[n])
        f.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (count, start))


if __name__ == "__main__":
    main()
