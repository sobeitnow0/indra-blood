"""End-to-end tests of `images`: PDFs built here with pictures of every colour kind, and the pixels that must come out."""

import json
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from cli_test import BIN, ROOT, pdf, stream  # noqa: E402
from processes import may_link  # noqa: E402

WORK = ROOT / "build" / "images"
failures: list[str] = []
checks = 0


def check(name: str, got, want) -> None:
    global checks
    checks += 1
    if got != want:
        failures.append(f"{name}: got {str(got)[:300]}, not {str(want)[:300]}")


def png(path: str):
    """Width, height and the pixels as (r, g, b, opacity), with 16-bit samples cut to 8."""
    d = pathlib.Path(path).read_bytes()
    assert d[:8] == b"\x89PNG\r\n\x1a\n"
    at, packed, palette, clear = 8, b"", b"", b""
    while at < len(d):
        n = struct.unpack(">I", d[at:at + 4])[0]
        name, body = d[at + 4:at + 8], d[at + 8:at + 8 + n]
        assert zlib.crc32(name + body) == struct.unpack(">I", d[at + 8 + n:at + 12 + n])[0]
        if name == b"IHDR":
            width, height, bits, kind = struct.unpack(">IIBB", body[:10])
        elif name == b"IDAT":
            packed += body
        elif name == b"PLTE":
            palette = body
        elif name == b"tRNS":
            clear = body
        at += 12 + n
    parts = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind]
    stride, step = (width * parts * bits + 7) // 8, max(parts * bits // 8, 1)
    rows, above, d = [], bytes(stride), zlib.decompress(packed)
    for y in range(height):
        f, row = d[y * (stride + 1)], bytearray(d[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a, b, c = row[i - step] if i >= step else 0, above[i], above[i - step] if i >= step else 0
            p = a + b - c
            guess = [0, a, b, (a + b) // 2, min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]][f]
            row[i] = (row[i] + guess) & 255
        rows.append(bytes(row))
        above = bytes(row)
    out = []
    for row in rows:
        def sample(k):
            if bits == 16:
                return row[2 * k]
            v = row[k * bits // 8] >> (8 - bits - k * bits % 8) & ((1 << bits) - 1)
            return v if kind == 3 else v * 255 // ((1 << bits) - 1)
        for x in range(width):
            s = [sample(x * parts + k) for k in range(parts)]
            if kind == 3:
                out.append((*palette[3 * s[0]:3 * s[0] + 3], clear[s[0]] if s[0] < len(clear) else 255))
            elif kind in (0, 4):
                out.append((s[0], s[0], s[0], s[1] if kind == 4 else 255))
            else:
                out.append((*s[:3], s[3] if kind == 6 else 255))
    return width, height, out


def image(width: int, height: int, data: bytes, entries: str) -> bytes:
    return stream(data, b"/Type /XObject /Subtype /Image /Width %d /Height %d %s " % (width, height, entries.encode()))


def one_page(content: bytes, images: list[bytes], resources: str = "", more: list[bytes] = []) -> bytes:
    """Pictures I0, I1, ... are the objects from 5 on, and `more` follow them."""
    names = " ".join(f"/I{i} {5 + i} 0 R" for i in range(len(images)))
    page = f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R /Resources << /XObject << {names} >> {resources} >> >>"
    return pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", page.encode(), stream(content), *images, *more])


def run(name: str, data: bytes, *args: str, status: int = 0):
    folder = WORK / name
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    (folder / "in.pdf").write_bytes(data)
    r = subprocess.run([BIN, "images", str(folder / "in.pdf"), "-o", str(folder / "out"), "--json", *args], capture_output=True, text=True, timeout=60)
    check(f"{name}: status", (r.returncode, r.stderr if r.returncode != status else ""), (status, ""))
    return json.loads(r.stdout)["images"] if r.stdout else [], r.stderr


def drawn(name: str, picture: bytes, *more: bytes, before: str = "", status: int = 0):
    """The pixels of one picture; objects 6 and on are `more`."""
    found, _ = run(name, one_page(f"{before} q 50 0 0 50 10 10 cm /I0 Do Q".encode(), [picture], more=list(more)), status=status)
    check(f"{name}: pictures", len(found), 1)
    return png(found[0]["path"]) if found and found[0]["path"] else (0, 0, [])


def opaque(*colours):
    return [(*c, 255) for c in colours]


def colours() -> None:
    red, green, blue, white = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)
    rgb = bytes(sum((red, green, blue, white), ()))
    check("rgb", drawn("rgb", image(2, 2, rgb, "/ColorSpace /DeviceRGB /BitsPerComponent 8")), (2, 2, opaque(red, green, blue, white)))
    check("rgb turned round", drawn("rgb-decode", image(2, 2, rgb, "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Decode [1 0 1 0 1 0]"))[2], opaque((0, 255, 255), (255, 0, 255), (255, 255, 0), (0, 0, 0)))
    packed = zlib.compress(b"\x00" + rgb[:6] + b"\x02" + bytes((rgb[6 + i] - rgb[i]) & 255 for i in range(6)))
    check("packed as PNG", drawn("rgb-packed", image(2, 2, packed, "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /DecodeParms << /Predictor 15 /Colors 3 /Columns 2 >>"))[2], opaque(red, green, blue, white))
    check("rgb of 4 bits", drawn("rgb4", image(2, 1, bytes((0xF0, 0x08, 0x80)), "/ColorSpace /DeviceRGB /BitsPerComponent 4"))[2], opaque((255, 0, 0), (136, 136, 0)))
    check("grey of 2 bits", drawn("grey2", image(4, 1, b"\x1b", "/ColorSpace /DeviceGray /BitsPerComponent 2"))[2], opaque(*[(v,) * 3 for v in (0, 85, 170, 255)]))
    check("grey of 16 bits", drawn("grey16", image(2, 1, b"\x12\x34\xff\xff", "/ColorSpace /DeviceGray /BitsPerComponent 16"))[2], opaque((0x12,) * 3, white))
    check("table", drawn("table", image(4, 1, b"\x1b", "/ColorSpace [/Indexed /DeviceRGB 3 <FF000000FF000000FFFFFFFF>] /BitsPerComponent 2"))[2], opaque(red, green, blue, white))
    check("table backwards", drawn("table-decode", image(4, 1, b"\x1b", "/ColorSpace [/Indexed /DeviceRGB 3 <FF000000FF000000FFFFFFFF>] /BitsPerComponent 2 /Decode [3 0]"))[2], opaque(white, blue, green, red))
    check("inks", drawn("cmyk", image(3, 1, bytes((0, 0, 0, 0, 0, 255, 255, 0, 255, 0, 0, 0)), "/ColorSpace /DeviceCMYK /BitsPerComponent 8"))[2], opaque(white, (237, 28, 36), (0, 174, 239)))
    check("black ink", drawn("black", image(3, 1, b"\x00\x80\xff", "/ColorSpace [/Separation /Black /DeviceCMYK << /FunctionType 2 /Domain [0 1] /C0 [0 0 0 0] /C1 [0 0 0 1] /N 1 >>] /BitsPerComponent 8"))[2], opaque(white, (127,) * 3, (0, 0, 0)))
    spot = "/ColorSpace [/Separation /Spot /DeviceRGB << /FunctionType 2 /Domain [0 1] /C0 [1 1 1] /C1 [1 0 0] /N 1 >>] /BitsPerComponent 8"
    check("a spot colour", drawn("spot", image(2, 1, b"\x00\xff", spot))[2], opaque(white, red))
    program = stream(b"{ exch pop dup 1 exch sub exch 0 }", b"/FunctionType 4 /Domain [0 1 0 1] /Range [0 1 0 1 0 1] ")
    check("two inks through a program", drawn("devicen", image(2, 1, b"\x00\xff\xff\x00", "/ColorSpace [/DeviceN [/A /B] /DeviceRGB 6 0 R] /BitsPerComponent 8"), program)[2], opaque(green, red))
    check("Lab", drawn("lab", image(2, 1, bytes((255, 128, 128, 0, 128, 128)), "/ColorSpace [/Lab << /WhitePoint [0.9642 1 0.8249] /Range [-128 127 -128 127] >>] /BitsPerComponent 8"))[2], opaque(white, (0, 0, 0)))


def masks() -> None:
    base = "/ColorSpace /DeviceRGB /BitsPerComponent 8"
    rgb = bytes((10, 20, 30, 200, 100, 50))
    a, b = (10, 20, 30), (200, 100, 50)
    soft = image(2, 1, b"\x80\xff", "/ColorSpace /DeviceGray /BitsPerComponent 8")
    check("soft mask", drawn("soft", image(2, 1, rgb, base + " /SMask 6 0 R"), soft)[2], [(*a, 128), (*b, 255)])
    full = image(2, 1, b"\xff\xff", "/ColorSpace /DeviceGray /BitsPerComponent 8")
    check("a mask that hides nothing", drawn("soft-full", image(2, 1, rgb, base + " /SMask 6 0 R"), full)[2], opaque(a, b))
    fine = image(4, 2, bytes(range(0, 160, 20)), "/ColorSpace /DeviceGray /BitsPerComponent 8")
    check("a finer mask", drawn("soft-fine", image(2, 1, rgb, base + " /SMask 6 0 R"), fine), (4, 2, [(*(a if i % 4 < 2 else b), 20 * i) for i in range(8)]))
    matte = image(2, 1, b"\x80\xff", "/ColorSpace /DeviceGray /BitsPerComponent 8 /Matte [0 0 0]")
    check("a matte", drawn("matte", image(2, 1, rgb, base + " /SMask 6 0 R"), matte)[2], [(20, 40, 60, 128), (*b, 255)])
    hard = image(2, 1, b"\x40", "/ImageMask true /BitsPerComponent 1")
    check("hard mask", drawn("hard", image(2, 1, rgb, base + " /Mask 6 0 R"), hard)[2], [(*a, 255), (*b, 0)])
    check("colour key", drawn("key", image(2, 1, rgb, base + " /Mask [0 15 15 25 25 35]"))[2], [(*a, 0), (*b, 255)])
    check("colour key of a table", [p[3] for p in drawn("key-table", image(4, 1, b"\x1b", "/ColorSpace [/Indexed /DeviceRGB 3 <FF000000FF000000FFFFFFFF>] /BitsPerComponent 2 /Mask [1 2]"))[2]], [255, 0, 0, 255])
    stencil = image(2, 1, b"\x40", "/ImageMask true /BitsPerComponent 1")
    check("stencil", drawn("stencil", stencil, before="1 0 0 rg")[2], [(255, 0, 0, 255), (255, 255, 255, 0)])
    check("white stencil turned round", drawn("stencil-white", image(2, 1, b"\x40", "/ImageMask true /Decode [1 0]"), before="1 g")[2], [(0, 0, 0, 0), (255, 255, 255, 255)])
    check("stencil in a spot colour", drawn("stencil-spot", stencil, before="0 0 1 0 k")[2][0], (255, 242, 0, 255))


def files() -> None:
    """What is in the PDF as a file comes out as it is, unless that shows something else."""
    source = (ROOT / "tests/pictures/jpeg.pdf").read_bytes()
    at = source.index(b"\xff\xd8\xff")
    jpeg = source[at:source.index(b"\nendstream", at)]
    size = source[:at].rindex(b"/Width")
    width = int(source[size + 6:].split()[0])
    height = int(source[source[:at].rindex(b"/Height") + 7:].split()[0])
    parts = jpeg[jpeg.index(next(m for m in (b"\xff\xc0", b"\xff\xc2") if m in jpeg)) + 9]
    space = {1: "/DeviceGray", 3: "/DeviceRGB"}[parts]
    found, _ = run("jpeg", one_page(b"q 50 0 0 50 10 10 cm /I0 Do Q", [image(width, height, jpeg, f"/ColorSpace {space} /BitsPerComponent 8 /Filter /DCTDecode")]))
    check("jpeg", (found[0]["format"], found[0]["original"], pathlib.Path(found[0]["path"]).read_bytes() == jpeg), ("jpeg", True, True))
    headless = image(width, height, b"\0\0" + jpeg[2:], f"/ColorSpace {space} /BitsPerComponent 8 /Filter /DCTDecode")
    found, _ = run("jpeg-headless", one_page(b"q 50 0 0 50 10 10 cm /I0 Do Q", [headless]))
    check("jpeg without its first mark", (found[0]["format"], found[0]["original"]), ("png", False))
    hexed = image(width, height, jpeg.hex().encode() + b">", f"/ColorSpace {space} /BitsPerComponent 8 /Filter [/ASCIIHexDecode /DCTDecode]")
    found, _ = run("jpeg-hex", one_page(b"q 50 0 0 50 10 10 cm /I0 Do Q", [hexed]))
    check("jpeg in hexadecimal", pathlib.Path(found[0]["path"]).read_bytes() == jpeg, True)
    mask = image(1, 1, b"\x80", "/ColorSpace /DeviceGray /BitsPerComponent 8")
    found, _ = run("jpeg-mask", one_page(b"q 50 0 0 50 10 10 cm /I0 Do Q", [image(width, height, jpeg, f"/ColorSpace {space} /BitsPerComponent 8 /Filter /DCTDecode /SMask 6 0 R")], more=[mask]))
    check("jpeg with a mask", (found[0]["format"], {p[3] for p in png(found[0]["path"])[2]}), ("png", {128}))


def inks() -> None:
    """A JPEG of four inks stays a JPEG only where programs show it right: the numbers are light, and Adobe's marker says so."""
    source = (ROOT / "tests/pictures/jpeg.pdf").read_bytes()
    kinds = {}
    for title in (b"CMYK, stored as light", b"YCCK, stored as light"):
        entry = source[source.rindex(b"obj", 0, source.index(title)):]
        data = entry[entry.index(b"stream\n") + 7:entry.index(b"\nendstream")]
        size = [int(entry[entry.index(k) + len(k):].split()[0]) for k in (b"/Width", b"/Height")]
        kinds[title[:4].decode()] = (data, *size)
    for kind, (data, width, height) in kinds.items():
        at = data.index(b"\xff\xee")
        bare = data[:at] + data[at + 2 + int.from_bytes(data[at + 2:at + 4], "big"):]
        change = 1 if kind == "YCCK" else 0
        for marker, jpeg in (("marked", data), ("bare", bare)):
            for light in (True, False):
                entries = f"/ColorSpace /DeviceCMYK /BitsPerComponent 8 /Filter /DCTDecode /DecodeParms << /ColorTransform {change} >>" + (" /Decode [1 0 1 0 1 0 1 0]" if light else "")
                found, _ = run("inks", one_page(b"/I0 Do", [image(width, height, jpeg, entries)]))
                p, name = found[0], f"{kind}, {marker}, {'light' if light else 'inks'}"
                check(name, (p["format"], p["original"], p["approximate"]), ("jpeg" if light else "png", light and marker == "marked", True))
                if light:
                    out = pathlib.Path(p["path"]).read_bytes()
                    i = out.find(b"\xff\xee")
                    check(f"{name}: the marker", (out[i + 4:i + 9], out[i + 15], out[i + 16:] if marker == "bare" else b""), (b"Adobe", 2 * change, bare[2:] if marker == "bare" else b""))


def tuned() -> None:
    """Colours told by exponents and a matrix."""
    def shown(v: float) -> int:
        return round(255 * (12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055))
    def space(name: str, gamma: str, matrix: str = "") -> str:
        return f"/ColorSpace [/{name} << /WhitePoint [0.9505 1 1.089] /Gamma {gamma} {matrix} >>] /BitsPerComponent 8"
    srgb = "/Matrix [0.4124 0.2126 0.0193 0.3576 0.7152 0.1192 0.1805 0.0722 0.9505]"
    grey = drawn("cal-grey", image(3, 1, b"\x00\x80\xff", space("CalGray", "1")))[2]
    check("grey with exponent 1", [p[0] for p in grey], [0, shown(128 / 255), 255])
    usual = drawn("cal-usual", image(2, 1, b"\x00\x80\xff\x10\x20\x30", space("CalRGB", "[2.2 2.2 2.2]", srgb)))[2]
    check("as good as sRGB", usual, opaque((0, 128, 255), (16, 32, 48)))
    linear = drawn("cal-rgb", image(2, 1, b"\x80\x80\x80\xff\x00\x40", space("CalRGB", "[1 1 1]", srgb)))[2]
    want = [(shown(128 / 255),) * 3, (255, 0, shown(64 / 255))]
    check("light as it is", all(abs(a - b) <= 2 for p, q in zip(linear, want) for a, b in zip(p, q)), True)
    turned = drawn("cal-turned", image(1, 1, b"\xff\x00\x00", space("CalRGB", "[2.2 2.2 2.2]", "/Matrix [0.1805 0.0722 0.9505 0.3576 0.7152 0.1192 0.4124 0.2126 0.0193]")))[2]
    check("red and blue in each other's place", turned[0][2] > 250 and turned[0][0] < 5, True)


def places() -> None:
    grey = image(2, 2, b"\x00\x40\x80\xff", "/ColorSpace /DeviceGray /BitsPerComponent 8")
    twin = image(2, 2, b"\x00\x40\x80\xff", "/ColorSpace /DeviceGray /BitsPerComponent 8")
    found, _ = run("twice", one_page(b"q 72 0 0 36 10 20 cm /I0 Do Q q 20 0 0 20 100 100 cm /I1 Do Q", [grey, twin]))
    check("the same picture twice", (len(found), found[0]["drawn"], [p["box"] for p in found[0]["places"]]), (1, 2, [[10.0, 144.0, 82.0, 180.0], [100.0, 80.0, 120.0, 100.0]]))
    check("pixels to an inch", found[0]["places"][0]["dpi"], [2.0, 4.0])
    inline = b"q 20 0 0 20 0 0 cm BI /W 2 /H 1 /CS /RGB /BPC 8 /F /AHx ID FF000000FF00> EI Q q 10 0 0 10 50 50 cm BI /W 8 /H 2 /IM true ID \xaa\x55 EI Q"
    found, _ = run("inline", one_page(inline, []))
    check("pictures inside the content", [png(p["path"])[2][:2] for p in found], [opaque((255, 0, 0), (0, 255, 0)), [(255, 255, 255, 0), (0, 0, 0, 255)]])
    form = stream(b"q 10 0 0 10 0 0 cm /X Do Q", b"/Type /XObject /Subtype /Form /BBox [0 0 100 100] /Matrix [2 0 0 2 0 0] /Resources << /XObject << /X 5 0 R >> >> ")
    found, _ = run("form", one_page(b"/I1 Do", [grey, form]))
    check("inside a form", found[0]["places"][0]["box"], [0.0, 180.0, 20.0, 200.0])
    tile = stream(b"q 5 0 0 5 0 0 cm /X Do Q", b"/Type /Pattern /PatternType 1 /PaintType 1 /TilingType 1 /BBox [0 0 5 5] /XStep 5 /YStep 5 /Resources << /XObject << /X 5 0 R >> >> ")
    found, _ = run("pattern", one_page(b"/Pattern cs /P scn 0 0 100 100 re f", [grey], "/Pattern << /P 6 0 R >>", [tile]))
    check("inside a pattern", [p.get("tiled") for p in found[0]["places"]], [True])
    off = pdf([b"<< /Type /Catalog /Pages 2 0 R /OCProperties << /OCGs [6 0 R] /D << /OFF [6 0 R] >> >> >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R /Resources << /XObject << /I0 5 0 R >> /Properties << /L 6 0 R >> >> >>",
               stream(b"/OC /L BDC /I0 Do EMC"), grey, b"<< /Type /OCG /Name (x) >>"])
    found, err = run("layer", off)
    check("on a layer that is off", (found, "switched off" in err), ([], True))
    third = pdf([b"<< /Type /Catalog /Pages 2 0 R /OCProperties << /OCGs [6 0 R] /D << /OFF [6 0 R] >> >> >>", b"<< /Type /Pages /Kids [7 0 R 7 0 R 3 0 R] /Count 3 >>",
                 b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R /Resources << /XObject << /I0 5 0 R >> /Properties << /L 6 0 R >> >> >>",
                 stream(b"/OC /L BDC /I0 Do EMC"), grey, b"<< /Type /OCG /Name (x) >>", b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>"])
    check("the page that has the layer", "page 3" in run("layer3", third)[1], True)
    small = image(1, 1, b"\x00", "/ColorSpace /DeviceGray /BitsPerComponent 8")
    found, err = run("small", one_page(b"/I0 Do /I1 Do", [small, grey]), "--min-size", "2")
    check("small pictures", ([os.path.basename(p["path"]) for p in found], "smaller than" in err), (["p001-02.png"], True))


def refusals() -> None:
    grey = image(2, 2, b"\x00\x40\x80\xff", "/ColorSpace /DeviceGray /BitsPerComponent 8")
    odd = image(2, 2, b"\x00", "/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /NoSuchDecode")
    found, err = run("unknown", one_page(b"/I0 Do /I1 Do", [odd, grey]), status=6)
    check("a filter that is not known", ([p["path"] is None for p in found], found[0]["error"]["code"], "could not be written" in err), ([True, False], "unsupported_feature", True))
    found, _ = run("short", one_page(b"/I0 Do", [image(2, 2, b"\x00\x40", "/ColorSpace /DeviceGray /BitsPerComponent 8")]), status=6)
    check("samples that are missing", (png(found[0]["path"])[2], found[0]["error"]["code"]), (opaque((0, 0, 0), (64,) * 3, (255,) * 3, (255,) * 3), "damaged_stream"))
    found, err = run("gone", one_page(b"/I0 Do /I7 Do", [grey]), status=6)
    check("a picture that is not there", (len(found), "may be missing" in err), (1, True))
    folder = WORK / "again"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    source = folder / "in.pdf"
    source.write_bytes(one_page(b"/I0 Do", [grey]))
    call = [BIN, "images", str(source), "-o", str(folder / "out")]
    check("first", subprocess.run(call, capture_output=True).returncode, 0)
    again = subprocess.run(call, capture_output=True, text=True)
    check("nothing is replaced unasked", (again.returncode, "--force" in again.stderr), (1, True))
    check("with --force it is", subprocess.run([*call, "--force"], capture_output=True).returncode, 0)
    target = folder / "outside"
    target.write_text("mine")
    (folder / "out/p001-01.png").unlink()
    if may_link(folder):
        (folder / "out/p001-01.png").symlink_to(folder / "elsewhere")
        linked = subprocess.run(call, capture_output=True, text=True)
        check("a link that leads out of the directory", (linked.returncode, (folder / "elsewhere").exists()), (1, False))
        # with --force the link itself is replaced
        for goal in (target, folder / "elsewhere", folder):
            (folder / "out/p001-01.png").unlink(missing_ok=True)
            (folder / "out/p001-01.png").symlink_to(goal, target_is_directory=goal == folder)
            forced = subprocess.run([*call, "--force"], capture_output=True, text=True)
            check(f"a link to {goal.name} with --force", (forced.returncode, (folder / "out/p001-01.png").is_symlink(), target.read_text(), (folder / "elsewhere").exists()), (0, False, "mine", False))
        # the compiler refuses a package with links in it
        (folder / "out/p001-01.png").unlink()
    (folder / "out/p001-01.png").mkdir()
    check("a directory of that name stays", (subprocess.run([*call, "--force"], capture_output=True).returncode, (folder / "out/p001-01.png").is_dir()), (1, True))
    check("no directory given", subprocess.run([BIN, "images", str(source)], capture_output=True).returncode, 2)
    many = subprocess.run([BIN, "images", str(source), str(source), "-o", str(folder / "many")], capture_output=True, text=True)
    check("the names of several files", (many.returncode, sorted(os.listdir(folder / "many"))), (0, ["in-2-p001-01.png", "in-p001-01.png"]))


if __name__ == "__main__":
    for part in (colours, masks, files, inks, tuned, places, refusals):
        part()
    print("\n".join(failures) or f"images: {checks} checks, all as expected")
    sys.exit(1 if failures else 0)
