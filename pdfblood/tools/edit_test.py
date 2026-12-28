#!/usr/bin/env python3
"""End-to-end tests of merge, split, rotate and pages on PDFs built here. What comes out is read with the strict reader of
pdf_reader.py. Run from the root of the repository after building ./pdfblood; words choose groups, such as `split names`."""

import contextlib
import hashlib
import io
import json
import multiprocessing
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from pdf_reader import Name, Pdf, Ref  # noqa: E402
from processes import BIN, ROOT, WINDOWS, end, interrupt, may_link, second_process  # noqa: E402

WORK = ROOT / "build" / "edit"
failures = []
# a new file takes Windows some 2 ms, with somebody looking for viruses in it, and some tests make thousands
SLOWER = 4 if WINDOWS else 1


def check(name, good, why=""):
    if not good:
        failures.append(name)
        print(f"FAIL {name}: {why}")


def run(*args, stdin=None, **env):
    return subprocess.run([BIN, *map(str, args)], capture_output=True, cwd=WORK, input=stdin, timeout=60,
                          env={k: v for k, v in os.environ.items() if not k.startswith("PDFBLOOD")} | env)


class Maker:
    """Builds a PDF object by object; `{name}` in a body stands for a reference to the object of that name."""

    def __init__(self):
        self.names, self.bodies = {}, {}

    def ref(self, name):
        return self.names.setdefault(name, len(self.names) + 1)

    def add(self, name, body, data=None):
        self.ref(name)
        self.bodies[name] = (body, data)
        return self

    def words(self, pattern):
        """What matches `pattern` in the objects that the catalog leads to."""
        seen, todo, found = set(), ["root"], set()
        while todo:
            name = todo.pop()
            if name in seen or name not in self.bodies:
                continue
            seen.add(name)
            body, data = self.bodies[name]
            todo += re.findall(r"\{(\w+)\}", body)
            found |= set(re.findall(pattern, body.encode("latin1") + b" \n" + (data or b"")))
        return found

    def write(self, file, trailer="", version="1.7"):
        fill = lambda text: re.sub(r"\{(\w+)\}", lambda m: f" {self.ref(m[1])} 0 R ", text).encode("latin1")
        done, out, where = {}, bytearray(f"%PDF-{version}\n".encode()), {}
        while len(done) < len(self.bodies):
            for name in list(self.bodies):
                if name not in done:
                    done[name] = fill(self.bodies[name][0])
        for name, body in done.items():
            data = self.bodies[name][1]
            where[self.names[name]] = len(out)
            out += b"%d 0 obj\n" % self.names[name]
            if data is None:
                out += body
            else:
                out += body[:-2] + b"/Length %d>>\nstream\n%s\nendstream" % (len(data), data)
            out += b"\nendobj\n"
        start, size = len(out), len(self.names) + 1
        out += b"xref\n0 %d\n0000000000 65535 f \n" % size
        for n in range(1, size):
            out += b"%010d 00000 n \n" % where[n] if n in where else b"0000000000 00000 f \n"
        out += b"trailer\n" + fill(f"<</Size {size}/Root {{root}}{trailer}>>") + b"\nstartxref\n%d\n%%%%EOF\n" % start
        (WORK / file).write_bytes(out)
        return file


def book(pages=4, catalog="", page=lambda i: "", tag="A"):
    """Pages that share one dictionary of resources, each with a picture and a font of its own."""
    m = Maker()
    m.add("root", f"<</Type/Catalog/Pages {{tree}}{catalog}>>")
    m.add("tree", f"<</Type/Pages/Count {pages}/MediaBox[0 0 200 300]/Resources {{shared}}/Kids[{' '.join(f'{{p{i}}}' for i in range(1, pages + 1))}]>>")
    fonts = "".join(f"/F{i} {{f{i}}}" for i in range(1, pages + 1))
    pictures = "".join(f"/Im{i} {{x{i}}}" for i in range(1, pages + 1))
    m.add("shared", f"<</Font<<{fonts}>>/XObject<<{pictures}>>>>")
    for i in range(1, pages + 1):
        m.add(f"f{i}", f"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Name/{tag}{i}font>>")
        m.add(f"x{i}", "<</Type/XObject/Subtype/Image/Width 8/Height 1/BitsPerComponent 8/ColorSpace/DeviceGray>>", f"{tag}{i}secret"[:8].ljust(8).encode())
        m.add(f"p{i}", f"<</Type/Page/Parent {{tree}}/Contents {{c{i}}}{page(i)}>>")
        m.add(f"c{i}", "<<>>", f"BT /F{i} 12 Tf 20 200 Td ({tag} page {i}) Tj ET q 8 0 0 8 0 0 cm /Im{i} Do Q".encode())
    return m


def text_of(file):
    return [t.strip() for t in run("text", file).stdout.decode().split("\f")]


def out(file):
    return Pdf((WORK / file).read_bytes())


def spent():
    """Processor time of all programs run so far: unlike the clock, it hardly depends on what else the computer does.
    Windows does not add it up, so there it is the clock."""
    if WINDOWS:
        return time.monotonic()
    import resource
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return used.ru_utime + used.ru_stime


def good(name, r, status=0):
    check(name, r.returncode == status, (r.returncode, r.stdout[-200:], r.stderr[-400:]))
    return r


def test_pages():
    book().write("a.pdf")
    book(3, tag="B").write("b.pdf")
    before = (WORK / "a.pdf").read_bytes()
    r = good("merge", run("merge", "a.pdf", "b.pdf", "--pages", "3,1", "a.pdf", "--pages=2-", "-o", "m.pdf"))
    check("merge says what it wrote", r.stdout.startswith(b"m.pdf: 9 pages, ") and not r.stderr, (r.stdout, r.stderr))
    check("merge", text_of("m.pdf") == ["A page 1", "A page 2", "A page 3", "A page 4", "B page 3", "B page 1", "A page 2", "A page 3", "A page 4"], text_of("m.pdf"))
    good("pages", run("pages", "a.pdf", "--keep", "4,1-2,4", "-o", "p.pdf"))
    check("pages", text_of("p.pdf") == ["A page 4", "A page 1", "A page 2", "A page 4"], text_of("p.pdf"))
    good("backwards", run("pages", "a.pdf", "--keep", "z-1", "-o", "p2.pdf"))
    check("backwards", text_of("p2.pdf") == [f"A page {i}" for i in (4, 3, 2, 1)])
    good("drop", run("pages", "a.pdf", "--drop", "2-3", "-o", "p3.pdf"))
    check("drop", text_of("p3.pdf") == ["A page 1", "A page 4"])
    good("rotate", run("rotate", "a.pdf", "--by", "90", "--pages", "2", "-o", "r.pdf"))
    good("rotate again", run("rotate", "r.pdf", "--by", "-90", "--pages", "1-2", "-o", "r2.pdf"))
    turns = lambda f: [out(f)[p].get("Rotate", 0) for p in out(f).pages]
    check("rotate", turns("r.pdf") == [0, 90, 0, 0] and turns("r2.pdf") == [270, 0, 0, 0], (turns("r.pdf"), turns("r2.pdf")))
    check("the input is untouched", (WORK / "a.pdf").read_bytes() == before)
    big = book(100)
    big.write("big.pdf")
    good("many pages", run("merge", "big.pdf", *["big.pdf"] * 11, "-o", "big12.pdf"))
    d = out("big12.pdf")
    check("many pages", len(d.pages) == 1200 and len(d[d.root["Pages"]]["Kids"]) <= 32, len(d.pages))
    for f in ("m.pdf", "p.pdf", "r.pdf", "big12.pdf"):
        d = out(f)
        check(f"{f}: nothing superfluous", len(d.reachable()) + sum(1 for n in d.where if d[Ref(n)].get("Type") in ("ObjStm", "XRef")
              if isinstance(d[Ref(n)], dict)) == len(d.where), (len(d.reachable()), len(d.where)))
    good("the same again", run("merge", "a.pdf", "b.pdf", "--pages", "3,1", "a.pdf", "--pages=2-", "-o", "m2.pdf"))
    check("the same input gives the same bytes", (WORK / "m.pdf").read_bytes() == (WORK / "m2.pdf").read_bytes())


def test_split():
    catalog = ("/Outlines {marks}/Names<</Dests{names}/EmbeddedFiles<</Names[(plan){file}]>>>>/AcroForm<</Fields[{field}{own}]/DR<<>>>>"
               "/OCProperties<</OCGs[{l1}{l2}]/D<</Order[{l1}{l2}]/OFF[{l2}]>>>>/PageLabels<</Nums[0<</S/r>>2<</S/D/St 7>>]>>")
    notes = {1: "/Annots[{link}{w1}]/B[{bead}]", 2: "/Annots[{w2}]/Resources<</Font<</F2{f2}/F1{f1}>>/XObject<</Im2{x2}/Im3{x3}>>/Properties<</L{l2}>>>>",
             3: "/Annots[{w3}{back}]"}
    m = book(4, catalog, lambda i: notes.get(i, ""))
    m.add("marks", "<</First{m1}/Last{m2}/Count 2>>")
    m.add("m1", "<</Title(Mark one)/Parent{marks}/Next{m2}/Dest[{p1}/Fit]>>")
    m.add("m2", "<</Title(Mark two)/Parent{marks}/Prev{m1}/First{m3}/Last{m3}/Count -1/A<</S/GoTo/D(three)>>>>")
    m.add("m3", "<</Title(Mark three)/Parent{m2}/Dest(three)>>")
    m.add("names", "<</Names[(one)[{p1}/Fit](three)<</D[{p3}/XYZ 0 0 0]>>]>>")
    m.add("file", "<</Type/Filespec/F(plan.txt)/EF<</F{data}>>>>").add("data", "<<>>", b"attached words")
    m.add("link", "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/Dest(three)/P{p1}>>")
    m.add("back", "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/A<</S/GoTo/D[{p3}/Fit]>>/P{p3}>>")
    m.add("bead", "<</P{p1}/N{bead}/V{bead}/T{bead}>>")
    m.add("field", "<</FT/Tx/T(name)/V(shared value)/Kids[{w1}{w2}]>>")
    m.add("w1", "<</Type/Annot/Subtype/Widget/Parent{field}/Rect[0 0 9 9]/P{p1}>>")
    m.add("w2", "<</Type/Annot/Subtype/Widget/Parent{field}/Rect[0 0 9 9]/P{p2}/MK<</CA(second)>>>>")
    m.add("own", "<</FT/Tx/T(third)/V(third value)/Kids[{w3}]>>")
    m.add("w3", "<</Type/Annot/Subtype/Widget/Parent{own}/Rect[0 0 9 9]/P{p3}>>")
    m.add("l1", "<</Type/OCG/Name(layer one)>>").add("l2", "<</Type/OCG/Name(layer two)>>")
    m.add("c2", "<<>>", b"BT /F2 12 Tf 20 200 Td (A page 2) Tj ET /OC /L BDC /Im2 Do EMC")
    m.write("s.pdf")
    r = good("split", run("split", "s.pdf", "-o", "parts"))
    files = sorted(os.listdir(WORK / "parts"))
    check("split: names", files == [f"s-{i}.pdf" for i in range(1, 5)], files)
    parts = [out(f"parts/{f}") for f in files]
    said = r.stderr.decode()
    check("split: what is left out is said", "1 attachment" in said and "1 link to a page in another part" in said, said)
    for i, d in enumerate(parts, 1):
        all_of_it = d.everything()
        check(f"split {i}: its page", len(d.pages) == 1 and text_of(f"parts/s-{i}.pdf")[0].startswith(f"A page {i}"))
        for k in range(1, 5):
            if k != i:
                for secret in (f"A page {k}", f"A{k}secret"[:8], f"A{k}font"):
                    check(f"split {i}: nothing of page {k}", secret.encode() not in all_of_it, secret)
        for secret, owner in (("shared value", (1, 2)), ("third value", (3,)), ("second", (2,)), ("Mark one", (1,)), ("Mark three", (3,)),
                              ("layer two", (2,)), ("layer one", ()), ("attached words", ()), ("plan.txt", ())):
            check(f"split {i}: {secret}", (secret.encode() in all_of_it) == (i in owner), i in owner)
    one, two, three, four = parts
    link = one[one[one.pages[0]]["Annots"][0]]
    check("split: a link that lost its page", "Dest" not in link and link["P"] == one.pages[0], link)
    back = three[three[three.pages[0]]["Annots"][1]]
    check("split: a link that kept it", three.get(back, "A", "D")[0] == three.pages[0], back)
    check("split: bookmarks", [(d, t) for d, t, _ in three.bookmarks()] == [(0, b"Mark two"), (1, b"Mark three")])
    check("split: names", list(three.tree(three.root["Names"]["Dests"])) == [b"three"] and "Names" not in two.root)
    check("split: fields", [three[f]["T"] for f in three[three.root["AcroForm"]]["Fields"]] == [b"third"] and "AcroForm" not in four.root)
    check("split: layers", two.root["OCProperties"]["OCGs"] == two.root["OCProperties"]["D"]["OFF"] and "OCProperties" not in one.root, two.root)
    labels = [p.root["PageLabels"]["Nums"][1] for p in parts]
    check("split: labels", labels == [{"S": "r"}, {"S": "r", "St": 2}, {"S": "D", "St": 7}, {"S": "D", "St": 8}], labels)

    good("split by bookmarks", run("split", "s.pdf", "--bookmarks", "-o", "chapters", "--json"))
    j = json.loads(run("split", "s.pdf", "--bookmarks", "-o", "chapters", "--json", "--force").stdout)
    check("split by bookmarks", [(f["first_page"], f["last_page"], f["title"]) for f in j["files"]] == [(1, 2, "Mark one"), (3, 4, "Mark two")], j)
    good("split by ranges", run("split", "s.pdf", "--ranges", "2-3,1,4-", "-o", "ranges"))
    check("split by ranges", sorted(os.listdir(WORK / "ranges")) == ["s-1.pdf", "s-2-3.pdf", "s-4.pdf"], os.listdir(WORK / "ranges"))
    good("split every", run("split", "s.pdf", "--every", "3", "-o", "every"))
    check("split every", sorted(os.listdir(WORK / "every")) == ["s-1-3.pdf", "s-4.pdf"], os.listdir(WORK / "every"))
    r = run("split", "a.pdf", "--bookmarks", "-o", "none")
    check("no bookmarks", r.returncode == 2 and b"no bookmarks" in r.stderr, r.stderr)
    # together again
    good("merged again", run("merge", *[f"parts/{f}" for f in files], "-o", "again.pdf"))
    d = out("again.pdf")
    check("merged again: fields", [d[f]["T"] for f in d[d.root["AcroForm"]]["Fields"]] == [b"name", b"name-2", b"third"])


def test_merge_keeps():
    def one(tag, label):
        catalog = ("/Outlines{marks}/Names<</Dests{names}/EmbeddedFiles<</Names[(plan){file}]>>/JavaScript<</Names[(go){js}]>>>>/Dests<</old[{p2}/Fit]>>"
                   "/AcroForm<</Fields[{field}]/DA(/Helv 9 Tf)/DR<</Font<</Helv{helv}>>>>>>/StructTreeRoot{tags}/MarkInfo<</Marked true>>"
                   "/OCProperties<</OCGs[{l1}]/D<</Order[{l1}]/BaseState/" + ("OFF" if tag == "B" else "ON") + ">>>>/Metadata{meta}" + label)
        m = book(2, catalog, lambda i: f"/StructParents {i - 1}" + ("/Annots[{w}{link}{older}]" if i == 1 else ""), tag)
        m.add("marks", "<</First{m1}/Last{m1}>>").add("m1", f"<</Title(Mark {tag})/Parent{{marks}}/Dest(two)/SE{{t1}}>>")
        m.add("names", "<</Names[(two)[{p2}/Fit]]>>")
        m.add("file", f"<</Type/Filespec/F({tag}.txt)>>").add("js", f"<</S/JavaScript/JS(run {tag})>>")
        m.add("field", "<</FT/Tx/T(name)/V(v)/Kids[{w}]>>")
        m.add("w", "<</Type/Annot/Subtype/Widget/Parent{field}/Rect[0 0 9 9]/P{p1}/StructParent 2" + ("/DA(0 g /Helv 8 Tf)" if tag == "B" else "") + ">>")
        m.add("link", "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/Dest(two)>>").add("older", "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/Dest/old>>")
        m.add("helv", f"<</Type/Font/Subtype/Type1/BaseFont/{'Helvetica' if tag == 'A' else 'Courier'}>>")
        m.add("tags", "<</Type/StructTreeRoot/K[{t1}]/ParentTree{nums}/ParentTreeNextKey 3/RoleMap<</Head/" + ("H1" if tag == "A" else "H2") + "/Own" + tag + "/P>>>>")
        m.add("t1", "<</S/Head/P{tags}/Pg{p1}/K 0>>").add("nums", "<</Nums[0[{t1}]1[{t1}]2{t1}]>>")
        m.add("l1", f"<</Type/OCG/Name(layer {tag})>>")
        m.add("meta", "<</Type/Metadata/Subtype/XML>>", f"<x>about {tag}".encode() + b" " * 100)
        m.add("info", f"<</Title(Title {tag})>>")
        return m.write(f"k{tag}.pdf", "/Info{info}/ID[<" + tag.encode().hex() * 16 + "><00>]", "1.4" if tag == "A" else "2.0")
    one("A", "/Lang(es)")
    one("B", "/PageLabels<</Nums[0<</P(x)>>]>>")
    r = good("merge keeps", run("merge", "kA.pdf", "kB.pdf", "-o", "k.pdf"))
    d, said = out("k.pdf"), r.stderr.decode()
    check("merge: renamed", "form field was renamed" in said and "2 named destinations were renamed" in said, said)
    check("merge: version", d.bytes[:8] == b"%PDF-1.5" and d.root["Version"] == "2.0", d.bytes[:8])
    marks = d.bookmarks()
    check("merge: bookmarks", [t for _, t, _ in marks] == [b"Mark A", b"Mark B"])
    names = d.tree(d.root["Names"]["Dests"])
    where = {k: d.pages.index(d[v][0]) for k, v in names.items()}
    check("merge: destinations", where == {b"two": 1, b"old": 1, b"two-2": 3, b"old-2": 3}, where)
    check("merge: bookmarks lead to their page", [where[m["Dest"]] for _, _, m in marks] == [1, 3])
    links = [[d[a]["Dest"] for a in d[p].get("Annots", []) if d[a]["Subtype"] == "Link"] for p in d.pages]
    check("merge: links", [[where[x] for x in l] for l in links] == [[1, 1], [], [3, 3], []], links)
    form = d[d.root["AcroForm"]]
    check("merge: fields", [d[f]["T"] for f in form["Fields"]] == [b"name", b"name-2"], form)
    fonts = {k: d[v]["BaseFont"] for k, v in form["DR"]["Font"].items()}
    second = d[form["Fields"][1]]
    widget = d[second["Kids"][0]]
    check("merge: fonts of the form", fonts == {"Helv": "Helvetica", "Helv-2": "Courier"} and second["DA"] == b"/Helv-2 9 Tf" and widget["DA"] == b"0 g /Helv-2 8 Tf", (fonts, second, widget))
    check("merge: attachments", list(d.tree(d.root["Names"]["EmbeddedFiles"])) == [b"plan", b"plan-2"])
    check("merge: scripts", list(d.tree(d.root["Names"]["JavaScript"])) == [b"go", b"go-2"])
    layers = d.root["OCProperties"]
    check("merge: layers", [d[g]["Name"] for g in layers["OCGs"]] == [b"layer A", b"layer B"] and layers["D"]["OFF"] == layers["OCGs"][1:], layers)
    tags = d[d.root["StructTreeRoot"]]
    keys = d.tree(tags["ParentTree"], "Nums")
    check("merge: tags", [d[p]["StructParents"] for p in d.pages] == [0, 1, 3, 4] and list(keys) == list(range(6)) and tags["ParentTreeNextKey"] == 6, keys)
    check("merge: tags lead to their page", [d.pages.index(d[t]["Pg"]) for t in tags["K"]] == [0, 2] and all(d[t]["P"] == d.root["StructTreeRoot"] for t in tags["K"]))
    check("merge: a widget knows its tag", widget["StructParent"] == 5 and d[keys[5]]["Pg"] == d.pages[2])
    check("merge: roles", tags["RoleMap"] == {"Head": "H1", "OwnA": "P", "OwnB": "P"} and "different meanings" in said, tags["RoleMap"])
    check("merge: labels", d.root["PageLabels"]["Nums"] == [0, {"S": "D"}, 2, {"P": b"x"}], d.root["PageLabels"])
    check("merge: title and metadata of the first", d[d.trailer["Info"]]["Title"] == b"Title A" and b"about A" in d.everything() and b"about B" not in d.everything() and d.root["Lang"] == b"es")
    check("merge: identifier", d.trailer["ID"][0] == b"A" * 16 and d.trailer["ID"][1] != b"A" * 16, d.trailer["ID"])
    r = good("half of a tagged file", run("pages", "kA.pdf", "--keep", "1", "-o", "half.pdf"))
    d = out("half.pdf")
    check("half: tags go and it is said", "StructTreeRoot" not in d.root and "StructParents" not in d[d.pages[0]] and b"tags for accessibility" in r.stderr and b"Head" not in d.everything(), r.stderr)
    check("half: attachments stay", b"A.txt" in d.everything() and b"run A" not in d.everything() and b"scripts" in r.stderr, r.stderr)
    good("reordered", run("pages", "kA.pdf", "--keep", "2,1", "-o", "turned.pdf"))
    d = out("turned.pdf")
    check("reordered: all is kept", [t["S"] for t in map(d.__getitem__, d[d.root["StructTreeRoot"]]["K"])] == ["Head"] and b"run A" in d.everything())
    good("the same twice", run("merge", "kA.pdf", "kA.pdf", "-o", "twice.pdf"))
    d = out("twice.pdf")
    check("the same twice: pictures once", d.everything().count(b"A1secret"[:8]) <= 2 and len(d.tree(d.root["Names"]["Dests"])) == 4)


def full(tag, pages=3):
    """A file whose every page has a layer, a field, a named place with a link to it, a label, a bookmark, a tag and a picture of its own; and more of each
    that belong to no page."""
    n = range(1, pages + 1)
    refs = lambda kind: "".join(f"{{{kind}{i}}}" for i in n)
    catalog = (f"/Outlines{{marks}}/Names<</Dests<</Names[{''.join(f'(place{i})[{{p{i}}}/Fit]' for i in n)}]>>/EmbeddedFiles<</Names[(plan){{file}}]>>/JavaScript<</Names[(go){{js}}]>>>>"
               f"/AcroForm<</Fields[{refs('w')}]/CO[{refs('w')}]/DA(/Helv 9 Tf)/DR<</Font<</Helv{{helv}}/Other{{helv}}>>/XObject<</Im{{x1}}>>>>>>/StructTreeRoot{{tags}}/MarkInfo<</Marked true>>"
               f"/OCProperties<</OCGs[{refs('l')}{{l0}}]/D<</Order[{{l0}}{refs('l')}[(group {tag}){refs('l')}[{{l1}}]]]/RBGroups[[{refs('l')}][{{l1}}{{l0}}]]/OFF[{{l1}}{{l0}}]/Locked[{refs('l')}]"
               f"/AS[<</Event/Print/Category[/Print]/OCGs[{refs('l')}]>><</Event/View/Category[/View]/OCGs[{{l1}}]>>]/ListMode/VisiblePages/Intent/View>>>>"
               f"/PageLabels<</Nums[0<</S/r/P({tag}-)>>1<</S/D/St 7>>]>>/OpenAction[{{p1}}/Fit]/Threads[{{thread}}]/Lang(en)/ViewerPreferences<</Duplex/Simplex>>")
    m = book(pages, catalog, lambda i: f"/StructParents {i - 1}/Annots[{{w{i}}}{{k{i}}}]/B[{{bead}}]", tag)
    m.add("shared", m.bodies["shared"][0][:-2] + f"/Properties<<{''.join(f'/L{i}{{l{i}}}' for i in n)}>>>>").add("l0", f"<</Type/OCG/Name({tag} of no page)>>")
    m.add("marks", f"<</First{{m1}}/Last{{m{pages}}}/Count {pages}>>").add("file", "<</Type/Filespec/F(plan.txt)>>").add("js", "<</S/JavaScript/JS(1)>>")
    m.add("helv", f"<</Type/Font/Subtype/Type1/BaseFont/{'Helvetica' if tag == 'A' else 'Courier'}>>").add("thread", "<</F{bead}>>").add("bead", "<</T{thread}/N{bead}/V{bead}/P{p1}/R[0 0 9 9]>>")
    m.add("tags", f"<</Type/StructTreeRoot/K[{refs('t')}]/ParentTree<</Nums[{''.join(f'{i - 1}[{{t{i}}}]' for i in n)}]>>/ParentTreeNextKey {pages}>>")
    for i in n:
        m.add(f"c{i}", "<<>>", f"/OC/L{i} BDC BT /F{i} 12 Tf 20 200 Td ({tag} page {i}) Tj ET EMC q 8 0 0 8 0 0 cm /Im{i} Do Q".encode())
        m.add(f"l{i}", f"<</Type/OCG/Name({tag} layer {i})>>").add(f"t{i}", f"<</S/P/P{{tags}}/Pg{{p{i}}}/K 0>>")
        m.add(f"w{i}", f"<</Type/Annot/Subtype/Widget/FT/Tx/T(field{i})/V({tag} value)/Rect[0 0 9 9]/P{{p{i}}}/OC{{l{i}}}>>")
        m.add(f"k{i}", f"<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/Dest(place{i % pages + 1})>>")
        m.add(f"m{i}", f"<</Title({tag} mark {i})/Parent{{marks}}/Dest(place{i})" + (f"/Prev{{m{i - 1}}}" if i > 1 else "") + (f"/Next{{m{i + 1}}}" if i < pages else "") + ">>")
    return m.write(f"full{tag}.pdf")


def test_parts_together():
    """Pages of several files, and pages taken again, bring lists that are put together piece by piece: every value has to stand apart from the next."""
    full("A")
    full("B")
    full("C", 5)
    qpdf = shutil.which(os.environ.get("PDFBLOOD_QPDF", "qpdf"))
    ways = {"twice": ["pages", "fullA.pdf", "--keep", "1,1"], "again and again": ["pages", "fullA.pdf", "--keep", "2,1,2,2,3,1"], "backwards, twice": ["pages", "fullA.pdf", "--keep", "z-1,z-1"],
            "parts of two": ["merge", "fullA.pdf", "--pages", "1", "fullB.pdf", "--pages", "2"], "parts of three": ["merge", "fullA.pdf", "--pages", "3,1", "fullB.pdf", "--pages", "1-2", "fullC.pdf", "--pages", "5,2"],
            "part and whole": ["merge", "fullA.pdf", "--pages", "1", "fullB.pdf"], "whole and part": ["merge", "fullA.pdf", "fullB.pdf", "--pages", "3"], "whole": ["merge", "fullA.pdf", "fullB.pdf", "fullC.pdf"],
            "a file twice": ["merge", "fullA.pdf", "--pages", "1", "fullB.pdf", "--pages", "1", "fullA.pdf", "--pages", "1"], "a part, then all": ["merge", "fullA.pdf", "--pages", "1", "fullA.pdf"],
            "a part, another file, all, a part": ["merge", "fullA.pdf", "--pages", "2", "fullB.pdf", "fullA.pdf", "fullA.pdf", "--pages", "3"], "a range, then all": ["split", "fullC.pdf", "--ranges", "2,1-z,4"],
            "ranges": ["split", "fullC.pdf", "--ranges", "1-3,2,2,z-1"]}
    for name, args in ways.items():
        shutil.rmtree(WORK / "together", ignore_errors=True)
        made = "together" if args[0] == "split" else "together.pdf"
        good(f"together, {name}", run(*args, "-o", made, "--force"))
        for file in sorted((WORK / made).glob("*.pdf")) if args[0] == "split" else [WORK / made]:
            d = Pdf(file.read_bytes())
            d.everything()
            pages, form, layers = len(d.pages), d[d.root["AcroForm"]], d.root["OCProperties"]
            used = [d[d[p]["Annots"][0]] for p in d.pages]
            check(f"together, {name}: a field for each page", sorted(form["Fields"]) == sorted(form["CO"]) and set(form["Fields"]) >= {d[p]["Annots"][0] for p in d.pages} and all("T" in d[f] for f in form["Fields"]), form)
            check(f"together, {name}: field names", len({d[f]["T"] for f in form["Fields"]}) == len(form["Fields"]))
            check(f"together, {name}: the layer of each page", all(w["OC"] in layers["OCGs"] for w in used), layers)
            flat = lambda v: [x for y in v for x in flat(y)] if isinstance(v, list) else [v]
            listed = [x for x in flat(layers["D"]["Order"]) if isinstance(x, Ref)]
            check(f"together, {name}: the list of layers", set(listed) == set(layers["OCGs"]) and all(isinstance(x, (Ref, bytes, list)) for x in layers["D"]["Order"]), layers["D"])
            check(f"together, {name}: choices of layers", all(isinstance(g, list) and set(g) <= set(layers["OCGs"]) for g in layers["D"]["RBGroups"]) and all(set(u["OCGs"]) <= set(layers["OCGs"]) for u in layers["D"]["AS"]))
            check(f"together, {name}: notes and links", all([d[a]["Subtype"] for a in d[p]["Annots"]] == ["Widget", "Link"] for p in d.pages))
            places = d.tree(d.root["Names"]["Dests"])
            check(f"together, {name}: places", len(places) == pages and all(v[0] in d.pages for v in places.values()), places)
            check(f"together, {name}: bookmarks", len(d.bookmarks()) >= pages)
            check(f"together, {name}: labels", all(isinstance(x, (int, dict)) for x in d.root["PageLabels"]["Nums"]), d.root["PageLabels"])
            # our own parser, and another one
            r = run("text", file)
            check(f"together, {name}: read again", r.returncode == 0 and b"damaged" not in r.stderr and len(r.stdout.split(b"\f")) == pages, (r.returncode, r.stderr))
            r = run("form", file, "--json")
            check(f"together, {name}: the form read again", r.returncode == 0 and len(json.loads(r.stdout)["fields"]) == len(form["Fields"]), r.stderr)
            if qpdf:
                r = subprocess.run([qpdf, "--check", file], capture_output=True)
                check(f"together, {name}: qpdf", r.returncode == 0 and b"WARNING" not in r.stderr, r.stderr[-400:])
    # what was taken from a document before leaves no trace in what comes later
    for ranges, file in (("1-z", "fullC-1-5.pdf"), ("z-1", "fullC-5-1.pdf"), ("4", "fullC-4.pdf")):
        for name, before in (("alone", ""), ("later", "2,1-2,"), ("later still", "1-5," if ranges != "1-z" else "3,3-5,")):
            shutil.rmtree(WORK / "again", ignore_errors=True)
            good(f"together, {ranges} {name}", run("split", "fullC.pdf", "--ranges", before + ranges, "-o", "again"))
            data = (WORK / "again" / file).read_bytes()
            first = data if name == "alone" else first
            check(f"together, {ranges} {name}: the same as alone", data == first, (len(data), len(first)))
    if not qpdf:
        print("note: qpdf is not installed; its check of the files was left out")


def test_odd_places():
    m = book(3, "/Names<</Dests{names}>>", lambda i: "/Annots[{a}{b}{c}]" if i == 2 else "")
    m.add("names", "<</Names[(count)[2/Fit]]>>")
    m.add("a", "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/Dest[0/Fit]>>").add("b", "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/Dest(count)>>")
    m.add("c", "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/A<</S/GoToR/F(other.pdf)/D[5/Fit]>>>>")
    m.write("counted.pdf")
    good("pages counted by number", run("pages", "counted.pdf", "--keep", "3,2,1", "-o", "counted2.pdf"))
    d = out("counted2.pdf")
    a, b, c = (d[x] for x in d[d.pages[1]]["Annots"])
    check("pages counted by number", a["Dest"][0] == d.pages[2] and d.tree(d.root["Names"]["Dests"])[b"count"][0] == d.pages[0] and c["A"]["D"][0] == 5, (a, b, c))


def test_resources():
    m = Maker()
    m.add("root", "<</Type/Catalog/Pages{tree}>>").add("tree", "<</Type/Pages/Count 2/Kids[{p1}{p2}]/MediaBox[0 0 99 99]/Resources{all}>>")
    m.add("all", "<</ProcSet[/PDF]/XObject<</Outer{outer}/Used{used}/Un#75sed{unused}/Two{two}>>/Font<</F{font}/G{other}>>/ColorSpace<</DefaultRGB{space}/Cs{cs}>>/ExtGState<</Odd#20name{gs}>>>>")
    m.add("p1", "<</Type/Page/Parent{tree}/Contents[{c1}{c1b}]>>").add("p2", "<</Type/Page/Parent{tree}>>")
    # a name cut in two streams is two names; the escaped one is the same as the plain one
    m.add("c1", "<<>>", b"/Outer Do /Odd#20name gs").add("c1b", "<<>>", b"0 g")
    # the form has no resources of its own for /Used, and that one none for /F
    m.add("outer", "<</Type/XObject/Subtype/Form/BBox[0 0 9 9]/Resources<</ExtGState<</Two{gs}>>/XObject<</Two{two}>>>>>>", b"/Two gs /Two Do")
    # its name is that of two things, and what it uses itself is only in the page
    m.add("two", "<</Type/XObject/Subtype/Form/BBox[0 0 9 9]>>", b"/Used Do")
    m.add("used", "<</Type/XObject/Subtype/Form/BBox[0 0 9 9]>>", b"BT /F 1 Tf (x) Tj ET /Outer Do")
    m.add("unused", "<</Type/XObject/Subtype/Form/BBox[0 0 9 9]>>", b"% unused form")
    m.add("font", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>").add("other", "<</Type/Font/Subtype/Type1/BaseFont/Unused-Font>>")
    m.add("space", "[/CalRGB<</WhitePoint[1 1 1]>>]").add("cs", "[/Separation/Unused-Space/DeviceGray<</FunctionType 2/N 1/Domain[0 1]/C0[0]/C1[1]>>]").add("gs", "<</CA 1>>")
    m.write("res.pdf")
    good("resources", run("pages", "res.pdf", "--keep", "1", "-o", "res1.pdf"))
    d = out("res1.pdf")
    res = d[d[d.pages[0]]["Resources"]]
    got = {k: sorted(v) if isinstance(v, dict) else v for k, v in res.items()}
    check("resources: only what is used, also by forms", got == {"ProcSet": ["PDF"], "XObject": ["Outer", "Used"], "Font": ["F"], "ColorSpace": ["DefaultRGB"], "ExtGState": ["Odd name"]}, got)
    check("resources: nothing else", b"nused" not in d.everything())
    good("resources", run("pages", "res.pdf", "--keep", "2", "-o", "res2.pdf"))
    check("resources of an empty page", b"/Subtype" not in out("res2.pdf").everything())


def test_refusals():
    book(2).write("in.pdf")
    before = (WORK / "in.pdf").read_bytes()
    links = may_link(WORK)
    if links:
        os.symlink("in.pdf", WORK / "link.pdf")
        os.symlink("nowhere.pdf", WORK / "dead.pdf")
    os.link(WORK / "in.pdf", WORK / "hard.pdf")
    (WORK / "sub").mkdir()
    for place in ("in.pdf", *(["link.pdf"] if links else []), "hard.pdf", "sub/../in.pdf", WORK / "in.pdf"):
        r = run("rotate", "in.pdf", "--by", "90", "-o", place, "--force")
        check(f"output is the input: {place}", r.returncode == 2 and b"also an input" in r.stderr, r.stderr)
    check("the input stays", (WORK / "in.pdf").read_bytes() == before)
    (WORK / "there.pdf").write_bytes(b"mine")
    r = run("rotate", "in.pdf", "--by", "90", "-o", "there.pdf")
    check("an output that exists", r.returncode == 1 and b"output_exists" in r.stderr and b"--force" in r.stderr and (WORK / "there.pdf").read_bytes() == b"mine", r.stderr)
    good("--force", run("rotate", "in.pdf", "--by", "90", "-o", "there.pdf", "--force"))
    check("--force", (WORK / "there.pdf").read_bytes()[:5] == b"%PDF-")
    if links:
        os.chmod(WORK / "there.pdf", 0o600)
        os.symlink("there.pdf", WORK / "to-there.pdf")
        good("through a link", run("rotate", "in.pdf", "--by", "90", "-o", "to-there.pdf", "--force"))
        check("a link stays a link, and permissions stay", os.path.islink(WORK / "to-there.pdf") and (WINDOWS or (WORK / "there.pdf").stat().st_mode & 0o777 == 0o600))
    (WORK / "garbage.pdf").write_bytes(b"this is no PDF at all")
    cases = [
        *([(["rotate", "in.pdf", "--by", "90", "-o", "dead.pdf"], 1, "leads nowhere")] if links else []),
        (["rotate", "in.pdf", "--by", "90", "-o", "sub"], 2, "is a directory"),
        (["rotate", "in.pdf", "--by", "90", "-o", "no/such/o.pdf"], 1, "no such directory"),
        (["rotate", "in.pdf", "--by", "45", "-o", "o.pdf"], 2, "90, 180 or 270"),
        (["rotate", "in.pdf", "-o", "o.pdf"], 2, "--by"),
        (["rotate", "in.pdf", "--by", "90"], 2, "-o FILE"),
        (["rotate", "in.pdf", "--by", "90", "--keep", "1", "-o", "o.pdf"], 2, "--keep is not for rotate"),
        (["pages", "in.pdf", "-o", "o.pdf"], 2, "--keep or --drop"),
        (["pages", "in.pdf", "1", "-o", "o.pdf"], 2, "--keep 1"),
        (["pages", "in.pdf", "--drop", "1-", "-o", "o.pdf"], 2, "leaves no page"),
        (["pages", "in.pdf", "--keep", "3", "-o", "o.pdf"], 2, "the document has 2 pages"),
        (["merge", "--pages", "1", "in.pdf", "-o", "o.pdf"], 2, "follows the file"),
        (["merge", "in.pdf", "missing.pdf", "-o", "o.pdf"], 3, "missing.pdf"),
        (["merge", "in.pdf", "garbage.pdf", "-o", "o.pdf"], 4, "garbage.pdf"),
        (["merge", "-o", "o.pdf"], 2, "no file given"),
        (["split", "in.pdf", "-o", "there.pdf"], 2, "is a file"),
        (["split", "in.pdf", "--every", "0", "-o", "d"], 2, "--every"),
        (["split", "in.pdf", "--every", "2", "--bookmarks", "-o", "d"], 2, "choose one"),
    ]
    for args, status, words in cases:
        r = run(*args)
        check(" ".join(args), r.returncode == status and words in r.stderr.decode() and not r.stdout, (r.returncode, r.stderr))
    check("nothing was left behind", not [f for f in os.listdir(WORK) if f in ("o.pdf", "nowhere.pdf") or f.startswith(".pdfblood")], os.listdir(WORK))
    good("split", run("split", "in.pdf", "-o", "taken"))
    os.remove(WORK / "taken/in-1.pdf")
    r = run("split", "in.pdf", "-o", "taken")
    check("split writes nothing when one name is taken", r.returncode == 1 and os.listdir(WORK / "taken") == ["in-2.pdf"], r.stderr)
    r = good("standard input and output", run("rotate", "-", "--by", "90", "-o", "-", stdin=before))
    check("standard input and output", len(Pdf(r.stdout).pages) == 2)
    j = json.loads(run("rotate", "in.pdf", "--by", "90", "-o", "j.pdf", "--json").stdout)
    check("--json", j == {"output": "j.pdf", "pages": 2, "bytes": (WORK / "j.pdf").stat().st_size, "notes": []}, j)
    if os.path.exists("/dev/full"):
        r = run("rotate", "in.pdf", "--by", "90", "-o", "/dev/full", "--force")
        check("a full disk", r.returncode == 1 and b"disk is full" in r.stderr, (r.returncode, r.stderr))


def test_damage():
    book(3).write("whole.pdf")
    data = (WORK / "whole.pdf").read_bytes()
    (WORK / "cut.pdf").write_bytes(data[:data.index(b"A page 3") - 30])
    r = run("rotate", "cut.pdf", "--by", "90", "-o", "cut1.pdf")
    check("a cut file", r.returncode in (4, 6) and r.stderr and ((r.returncode == 6) == (WORK / "cut1.pdf").exists()), (r.returncode, r.stderr))
    if r.returncode == 6:
        out("cut1.pdf")
    # one wrong offset, met only while copying: the file is read again by scanning
    at = data.index(b"xref\n")
    rows = data[at:].split(b"\n")
    late = max(range(3, len(rows)), key=lambda i: int(rows[i][:10]) if len(rows[i]) == 19 else -1)
    rows[late] = b"%010d 00000 n " % 12
    (WORK / "offset.pdf").write_bytes(data[:at] + b"\n".join(rows))
    good("a wrong offset", run("rotate", "offset.pdf", "--by", "90", "-o", "offset1.pdf"))
    check("a wrong offset", text_of("offset1.pdf") == ["A page 1", "A page 2", "A page 3"], text_of("offset1.pdf"))
    r = good("a wrong offset, split", run("split", "offset.pdf", "-o", "offsets"))
    check("a wrong offset, split", b"cross-reference data is damaged" in r.stderr and [text_of(f"offsets/offset-{i}.pdf") for i in (1, 2, 3)] == [["A page 1"], ["A page 2"], ["A page 3"]], r.stderr)
    m = book(1, "/Loop{ring}", lambda i: "/Annots[{a}{gone}null{a}]")
    m.add("a", "<</Type/Annot/Subtype/Text/Rect[0 0 9 9]/Twice 1/Twice 2/Nothing null/Real 0.00000012/Text(a\\)\\012\\\\\r\nb)/N#61me/A#20#23b>>")
    m.add("ring", "<</Next{ring}/Deep" + "[" * 50 + "7" + "]" * 50 + ">>")
    m.write("odd.pdf")
    good("odd values", run("rotate", "odd.pdf", "--by", "90", "-o", "odd1.pdf"))
    d = out("odd1.pdf")
    a = d[d[d.pages[0]]["Annots"][0]]
    check("odd values", len(d[d.pages[0]]["Annots"]) == 2 and a["Twice"] == 2 and "Nothing" not in a and a["Real"] == 0.00000012 and a["Text"] == b"a)\n\\\nb" and a["Name"] == "A #b", a)


def test_time():
    """What costs a little for each object must not be done again for each part."""
    m = book(300)
    m.add("root", "<</Type/Catalog/Pagez{tree}>>")
    m.write("lost-root.pdf")
    data = (WORK / "lost-root.pdf").read_bytes()
    (WORK / "lost-root.pdf").write_bytes(data[:data.rindex(b"xref\n0")] + b"1999999 0 obj\n<</Type/Catalog/Pages 2 0 R>>\nendobj\n")
    names = "".join(f"(n{i:05}.{k})[{{p{i}}}/Fit]" for i in range(1, 1501) for k in range(5))
    big = book(1500, "/Names<</Dests{names}>>/Outlines{marks}")
    big.add("names", f"<</Names[{names}]>>").add("marks", "<</First{m1}/Last{m1500}>>")
    for i in range(1, 1501):
        big.add(f"m{i}", f"<</Title({i})/Parent{{marks}}/Dest(n{i:05}.0)" + (f"/Next{{m{i + 1}}}" if i < 1500 else "") + ">>")
    big.write("names.pdf")
    for name, pages in (("lost-root.pdf", 300), ("names.pdf", 1500)):
        begun = spent()
        r = run("split", name, "-o", f"time-{name}")
        took = spent() - begun
        check(f"{name}: time", len(os.listdir(WORK / f"time-{name}")) == pages and took < 3 * SLOWER, (r.returncode, took, r.stderr[-300:]))


def test_standard_input():
    """Standard input can be read once, and some files have to be gone through twice: each command gives what it gives for
    the same file by its path. What goes to standard output is one file, whole, or nothing."""
    late = book(4, tag="L")
    for i in range(1, 5):
        late.add(f"x{i}", "<</Type/XObject/Subtype/Image/Width 1000/Height 500/BitsPerComponent 8/ColorSpace/DeviceRGB/Filter/DCTDecode>>",
                 hashlib.shake_128(b"late%d" % i).digest(400_000))
    # an object that is met late has a wrong offset: by then much of the output is made
    late.write("late.pdf")
    data = (WORK / "late.pdf").read_bytes()
    row = data.rindex(b"xref\n0") + len(f"xref\n0 {len(late.names) + 1}\n") + 20 * late.names["x4"]
    (WORK / "late.pdf").write_bytes(data[:row] + b"%010d" % 12 + data[row + 10:])
    m = book(2, "/AcroForm<</Fields[{w}]/DA(/Helv 9 Tf)/DR<</Font<</Helv{f1}>>>>>>", lambda i: "/Annots[{w}]" if i == 1 else "")
    m.add("w", "<</Type/Annot/Subtype/Widget/FT/Tx/T(name)/Rect[0 0 99 20]/P{p1}>>")
    m.write("form.pdf")
    data = (WORK / "form.pdf").read_bytes()
    row = data.rindex(b"xref\n0") + len(f"xref\n0 {len(m.names) + 1}\n") + 20 * m.names["x2"]
    (WORK / "form.pdf").write_bytes(data[:row] + b"%010d" % 12 + data[row + 10:])
    shutil.copy(ROOT / "tests/cases/X1-rescan-shrinks.pdf", WORK / "shrinks.pdf")
    book(2, tag="W").write("well.pdf")
    clean = lambda r, name: (r.returncode, r.stderr.replace(name.encode(), b"-"))
    for name in ("shrinks.pdf", "late.pdf", "form.pdf"):
        data = (WORK / name).read_bytes()
        for args in (["merge", "FILE", "well.pdf"], ["merge", "well.pdf", "FILE"], ["merge", "FILE", "late.pdf"], ["pages", "FILE", "--keep", "z-1"],
                     ["pages", "FILE", "--keep", "1,1"], ["rotate", "FILE", "--by", "90"], ["form", "FILE", "--set", "name=x"]):
            # one file named twice is opened once, which nobody can tell of standard input
            if (args[0] == "form" and name != "form.pdf") or (name in args):
                continue
            what = f"{name}: {' '.join(args)}"
            path = run(*[name if a == "FILE" else a for a in args], "-o", "path.pdf", "--force")
            check(f"{what}: by path", path.returncode in (0, 6), (path.returncode, path.stderr))
            want = (WORK / "path.pdf").read_bytes()
            piped = run(*["-" if a == "FILE" else a for a in args], "-o", "piped.pdf", "--force", stdin=data)
            check(f"{what}: standard input", clean(piped, "-") == clean(path, name) and (WORK / "piped.pdf").read_bytes() == want, (piped.returncode, piped.stderr, path.stderr))
            for given, stdin in ((name, None), ("-", data)):
                r = run(*[given if a == "FILE" else a for a in args], "-o", "-", stdin=stdin)
                check(f"{what}: {given} to standard output", r.returncode == path.returncode and r.stdout == want, (r.returncode, len(r.stdout), len(want), r.stderr))
        for args in (["split"], ["split", "--every", "2"], ["images"]):
            for given, stdin, place in ((name, None, "by-path"), ("-", data, "by-pipe")):
                shutil.rmtree(WORK / place, ignore_errors=True)
                r = run(args[0], given, *args[1:], "-o", place, stdin=stdin)
                got = [(WORK / place / f).read_bytes() for f in sorted(os.listdir(WORK / place))] if (WORK / place).is_dir() else None
                if stdin is None:
                    path, want = r, got
            check(f"{name}: {' '.join(args)}: standard input", clean(r, "-") == clean(path, name) and got == want, (r.returncode, r.stderr, path.returncode, path.stderr))
    # the values of a form come from standard input, and the form is read twice
    r = run("form", "form.pdf", "--fill", "-", "-o", "filled.pdf", stdin=b'{"name": "piped"}')
    check("values from standard input", r.returncode in (0, 6) and b"piped" in out("filled.pdf").everything(), (r.returncode, r.stderr))
    r = run("merge", "well.pdf", "missing.pdf", "-o", "-")
    check("nothing goes to standard output when there is no file", r.returncode == 3 and not r.stdout, (r.returncode, r.stdout[:50]))
    r = run("merge", "late.pdf", "missing.pdf", "-o", "-")
    check("nor a part of one", r.returncode == 3 and not r.stdout, (r.returncode, len(r.stdout)))


def test_streams():
    import base64
    import zlib
    plain = b"0 0 9 9 re f " * 200
    m = Maker().add("root", "<</Type/Catalog/Pages{tree}>>").add("tree", "<</Type/Pages/Count 1/Kids[{p}]/MediaBox[0 0 99 99]>>")
    kinds = {
        "plain": ("<<>>", plain), "short": ("<<>>", b"0 g"), "deflated": ("<</Filter/FlateDecode>>", zlib.compress(plain, 1)),
        "ascii": ("<</Filter/ASCII85Decode>>", base64.a85encode(plain) + b"~>"), "hex": ("<</Filter[/ASCIIHexDecode/FlateDecode]/DecodeParms[null<</Predictor 1>>]>>", zlib.compress(plain).hex().encode() + b">"),
        "picture": ("<</Filter[/ASCII85Decode/DCTDecode]>>", base64.a85encode(b"\xff\xd8jpeg") + b"~>"),
        "broken": ("<</Filter/ASCII85Decode>>", b"\x00\xff" + base64.a85encode(plain) + b"~>"), "own": ("<</Filter/Unknown>>", b"???"),
        "outside": ("<</F(data.bin)>>", b"kept as it is" * 10),
    }
    m.add("p", "<</Type/Page/Parent{tree}/Pieces[" + "".join(f"{{{k}}}" for k in kinds) + "]>>")
    for k, (d, data) in kinds.items():
        m.add(k, d, data)
    m.write("streams.pdf")
    good("streams", run("rotate", "streams.pdf", "--by", "90", "-o", "streams1.pdf"))
    d = out("streams1.pdf")
    got = {k: d[r] for k, r in zip(kinds, d[d.pages[0]]["Pieces"])}
    for k in ("plain", "ascii", "hex", "deflated"):
        check(f"stream {k}", got[k].data() == plain and "Filter" in got[k], dict(got[k]))
    check("a stream that is Flate already is not touched", got["deflated"].raw == kinds["deflated"][1])
    check("stream short", got["short"].raw == b"0 g" and "Filter" not in got["short"])
    check("stream picture", got["picture"].raw == b"\xff\xd8jpeg" and got["picture"]["Filter"] == ["DCTDecode"], dict(got["picture"]))
    check("streams that are left alone", all(got[k].raw == kinds[k][1] for k in ("broken", "own", "outside")))


def test_large():
    """The data of large images goes from file to file; what needs all of the file has it read whole."""
    picture = lambda i: hashlib.shake_128(b"%d" % i).digest(1_500_000)
    m = book(4)
    for i in range(1, 5):
        m.add(f"x{i}", "<</Type/XObject/Subtype/Image/Width 1000/Height 500/BitsPerComponent 8/ColorSpace/DeviceRGB/Filter/DCTDecode>>", picture(i))
    m.write("photos.pdf")
    data = (WORK / "photos.pdf").read_bytes()
    row = data.index(b" 00000 n", data.rindex(b"xref\n0"))
    (WORK / "photos-bad.pdf").write_bytes(data[:row - 10] + b"0000000001" + data[row:])
    for name in ("photos.pdf", "photos-bad.pdf"):
        good(name, run("pages", name, "--keep", "4,2,2", "-o", "photos1.pdf", "--force"))
        d = out("photos1.pdf")
        got = [d[d.get(p, "Resources", "XObject", f"Im{i}") and d[d[p]["Resources"]]["XObject"][f"Im{i}"]].raw == picture(i) for p, i in zip(d.pages, (4, 2, 2))]
        check(f"{name}: pictures", got == [True] * 3, got)
    # such a file attached to another without compression: it is compressed now, and nothing of it may be missing
    m = book(1, "/Names<</EmbeddedFiles<</Names[(a){file}]>>>>")
    m.add("file", "<</Type/Filespec/F(a)/EF<</F{data}>>>>").add("data", "<<>>", data)
    m.write("carrier.pdf")
    good("an attached file", run("rotate", "carrier.pdf", "--by", "90", "-o", "carrier1.pdf"))
    d = out("carrier1.pdf")
    file = d[d.tree(d.root["Names"]["EmbeddedFiles"])[b"a"]]
    check("an attached file is whole", d[file["EF"]["F"]].data() == data)


def two_pages(page_one="", catalog="", more=None, content="", page_two="", shared=""):
    """Two pages; whatever is on the second or belongs to nothing says SECRET, what the first one uses says public."""
    m = Maker()
    m.add("root", f"<</Type/Catalog/Pages{{tree}}{catalog}>>").add("tree", "<</Type/Pages/Count 2/Kids[{p1}{p2}]/MediaBox[0 0 200 200]>>")
    m.add("p1", f"<</Type/Page/Parent{{tree}}/Contents{{c1}}{page_one}>>").add("p2", f"<</Type/Page/Parent{{tree}}/Contents{{c2}}{page_two}>>")
    m.add("c1", "<<>>", content.encode() or b"q Q").add("c2", "<<>>", b"q Q % SECRET content")
    if shared:
        m.add("all", f"<<{shared}>>")
    image = "<</Type/XObject/Subtype/Image/Width 8/Height 1/BitsPerComponent 8/ColorSpace/DeviceGray>>"
    m.add("good", image, b"publicim").add("bad", image, b"SECRETim").add("worse", image, b"SECRETi2")
    for name, body in (more or {}).items():
        m.add(name, *(body if isinstance(body, tuple) else (body,)))
    return m


FORM = "<</Type/XObject/Subtype/Form/BBox[0 0 9 9]"


def private_files():
    """File, whether something public has to stay, and words that the message must have."""
    both = "/XObject<</Good{good}/Bad{bad}/Form{form}/Worse{worse}>>/Pattern<</Pat{pat}/Bad{badpat}>>/Font<</T3{t3}/Bad{badfont}>>/ExtGState<</Gs{gs}/Bad{badgs}>>/Own(SECRET own)"
    glyph = b"9 0 0 0 9 9 d1 "
    t3 = "<</Type/Font/Subtype/Type3/FontBBox[0 0 9 9]/FontMatrix[1 0 0 1 0 0]/FirstChar 97/LastChar 97/Widths[9]/Encoding<</Differences[97/a]>>/CharProcs<</a{glyph}>>"
    rest = {"pat": ("<</Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 9 9]/XStep 9/YStep 9/Resources{all}>>", b"/Good Do"),
            "badpat": ("<</Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 9 9]/XStep 9/YStep 9/Resources{all}>>", b"/Bad Do % SECRET pattern"),
            "badfont": "<</Type/Font/Subtype/Type1/BaseFont/SECRET-font>>", "badgs": "<</CA 1/Name(SECRET state)>>", "gs": "<</SMask<</S/Alpha/G{group}>>>>",
            "group": (FORM + "/Group<</S/Transparency>>/Resources{all}>>", b"/Good Do"), "form": (FORM + "/Resources{all}>>", b"/Good Do"),
            "t3": t3 + "/Resources{all}>>", "glyph": ("<<>>", glyph + b"/Good Do")}
    res = "/Resources{all}"
    yield "form", two_pages(res, more=rest, content="/Form Do", shared=both), True, ""
    yield "form-in-form", two_pages(res, more=rest | {"form": (FORM + ">>", b"/Pat scn")}, content="/Form Do", shared=both), True, ""
    yield "pattern", two_pages(res, more=rest, content="/Pattern cs /Pat scn", shared=both), True, ""
    yield "type3", two_pages(res, more=rest, content="/T3 9 Tf", shared=both), True, ""
    yield "type3-without", two_pages(res, more=rest | {"t3": t3 + ">>"}, content="/T3 9 Tf", shared=both), True, ""
    yield "mask", two_pages(res, more=rest, content="/Gs gs", shared=both), True, ""
    yield "appearance", two_pages(res + "/Annots[<</Subtype/Stamp/Rect[0 0 9 9]/AP<</N<</On{form}>>/D{form}>>>>]", more=rest, shared=both), True, ""
    yield "appearance-without", two_pages(res + "/Annots[{note}]", more=rest | {"form": (FORM + ">>", b"/Good Do"), "note": "<</Subtype/Stamp/Rect[0 0 9 9]/AP<</R{form}/N{form}>>>>"}, shared=both), True, ""
    widget = "/Subtype/Widget/FT/Tx/Rect[0 0 9 9]"
    resources = "/DR<</XObject<</Bad{bad}>>/Font<</Fine{fine}/Bad{badfont}>>/Pattern<</Bad{badpat}>>>>"
    fonts = rest | {"all": "<<>>", "fine": "<</Type/Font/Subtype/Type1/BaseFont/public-font>>"}
    yield "form-resources", two_pages("/Annots[{w}]", "/AcroForm<</Fields[{w}]" + resources + ">>", fonts | {"w": f"<<{widget}/T(public)/DA(/Fine 9 Tf)/P{{p1}}>>"}), True, ""
    yield "form-default", two_pages("/Annots[{w}]", "/AcroForm<</Fields[{w}]/DA(/Fine 9 Tf)" + resources + ">>", fonts | {"w": f"<<{widget}/T(public)/P{{p1}}>>"}), True, ""
    hidden = {"w": f"<<{widget}/T(public)/Parent{{f}}/P{{p1}}>>", "w2": f"<<{widget}/T(SECRET name)/V(SECRET value)/Parent{{f}}/P{{p2}}>>",
              "f": "<</T(person)/Kids[{w}{w2}{h}<</T(SECRET direct)/V(SECRET)>>]>>", "h": "<</T(SECRET hidden)/Kids[{h2}]/Parent{f}>>", "h2": "<</T(SECRET deeper)/Parent{h}>>"}
    yield "lost-fields", two_pages("/Annots[{w}]", more=hidden, page_two="/Annots[{w2}]"), True, ""
    yield "fields", two_pages("/Annots[{w}]", "/AcroForm<</Fields[{f}<</T(SECRET loose)>>]/CO[{w2}{w}]>>", hidden, page_two="/Annots[{w2}]"), True, ""
    layers = {"l1": "<</Type/OCG/Name(public)>>", "l2": "<</Type/OCG/Name(SECRET layer)>>", "o": "[(SECRET group){l2}[(SECRET inner){l2}]]", "u": "<</Event/Print/Category[/Print]/OCGs[{l2}]>>",
              "u1": "<</Event/View/Category[/View]/OCGs{both}>>", "both": "[{l2}{l1}]"}
    order = "/D<</Order[[(public group){l1}[(SECRET below){l2}]]{o}(SECRET loose)]/AS[{u}{u1}]/RBGroups[{both}[{l2}]]/OFF[{l2}]/Locked[{l2}{l1}]>>"
    yield "layers", two_pages("/Resources<</Properties<</L{l1}>>>>", "/OCProperties<</OCGs[{l1}{l2}]" + order + ">>", layers, "/OC/L BDC EMC", "/Resources<</Properties<</L{l2}>>>>"), True, ""
    private = {"mine": "<</Page{p2}/Content{c2}/Text(SECRET words)>>"}
    yield "private", two_pages("/PieceInfo<</App<</Private{mine}>>>>/AppOwn{mine}", more=private), False, "private data"
    yield "private-form", two_pages("/Resources<</XObject<</F{f}>>>>", more=private | {"f": (FORM + "/PieceInfo<</App<</Private{mine}>>>>>>", b"% public")}, content="/F Do"), True, "private data"
    yield "private-note", two_pages("/Annots[<</Subtype/Text/Rect[0 0 9 9]/Contents(public)/Own{c2}>>]"), True, ""
    # keys that are not in the standard link the members of a tree: pdfcpu writes /Previous in bookmarks
    chained = {"m1": "<</Title(public)/Parent{o}/Next{m2}/Dest[{p1}/Fit]/Number 7/Previous{m2}>>", "m2": "<</Title(SECRET two)/Parent{o}/Prev{m1}/Next{m3}/Dest[{p2}/Fit]/Previous{m3}>>",
               "m3": "<</Title(SECRET three)/Parent{o}/Prev{m2}/Previous{m1}/Dest[{p2}/Fit]>>", "o": "<</First{m1}/Last{m3}/Count 3>>"}
    yield "bookmark-keys", two_pages("", "/Outlines{o}", chained), True, "private data"
    yield "bookmark-list", two_pages("", "/Outlines{o}", chained | {"m1": "<</Title(public)/Parent{o}/Next{m2}/Dest[{p1}/Fit]/Others[<</To[{m2}]>>]>>"}), True, "private data"
    link = "/Annots[<</Subtype/Link/Rect[0 0 9 9]/Contents(public)/Dest(a)>>]"
    yield "place-keys", two_pages(link, "/Names<</Dests<</Names[(a){d1}(b){d2}]>>>>", {"d1": "<</D[{p1}/Fit]/SD[{t}/Fit]/Previous{d2}>>", "t": "<</S/P/P{t}/Alt(SECRET tag)>>", "d2": "<</D[{p2}/Fit]/Own(SECRET place)>>"}), True, "private data"
    yield "place-direct", two_pages(link, "/Names<</Dests<</Names[(a)<</D[{p1}/Fit]/Previous{d2}>>(b){d2}]>>>>", {"d2": "<</D[{p2}/Fit]/Own(SECRET place)>>"}), True, "private data"
    yield "layer-keys", two_pages("/Resources<</Properties<</L{l1}>>>>", "/OCProperties<</OCGs[{l1}{l2}]/D<</AS[<</Event/View/Category[/View]/OCGs[{l1}]/Previous{l2}>>]>>>>",
                                  {"l1": "<</Type/OCG/Name(public)/Previous{l2}>>", "l2": "<</Type/OCG/Name(SECRET layer)>>"}, "/OC/L BDC EMC"), True, "private data"
    yield "label-keys", two_pages("/Annots[<</Subtype/Text/Rect[0 0 9 9]/Contents(public)>>]", "/PageLabels<</Nums[0<</S/D/Previous{b}>>1{b}]>>", {"b": "<</P(SECRET label)>>"}), True, "private data"
    yield "field-keys", two_pages("/Annots[{w}]", "/AcroForm<</Fields[{w}{w2}]>>", {"w": "<</Subtype/Widget/FT/Tx/T(public)/Rect[0 0 9 9]/Previous{w2}>>", "w2": "<</FT/Tx/T(SECRET field)/Previous{w}>>"}), True, "private data"
    yield "private-note-2", two_pages("/Annots[<</Subtype/Text/Rect[0 0 9 9]/Contents(public)/Number 7/Own[<</Image{bad}>>]>>]"), True, "private data"
    yield "article", two_pages("/Annots[<</Subtype/Link/Rect[0 0 9 9]/Contents(public)/A<</S/Thread/D{t}>>>>]", "/Threads[{t}]",
                               {"t": "<</F{bead}/I<</Title(SECRET title)>>>>", "bead": "<</T{t}/N{bead}/V{bead}/P{p2}/R[0 0 9 9]/Own(SECRET bead)>>"}), True, "article threads"
    for name, start in (("open", "<</S/GoTo/D[{p1}/Fit]/Next{js}>>"), ("open-2", "<</S/GoTo/D[{p1}/Fit]/Next[<</S/JavaScript/JS(SECRET script)>>]>>")):
        yield name, two_pages("", "/OpenAction" + start, {"js": "<</S/JavaScript/JS(SECRET script)>>"}), False, "scripts"


def test_private():
    """A page that is taken alone brings nothing of the others, by whatever way it could; a document that is whole loses nothing."""
    for name, m, public, words in private_files():
        m.write(f"p-{name}.pdf")
        for way, args in (("split", ["split", f"p-{name}.pdf", "-o", f"p-{name}"]), ("pages", ["pages", f"p-{name}.pdf", "--keep", "1", "-o", "p.pdf", "--force"]),
                          ("merge", ["merge", f"p-{name}.pdf", "--pages", "1", "a.pdf", "-o", "p.pdf", "--force"])):
            r = good(f"private {name}: {way}", run(*args))
            d = out(f"p-{name}/p-{name}-1.pdf" if way == "split" else "p.pdf")
            text = d.everything()
            found = sorted(set(re.findall(rb"SECRET[ \w-]{0,12}", text)))
            check(f"private {name}: {way}", not found, found)
            check(f"private {name}: {way}: what the page uses", not public or b"public" in text)
            check(f"private {name}: {way}: message", words in r.stderr.decode(), r.stderr)
            check(f"private {name}: {way}: nothing superfluous", len(d.reachable()) == sum(1 for n in d.where if not (isinstance(d[Ref(n)], dict) and d[Ref(n)].get("Type") in ("ObjStm", "XRef"))))
        for way, args in (("merge", ["merge", f"p-{name}.pdf", "a.pdf"]), ("rotate", ["rotate", f"p-{name}.pdf", "--by", "90"])):
            good(f"whole {name}: {way}", run(*args, "-o", "p.pdf", "--force"))
            text = out("p.pdf").everything()
            missing = [w for w in m.words(rb"(?:SECRET|public)[ \w-]*") if w not in text]
            check(f"whole {name}: {way}", not missing, missing)
    # content that is not to be read: all that is listed stays, and that is said
    m = two_pages("/Resources{all}", more={"c1": ("<</Filter/FlateDecode>>", b"no such data")}, shared="/XObject<</Good{good}/Bad{bad}>>")
    m.write("p-unknown.pdf")
    r = run("pages", "p-unknown.pdf", "--keep", "1", "-o", "p.pdf", "--force")
    check("what a page uses is not known", b"SECRETim" in out("p.pdf").everything() and b"all that they list was kept" in r.stderr and r.returncode == 6, r.stderr)
    m = two_pages("/Resources{all}", more={"form": (FORM + "/Filter/Unknown/Resources{all}>>", b"x")}, content="/Form Do", shared="/XObject<</Form{form}/Bad{bad}>>")
    m.write("p-unknown2.pdf")
    r = run("pages", "p-unknown2.pdf", "--keep", "1", "-o", "p.pdf", "--force")
    check("what a drawing uses is not known", b"SECRETim" in out("p.pdf").everything() and b"was kept" in r.stderr, r.stderr)
    m = two_pages("", "/Names<</EmbeddedFiles<</Names[(a){file}(b){file}]>>>>", {"file": "<</Type/Filespec/F(public.txt)>>"})
    m.write("p-files.pdf")
    for args in (["pages", "p-files.pdf", "--keep", "1"], ["merge", "p-files.pdf", "--pages", "1", "a.pdf"]):
        r = run(*args, "-o", "p.pdf", "--force")
        check(f"attachments that stay: {args[0]}", b"2 attachments of the document were kept" in r.stderr and b"public.txt" in out("p.pdf").everything(), r.stderr)
    r = run("rotate", "p-files.pdf", "--by", "90", "-o", "p.pdf", "--force")
    check("a whole document keeps them without a word", not r.stderr, r.stderr)


def test_names_of_the_file():
    """Letters, fonts and pictures may be called like the keys of anything else: what an object is follows from where it is named."""
    names = "A AA AP B Contents D DA DR Dest F FT H I IRT Kids N Next P Parent PieceInfo R Rect Resources S SE StructParent StructParents Subtype T Type V".split()
    glyphs = "".join(f"/{n}{{g{n}}}" for n in names)
    fonts = "".join(f"/{n}{{f{n}}}" for n in names)
    more = {f"g{n}": ("<<>>", f"9 0 0 0 9 9 d1 % public glyph {n}".encode()) for n in names} | {f"f{n}": f"<</Type/Font/Subtype/Type1/BaseFont/public-font-{n}>>" for n in names}
    codes = f"/FirstChar 65/LastChar {64 + len(names)}/Widths[{'9 ' * len(names)}]/Encoding<</Differences[65{''.join('/' + n for n in names)}]>>"
    more |= {"procs": f"<<{glyphs}>>", "fonts": f"<<{fonts}>>", "t3": f"<</Type/Font/Subtype/Type3/FontBBox[0 0 9 9]/FontMatrix[1 0 0 1 0 0]{codes}/CharProcs{{procs}}/Resources<<>>>>",
             "form": (FORM + "/Resources{res}>>", "".join(f"/{n} 9 Tf " for n in names).encode()), "res": "<</Font{fonts}>>", "tags": "<</Type/StructTreeRoot/ParentTree<</Nums[0[null]]>>>>"}
    m = two_pages("/Resources<</Font<</F1{t3}>>/XObject<</Form{form}>>>>/StructParents 0", "/StructTreeRoot{tags}", more, "BT /F1 9 Tf (ABC) Tj ET /Form Do")
    m.write("names.pdf")
    wanted = {w for w in m.words(rb"public[ \w-]*")}
    for args in (["pages", "names.pdf", "--keep", "1"], ["merge", "names.pdf", "--pages", "1", "a.pdf"], ["merge", "names.pdf", "a.pdf"], ["pages", "names.pdf", "--keep", "2,1"], ["rotate", "names.pdf", "--by", "90"]):
        r = good("names of the file", run(*args, "-o", "names1.pdf", "--force"))
        text = out("names1.pdf").everything()
        check(f"names of the file: {' '.join(args)}", not (gone := [w for w in wanted if w not in text]) and b"private" not in r.stderr, (gone, r.stderr))
    # the same with a list that cannot be cut down
    m.bodies["form"] = (m.bodies["form"][0].replace(FORM, FORM + "/Filter/Unknown"), m.bodies["form"][1])
    m.write("names.pdf")
    run("pages", "names.pdf", "--keep", "1", "-o", "names1.pdf", "--force")
    text = out("names1.pdf").everything()
    check("names of the file: unknown", all(w in text for w in wanted if w.startswith(b"public-font")))


def test_lost_parts():
    """Lengths that count the keyword too, and content that is gone, are noticed as when reading."""
    book(3).write("whole.pdf")
    raw = (WORK / "whole.pdf").read_bytes()
    n = int(re.search(rb"/Length (\d+)>>\nstream\nBT", raw)[1])
    commands = (["pages", "--keep", "1"], ["rotate", "--by", "90"], ["merge", "a.pdf"], ["split"])
    for by in (10, 11, 5):
        (WORK / "long.pdf").write_bytes(re.sub(rb"/Length %d>>(?=\nstream\nBT)" % n, b"/Length %d>>" % (n + by), raw))
        for args in commands:
            r = good("a length", run(args[0], "long.pdf", *args[1:], "-o", "long" if args[0] == "split" else "long1.pdf", "--force"))
            d = out("long/long-1.pdf" if args[0] == "split" else "long1.pdf")
            check(f"/Length too large by {by}: {args[0]}", b"endstream" not in d[d[d.pages[0]]["Contents"]].data() and b"corrected" in r.stderr, r.stderr)
    m = re.search(rb"\n(\d+) 0 obj\n<<[^>]*>>\nstream\nBT /F1 .*?endobj", raw, re.S)
    (WORK / "gone.pdf").write_bytes(raw[:m.start() + 1] + b"\0" * (m.end() - m.start() - 1) + raw[m.end():])
    for args in commands:
        r = run(args[0], "gone.pdf", *args[1:], "-o", "gone" if args[0] == "split" else "gone1.pdf", "--force")
        check(f"content that is gone: {args[0]}", r.returncode == 6 and b"is missing" in r.stderr, (r.returncode, r.stderr))


def test_lost_list():
    """A page whose list of resources is gone, and whose content is not to be read: it gets an empty list, not none."""
    m = two_pages("/Resources{gone}", more={"c1": ("<</Filter/FlateDecode>>", b"no such data"), "gone": "null"})
    m.write("lost-list.pdf")
    run("pages", "lost-list.pdf", "--keep", "1", "-o", "lost-list1.pdf")
    d = out("lost-list1.pdf")
    check("a lost list of resources", d[d.pages[0]].get("Resources") == {}, d[d.pages[0]])


def test_wrong_list():
    """The same when the list of resources is another thing, such as the catalog."""
    two_pages("/Resources{root}", more={"c1": ("<</Filter/FlateDecode>>", b"no such data")}).write("wrong-list.pdf")
    run("pages", "wrong-list.pdf", "--keep", "1", "-o", "wrong-list1.pdf")
    d = out("wrong-list1.pdf")
    check("a list of resources that is none", d[d.pages[0]].get("Resources") == {}, d[d.pages[0]])


def test_lost_layers():
    """Lists of layers in a file whose layers are lost leave nothing behind."""
    m = two_pages("", "/OCProperties<</OCGs[{gone}]/D<</Order[{l}]/AS[{u}]>>>>", {"gone": "null", "l": "<</Type/OCG/Name(x)>>", "u": "<</Event/Print/OCGs[{l}]>>"})
    m.bodies["root"] = (m.bodies["root"][0].replace("{gone}", "7"), None)
    m.write("lost-layers.pdf")
    good("lost layers", run("merge", "lost-layers.pdf", "a.pdf", "-o", "lost-layers1.pdf"))
    d = out("lost-layers1.pdf")
    check("lost layers", len(d.reachable()) == sum(1 for n in d.where if not (isinstance(d[Ref(n)], dict) and d[Ref(n)].get("Type") in ("ObjStm", "XRef"))))


def growing_files():
    """Small files whose parts multiply when one thing is written out for each that names it."""
    n = 2000
    refs = lambda name, count=n: "".join(f"{{{name}{i}}}" for i in range(count))
    listed = "/XObject<<" + "".join(f"/X{i}{{x{i}}}" for i in range(n)) + ">>"
    drawings = lambda content, res="{all}": {f"x{i}": (FORM + f"/Resources{res}>>", content(i)) for i in range(n)}
    chain = drawings(lambda i: f"/X{i + 1} Do".encode())
    yield "chain", two_pages("/Resources{all}", more=chain, content="/X0 Do", shared=listed)
    yield "chain-inherited", two_pages("", more=chain | {"tree": f"<</Type/Pages/Count 2/Kids[{{p1}}{{p2}}]/MediaBox[0 0 9 9]/Resources<<{listed}>>>>"}, content="/X0 Do", shared=listed)
    yield "circle", two_pages("/Resources{all}", more=drawings(lambda i: f"/X{(i + 1) % n} Do".encode()), content="/X0 Do", shared=listed)
    yield "damaged", two_pages("/Resources{all}", more=drawings(lambda i: b"/X0 Do") | {"x0": ("<</Filter/FlateDecode" + FORM[2:] + "/Resources{all}>>", b"no data")}, content=" ".join(f"/X{i} Do" for i in range(n)), shared=listed)
    # one without a list of its own names everything, so everybody who draws it needs everything
    every = " ".join(f"/Y{i} gs" for i in range(5000)).encode()
    states = "/ExtGState<<" + "".join(f"/Y{i}{{y}}" for i in range(5000)) + ">>"
    yield "missing", two_pages("/Resources{all}", more=drawings(lambda i: b"/X0 Do %d" % i) | {"x0": (FORM + ">>", every), "y": "<</CA 1>>"}, content=" ".join(f"/X{i} Do" for i in range(n)), shared=listed + states)
    m = book(0, page=lambda i: "")
    m.add("tree", f"<</Type/Pages/Count {n}/MediaBox[0 0 9 9]/Kids[{refs('p')}]>>").add("res", f"<<{states}>>").add("y", "<</CA 1>>").add("c", "<<>>", every)
    for i in range(n):
        m.add(f"p{i}", "<</Type/Page/Parent{tree}/Contents{c}/Resources{res}>>")
    yield "one-content", m
    book_of = lambda catalog, page=lambda i: "": book(n, catalog, page)
    m = Maker().add("root", f"<</Type/Catalog/Pages{{tree}}/PageLabels<</Nums[0<</S/D/P({'x' * 50_000})>>]>>>>").add("tree", f"<</Type/Pages/Count {n}/MediaBox[0 0 9 9]/Kids[{refs('p')}]>>")
    for i in range(n):
        m.add(f"p{i}", "<</Type/Page/Parent{tree}>>")
    yield "label", m
    widget = "/FT/Tx/Subtype/Widget/Rect[0 0 1 1]"
    m = two_pages(f"/Annots[{refs('w')}]", f"/AcroForm<</Fields[{refs('w')}]/DA(/F{'x' * 50_000} 9 Tf)>>", {f"w{i}": f"<<{widget}/T(n{i})>>" for i in range(n)})
    yield "style", m
    m = two_pages(f"/Annots[{refs('w')}]", f"/AcroForm<</Fields[{refs('f')}]>>", {"kids": f"[{refs('w')}]"} | {f"w{i}": f"<<{widget}/Parent{{f{i}}}>>" for i in range(n)} | {f"f{i}": f"<</T(n{i})/Kids{{kids}}>>" for i in range(n)})
    yield "kids", m
    # lists in lists in lists, each the same one a hundred times
    order = {f"o{i}": f"[({'t' * 5000})" + (f"{{o{i + 1}}}" * 100 if i < 6 else "{l1}") + "]" for i in range(7)}
    yield "order", two_pages("/Resources<</Properties<</L{l1}>>>>", "/OCProperties<</OCGs[{l1}]/D<</Order{o0}/RBGroups{o0}>>>>", order | {"l1": "<</Type/OCG/Name(x)>>"}, "/OC/L BDC EMC")
    m = two_pages("", "/Names<</EmbeddedFiles<</Names[" + "".join(f"(n{i}){{file}}" for i in range(5000)) + "]>>>>", {"file": "<</F(x)>>"})
    yield "files", m


def test_growth():
    """No output grows out of proportion to its input."""
    for name, m in growing_files():
        m.write(f"grow-{name}.pdf")
        size = (WORK / f"grow-{name}.pdf").stat().st_size
        ways = [["pages", "--keep", "1"], ["pages", "--keep", "z-1"], ["merge", "a.pdf"], ["rotate", "--by", "90"], ["pages", "--keep", "1,1,1,1,1,1,1,1"]]
        for args in ways:
            begun = spent()
            r = run(args[0], f"grow-{name}.pdf", *args[1:], "-o", "grow.pdf", "--force")
            made, took = (WORK / "grow.pdf").stat().st_size, spent() - begun
            check(f"growth {name}: {' '.join(args)}", r.returncode in (0, 6) and made < 4 * size + 500_000 and took < 5, (r.returncode, size, made, round(took, 1), r.stderr[-300:]))
    # a page that is listed over and over is there as often; that ends somewhere
    m = Maker().add("root", "<</Type/Catalog/Pages{tree}>>").add("tree", "<</Type/Pages/Count 20000/MediaBox[0 0 9 9]/Kids[" + "{p}" * 20_000 + "]>>")
    m.add("p", f"<</Type/Page/Parent{{tree}}/Contents{{c}}/Own({'x' * 100_000})>>").add("c", "<<>>", b"q Q")
    m.write("grow-pages.pdf")
    (WORK / "grow.pdf").unlink()
    r = run("rotate", "grow-pages.pdf", "--by", "90", "-o", "grow.pdf")
    left = [f for f in os.listdir(WORK) if f.startswith(".pdfblood")]
    check("a page listed 20,000 times", r.returncode in (0, 4) and not left and (r.returncode == 4 or (WORK / "grow.pdf").stat().st_size < 150_000_000), (r.returncode, r.stderr[-300:]))


def test_shapes():
    """Whether a value stands in its place or is an object of its own never matters."""
    settings = ("/OCProperties<</OCGs[{l1}{l2}]/D<</Order[[(Group){l1}]{l2}]/AS[<</Event/Print/Category[/Print]/OCGs[{l1}]>>]/RBGroups[[{l1}{l2}]]/OFF[{l2}]/Locked[{l1}]>>>>"
                "/PageLabels<</Nums[0<</S/r/P(x)>>]>>/Names<</Dests<</Names[(a)[{p1}/Fit](b)<</D[{p2}/Fit]>>]>>/EmbeddedFiles<</Names[(f)<</F(x.txt)>>]>>>>/Dests<</old[{p2}/Fit]>>"
                "/AcroForm<</Fields[{w}]/DA(/F 9 Tf)/DR<</Font<</F{font}>>>>/CO[{w}]>>/Outlines<</First{m}/Last{m}>>/ViewerPreferences<</Duplex/Simplex>>/OpenAction[{p1}/Fit]"
                "/Threads[<</F{bead}>>]/MarkInfo<</Marked true>>/OutputIntents[<</S/GTS_PDFX/Info(press)>>]")
    more = {"l1": "<</Type/OCG/Name(one)>>", "l2": "<</Type/OCG/Name(two)>>", "font": "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>", "bead": "<</P{p1}/R[0 0 9 9]>>",
            "w": "<</Subtype/Widget/FT/Tx/T(name)/Rect[0 0 9 9]/P{p1}/AA<</K<</S/JavaScript/JS(1)>>>>>>", "m": "<</Title(mark)/Dest(b)>>"}
    page = "/Rotate 90/CropBox[1 1 99 99]/Annots[{w}<</Subtype/Link/Rect[0 0 9 9]/A<</S/GoTo/D(b)>>>>]/Resources<</Properties<</L{l1}/M{l2}>>/Font<</F{font}>>>>"
    two_pages(page, settings, more, "/OC/L BDC /F 9 Tf /M EMC", page).write("shape.pdf")
    good("shapes", run("rotate", "shape.pdf", "--by", "180", "-o", "shape0.pdf"))
    import edit_shape
    for f in ("shape0.pdf",):
        for fault in edit_shape.compare(BIN, WORK / f, WORK):
            check("shapes", False, fault)


def test_links_in_folder():
    """What already has the name of a part in the folder is never written through: with --force a link is replaced itself."""
    if not may_link(WORK):
        return
    data = (WORK / "a.pdf").read_bytes()
    folder = WORK / "folder"
    folder.mkdir()
    (WORK / "precious.txt").write_text("precious")
    os.symlink("../precious.txt", folder / "a-1.pdf")
    os.symlink("../nowhere.txt", folder / "a-2.pdf")
    os.symlink("../a.pdf", folder / "a-3.pdf")
    r = run("split", "a.pdf", "-o", "folder")
    check("links without --force", r.returncode == 1 and b"output_exists" in r.stderr and len(os.listdir(folder)) == 3, (r.returncode, r.stderr))
    good("links with --force", run("split", "a.pdf", "-o", "folder", "--force"))
    check("what the links lead to stays", (WORK / "precious.txt").read_text() == "precious" and not (WORK / "nowhere.txt").exists() and (WORK / "a.pdf").read_bytes() == data)
    check("the links are replaced", sorted(os.listdir(folder)) == [f"a-{i}.pdf" for i in range(1, 5)] and not any(f.is_symlink() for f in folder.iterdir()))
    check("the parts", [text_of(folder / f"a-{i}.pdf") for i in range(1, 5)] == [[f"A page {i}"] for i in range(1, 5)])
    if not WINDOWS:
        (folder / "a-2.pdf").unlink()
        os.mkfifo(folder / "a-2.pdf")
        before = (folder / "a-1.pdf").stat().st_ino
        r = run("split", "a.pdf", "-o", "folder", "--force")
        check("a pipe with the name of a part", r.returncode == 1 and b"no file" in r.stderr and (folder / "a-1.pdf").stat().st_ino == before, (r.returncode, r.stderr))
    # the folder itself may be a link, which the user has named
    (WORK / "real").mkdir()
    os.symlink("real", WORK / "by-link", target_is_directory=True)
    good("a folder by a link", run("split", "a.pdf", "-o", "by-link"))
    check("a folder by a link", len(os.listdir(WORK / "real")) == 4)


def test_input_kept():
    """The file behind standard input is an input as well."""
    data = (WORK / "a.pdf").read_bytes()
    for args in (["pages", "-", "--keep", "1"], ["rotate", "-", "--by", "90"], ["merge", "b.pdf", "-"], ["form", "-", "--set", "a=b"]):
        (WORK / "same.pdf").write_bytes(data)
        with open(WORK / "same.pdf", "rb") as f:
            r = subprocess.run([BIN, *args, "-o", "same.pdf", "--force"], stdin=f, cwd=WORK, capture_output=True)
        check(f"{args[0]}: the file behind standard input", r.returncode == 2 and b"also an input" in r.stderr and (WORK / "same.pdf").read_bytes() == data, (r.returncode, r.stderr))
    (WORK / "values.json").write_text("{}")
    r = run("form", "a.pdf", "--fill", "values.json", "-o", "values.json", "--force")
    with open(WORK / "values.json", "rb") as f:
        r2 = subprocess.run([BIN, "form", "a.pdf", "--fill", "-", "-o", "values.json", "--force"], stdin=f, cwd=WORK, capture_output=True)
    check("the values for a form", b"also an input" in r.stderr and b"also an input" in r2.stderr and (WORK / "values.json").read_text() == "{}", (r.stderr, r2.stderr))
    with open(WORK / "same.pdf", "ab") as f:
        r = subprocess.run([BIN, "pages", "same.pdf", "--keep", "1", "-o", "-"], stdout=f, cwd=WORK, stderr=subprocess.PIPE)
    check("standard output that goes to an input", r.returncode == 2 and (WORK / "same.pdf").read_bytes() == data, (r.returncode, r.stderr))
    (WORK / "inputs").mkdir()
    (WORK / "inputs/x-1.pdf").write_bytes(data)
    shutil.copy(WORK / "a.pdf", WORK / "x.pdf")
    with open(WORK / "inputs/x-1.pdf", "rb") as f:
        os.link(WORK / "inputs/x-1.pdf", WORK / "inputs/page-1.pdf")
        r = subprocess.run([BIN, "split", "-", "-o", "inputs", "--force"], stdin=f, cwd=WORK, capture_output=True)
    check("a part that would replace the file behind standard input", r.returncode == 2 and (WORK / "inputs/x-1.pdf").read_bytes() == data, (r.returncode, r.stderr))
    subprocess.run([BIN, "pages", "-", "--keep", "1", "-o", "piped-in.pdf"], stdin=subprocess.DEVNULL, cwd=WORK, capture_output=True)
    r = run("pages", "-", "--keep", "1", "-o", "piped-in.pdf", stdin=data)
    check("a pipe is no file", r.returncode == 0 and (WORK / "piped-in.pdf").exists(), r.stderr)


def test_many():
    """A hundred thousand of everything takes time for each, not for each pair."""
    n = 100_000
    refs = lambda name, count=n: "".join(f"{{{name}{i}}}" for i in range(count))
    base = lambda catalog, more, page="", two="": two_pages(page, catalog, more, page_two=two)
    cases = {
        "names": base("/Names<</EmbeddedFiles<</Names[" + "(same){f}" * n + "]>>>>", {"f": "<</F(x)>>"}),
        "places": base("/Names<</Dests<</Names[" + "".join(f"(n{i:06})[{{p1}}/Fit]" for i in range(n)) + "]>>>>", {}),
        "fields": base("/AcroForm<</Fields[" + refs("w") + "]>>", {f"w{i}": "<</T(same)/FT/Tx>>" for i in range(n)}),
        "field-names": base("/AcroForm<</Fields[" + refs("w") + "]>>", {f"w{i}": f"<</T(n{i})/FT/Tx/Subtype/Widget/Rect[0 0 1 1]>>" for i in range(n)}, "/Annots[" + refs("w") + "]"),
        "fonts": base("/AcroForm<</Fields[{w}]/DR<</Font<<" + "".join(f"/F{i}{{f}}" for i in range(n)) + ">>>>>>", {"f": "<</Type/Font/BaseFont/X>>", "w": "<</T(a)/FT/Tx/DA(/F7 9 Tf)/Subtype/Widget/Rect[0 0 9 9]>>"}, "/Annots[{w}]"),
        "layers": base("/OCProperties<</OCGs[" + refs("l") + "]/D<</Order[" + refs("l") + "]/OFF[" + refs("l") + "]/Locked[" + refs("l") + "]>>>>",
                       {f"l{i}": f"<</Type/OCG/Name({i})>>" for i in range(n)} | {"all": "<</Properties<<" + "".join(f"/L{i}{{l{i}}}" for i in range(n)) + ">>>>"}, "/Resources{all}"),
        "labels": base("/PageLabels<</Nums[" + "".join(f"{i}<</S/D>>" for i in range(n)) + "]>>", {}),
    }
    book_of = book(2000, "/Names<</EmbeddedFiles<</Names[" + "".join(f"(n{i}){{file}}" for i in range(20_000)) + "]>>>>/PageLabels<</Nums[" + "".join(f"{i}<</S/D/St 1>>" for i in range(20_000)) + "]>>"
                   "/OCProperties<</OCGs[" + refs("l", 20_000) + "]/D<</Order[" + refs("l", 20_000) + "]/OFF[" + refs("l", 20_000) + "]>>>>/AcroForm<</Fields[" + refs("w", 20_000) + "]/CO[" + refs("w", 20_000) + "]>>",
                   lambda i: f"/Annots[{{w{i}}}]/OC{{l{i}}}")
    book_of.add("file", "<</F(x)>>")
    for i in range(20_000):
        book_of.add(f"l{i}", f"<</Type/OCG/Name({i})>>").add(f"w{i}", f"<</T(n{i})/FT/Tx/Subtype/Widget/Rect[0 0 1 1]>>")
    # every page draws forms that share one long list with all the others
    shared = Maker().add("root", "<</Type/Catalog/Pages{tree}>>").add("tree", "<</Type/Pages/Count 2000/MediaBox[0 0 9 9]/Kids[" + refs("p", 2000) + "]/Annots{notes}/Resources<</XObject<<" + "".join(f"/X{i}{{x{i}}}" for i in range(20_000)) + ">>>>>>")
    shared.add("res", "<</XObject<<" + "".join(f"/X{i}{{x{i}}}" for i in range(20_000)) + ">>>>").add("notes", "[" + refs("a", 5000) + "]")
    for i in range(20_000):
        shared.add(f"x{i}", FORM + "/Resources{res}>>", f"/X{i + 1} Do".encode() if i % 10 < 9 else b"q Q")
    for i in range(5000):
        shared.add(f"a{i}", "<</Subtype/Text/Rect[0 0 1 1]>>")
    for i in range(2000):
        shared.add(f"p{i}", f"<</Type/Page/Parent{{tree}}/Contents{{c{i}}}/Annots{{notes}}>>").add(f"c{i}", "<<>>", f"/X{i * 10} Do".encode())
    for name, m in cases.items():
        m.write(f"many-{name}.pdf")
        for args in (["pages", "--keep", "1"], ["merge", "a.pdf"], ["pages", "--keep", "2,1"], ["split"]):
            begun = spent()
            r = run(args[0], f"many-{name}.pdf", *args[1:], "-o", f"many-{name}" if args[0] == "split" else "many.pdf", "--force")
            took = spent() - begun
            check(f"many {name}: {' '.join(args)}", r.returncode == 0 and took < 3 * SLOWER, (r.returncode, round(took, 1), r.stderr[-200:]))
    for name, m in (("book", book_of), ("shared", shared)):
        m.write(f"many-{name}.pdf")
        if name == "shared":
            # each part has all annotations of its page
            shutil.copy(WORK / "many-shared.pdf", WORK / "many-notes.pdf")
            begun = spent()
            r = run("pages", "many-notes.pdf", "--keep", "z-1", "-o", "many.pdf", "--force")
            took, size = spent() - begun, (WORK / "many.pdf").stat().st_size
            check("many shared: pages", r.returncode == 0 and took < 5 * SLOWER and size < 6_000_000, (r.returncode, round(took, 1), size, r.stderr[-200:]))
            for i in range(2000):
                m.bodies[f"p{i}"] = (m.bodies[f"p{i}"][0].replace("/Annots{notes}", ""), None)
            m.write("many-shared.pdf")
        for args in (["split"], ["rotate", "--by", "90"], ["merge", f"many-{name}.pdf"]):
            begun = spent()
            r = run(args[0], f"many-{name}.pdf", *args[1:], "-o", f"many-{name}" if args[0] == "split" else "many.pdf", "--force")
            took = spent() - begun
            size = 0 if args[0] == "split" or r.returncode else (WORK / "many.pdf").stat().st_size
            check(f"many {name}: {args[0]}", r.returncode == 0 and took < 5 * SLOWER and size < 5_000_000, (r.returncode, round(took, 1), size, r.stderr[-200:]))
        shutil.rmtree(WORK / f"many-{name}", ignore_errors=True)
    # the same file, and the same range, over and over
    begun = spent()
    r = run("split", "a.pdf", "--ranges", ",".join(["1"] * 3000), "-o", "ranges-many")
    check("many equal ranges", len(os.listdir(WORK / "ranges-many")) == 3000 and spent() - begun < 5 * SLOWER, r.stderr[-200:])


def test_one_file():
    """What is said about names has to be true for one file too."""
    m = two_pages("", "/Dests<</a[{p1}/Fit]>>/Names<</Dests<</Names[(a)[{p1}/Fit]]>>>>/AcroForm<</Fields[{w}]>>", {"w": "<</T(a)/FT/Tx/Subtype/Widget/Rect[0 0 9 9]>>"})
    m.bodies["p1"] = (m.bodies["p1"][0].replace("/Contents", "/Annots[{w}]/Contents"), None)
    m.write("one.pdf")
    for keep in ("1", "1,1"):
        r = good(f"one file, {keep}", run("pages", "one.pdf", "--keep", keep, "-o", "one1.pdf", "--force"))
        check(f"one file, {keep}: names", b"two files" not in r.stderr and b"renamed" in r.stderr, r.stderr)
    m = book(1, "/AcroForm<</Fields[" + "".join(f"{{w{i}}}" for i in range(6000)) + "]>>")
    for i in range(6000):
        m.add(f"w{i}", f"<</T(same{i % 3000})/FT/Tx>>")
    m.write("same-names.pdf")
    r = run("merge", "same-names.pdf", "a.pdf", "-o", "same-names1.pdf")
    d = out("same-names1.pdf")
    names = [d[f]["T"] for f in d[d.root["AcroForm"]]["Fields"]]
    check("fields of one name in one file stay together", b"renamed" not in r.stderr and len(set(names)) == 3000, (r.stderr, len(set(names))))


def test_loose_field():
    """A form whose only field stands in its list, where a reference belongs."""
    book(2, "/AcroForm<</Fields[<</T(loose)/FT/Tx/V(value)>>]>>").write("loose.pdf")
    for args in (["merge", "loose.pdf", "a.pdf"], ["pages", "loose.pdf", "--keep", "z-1"]):
        good("a loose field", run(*args, "-o", "loose1.pdf", "--force"))
        d = out("loose1.pdf")
        check(f"a loose field: {args[0]}", [d[f]["V"] for f in d[d.root.get("AcroForm", {"Fields": []})]["Fields"]] == [b"value"], d.root)


def test_claims():
    """What the metadata claims of the first file may not hold for the output, which is said."""
    def one(name, metadata, tagged):
        m = book(2, "/Metadata{meta}" + ("/StructTreeRoot{tags}/MarkInfo<</Marked true>>" if tagged else ""), lambda i: "/StructParents 0" if tagged else "")
        m.add("meta", "<</Type/Metadata/Subtype/XML>>", b"<x>" + metadata + b"</x>").add("tags", "<</Type/StructTreeRoot/K[{t}]/ParentTree<</Nums[0[{t}]]>>>>").add("t", "<</S/P/P{tags}/Pg{p1}/K 0>>")
        m.write(name)
    one("ua.pdf", b"<pdfuaid:part>1</pdfuaid:part>", True)
    one("pdfa.pdf", b"<pdfaid:part>2</pdfaid:part>", False)
    r = run("pages", "ua.pdf", "--keep", "1", "-o", "claim.pdf")
    check("PDF/UA without tags", b"PDF/UA" in r.stderr, r.stderr)
    r = run("merge", "ua.pdf", "a.pdf", "-o", "claim1.pdf")
    check("PDF/UA with a file that is none", b"PDF/UA" in r.stderr, r.stderr)
    r = run("merge", "pdfa.pdf", "a.pdf", "-o", "claim2.pdf")
    check("PDF/A with a file that is none", b"PDF/A" in r.stderr, r.stderr)
    r = run("merge", "pdfa.pdf", "pdfa.pdf", "-o", "claim3.pdf")
    check("PDF/A with PDF/A", b"PDF/A" not in r.stderr, r.stderr)
    r = run("rotate", "ua.pdf", "--by", "90", "-o", "claim4.pdf")
    check("PDF/UA whole", b"PDF/UA" not in r.stderr, r.stderr)


def test_tag_gaps():
    """A page whose number is missing in the tags of its own file must not find those of the next."""
    def one(name, number):
        m = book(2, "/StructTreeRoot{tags}/MarkInfo<</Marked true>>", lambda i: f"/StructParents {number if i == 2 else 0}", name[0])
        m.add("tags", "<</Type/StructTreeRoot/K[{t}]/ParentTree<</Nums[0[{t}]]>>/ParentTreeNextKey 1>>").add("t", f"<</S/P/T({name})/P{{tags}}/Pg{{p1}}/K 0>>")
        m.write(name)
    one("t1.pdf", 1)
    one("t2.pdf", 5)
    good("tags with gaps", run("merge", "t1.pdf", "t2.pdf", "t1.pdf", "-o", "gaps.pdf"))
    d = out("gaps.pdf")
    tree = d.tree(d[d.root["StructTreeRoot"]]["ParentTree"], "Nums")
    owner = [[d[t]["T"] for t in d[tree[d[p]["StructParents"]]]] if d[p]["StructParents"] in tree else None for p in d.pages]
    check("tags with gaps", owner == [[b"t1.pdf"], None, [b"t2.pdf"], None, [b"t1.pdf"], None], owner)


def test_files():
    """Permissions, names in JSON, help, and what is said when a split is stopped."""
    shutil.copy(WORK / "a.pdf", WORK / "mode.pdf")
    # Windows has lists of who may do what, and gives a new file those of its folder
    for mode in () if WINDOWS else (0o666, 0o600, 0o640, 0o444):
        (WORK / "kept-mode.pdf").unlink(missing_ok=True)
        (WORK / "kept-mode.pdf").write_bytes(b"old")
        os.chmod(WORK / "kept-mode.pdf", mode)
        good("mode", run("rotate", "a.pdf", "--by", "90", "-o", "kept-mode.pdf", "--force"))
        check(f"mode {mode:o} is kept", (WORK / "kept-mode.pdf").stat().st_mode & 0o777 == mode, oct((WORK / "kept-mode.pdf").stat().st_mode))
    old = os.umask(0o027)
    good("umask", run("rotate", "a.pdf", "--by", "90", "-o", "new-mode.pdf"))
    good("umask", run("split", "a.pdf", "-o", "new-mode"))
    os.umask(old)
    modes = [(WORK / f).stat().st_mode & 0o777 for f in ("new-mode.pdf", "new-mode/a-1.pdf")]
    check("a new file gets the usual permissions", WINDOWS or modes == [0o640, 0o640], [oct(m) for m in modes])
    for name in ("ñandú 1.pdf".encode(), *(() if WINDOWS else (b"new\nline.pdf", "ñandú \"1\".pdf".encode(), b"back\\slash.pdf"))):
        r = subprocess.run([BIN, "rotate", "a.pdf", "--by", "90", "-o", os.fsdecode(name), "--json"], cwd=WORK, capture_output=True)
        j = json.loads(r.stdout)
        check(f"--json gives the real name: {name!r}", os.path.exists(WORK / j["output"]) and "output_hex" not in j, r.stdout)
    # macOS has no names that are not UTF-8: its file system refuses them
    if sys.platform not in ("win32", "darwin"):
        r = subprocess.run([BIN, b"rotate", b"a.pdf", b"--by", b"90", b"-o", b"latin\xf1.pdf", b"--json"], cwd=WORK, capture_output=True)
        check("a name that is not UTF-8", bytes.fromhex(json.loads(r.stdout)["output_hex"]) == b"latin\xf1.pdf", r.stdout)
    for command, word in (("merge", b"--pages"), ("split", b"--every"), ("rotate", b"--by"), ("pages", b"--keep"), ("form", b"--set")):
        r = run(command, "--help")
        check(f"{command} --help", r.returncode == 0 and word in r.stdout and b"--strategy" not in r.stdout and len(r.stdout) < 2500, r.stdout[:300])
    m = book(3)
    m.add("x2", "<</Type/XObject/Subtype/Image/Width 1/Height 1/BitsPerComponent 8/ColorSpace/DeviceGray>>", os.urandom(60_000_000).replace(b"endstream", b""))
    m.write("too-large.pdf")
    r = run("split", "too-large.pdf", "-o", "too-large", "--max-memory", "64M")
    check("a split that is stopped", r.returncode == 4 and b"nothing was written" not in r.stderr and b"complete" in r.stderr, (r.returncode, r.stderr))


def test_stopped_split():
    """A split that is stopped leaves complete parts and nothing else."""
    book(1500).write("stop.pdf")
    left = 0
    for i in range(60):
        place = WORK / f"stop{i}"
        p = subprocess.Popen([BIN, "split", "stop.pdf", "-o", place], cwd=WORK, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0)
        time.sleep((0.02 if WINDOWS else 0.003) + (0.01 if WINDOWS else 0.001) * (i % 30))
        try:
            p.terminate() if i % 2 else interrupt(p)
        except (ProcessLookupError, PermissionError):
            pass  # it was done already
        p.wait()
    # the second process sees that the first is gone
    time.sleep(1)
    for i in range(60):
        place = WORK / f"stop{i}"
        left += bool([f for f in os.listdir(place) if f.startswith(".pdfblood")]) if place.is_dir() else 0
    check("a stopped split leaves nothing unfinished", left == 0, f"{left} of 60")


def test_killed():
    """However the program ends, nothing unfinished stays behind."""
    m = book(1)
    m.add("x1", "<</Type/XObject/Subtype/Image/Width 1/Height 1/BitsPerComponent 8/ColorSpace/DeviceGray>>", os.urandom(30_000_000).replace(b"endstream", b""))
    m.write("heavy.pdf")
    for how, ends in (("ended", lambda p: p.terminate()), ("interrupted", interrupt), ("killed", lambda p: end(p.pid))):
        # there a process takes longer to start
        for wait in (0.015, 0.03, 0.06, 0.12) if WINDOWS else (0.004, 0.012):
            p = subprocess.Popen([BIN, "merge", "heavy.pdf", *["heavy.pdf"] * 3, "-o", "killed.pdf", "--force"], cwd=WORK, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0)
            time.sleep(wait)
            try:
                ends(p)
            except (ProcessLookupError, PermissionError):
                pass  # it was done already
            p.wait()
            time.sleep(0.3 if WINDOWS else 0.1)
            left = [f for f in os.listdir(WORK) if f.startswith(".pdfblood")]
            check(f"{how} after {wait} s", not left, left)
            if (WORK / "killed.pdf").exists():
                out("killed.pdf")
                os.remove(WORK / "killed.pdf")
    r = run("merge", "heavy.pdf", "-o", "large.pdf", "--max-memory", "64M")
    check("--max-memory", (r.returncode == 0 or (r.returncode == 4 and b"--max-memory" in r.stderr)) and not [f for f in os.listdir(WORK) if f.startswith(".pdfblood")], (r.returncode, r.stderr))


def test_pictures_killed():
    """The same for the pictures of a file: whichever process ends, and however, no half-made one stays."""
    m = Maker().add("root", "<</Type/Catalog/Pages{tree}>>").add("tree", "<</Type/Pages/Count 1/Kids[{p}]/MediaBox[0 0 99 99]>>")
    m.add("p", "<</Type/Page/Parent{tree}/Contents{c}/Resources<</XObject<<" + "".join(f"/I{i}{{x{i}}}" for i in range(30)) + ">>>>>>")
    m.add("c", "<<>>", b"".join(b"/I%d Do " % i for i in range(30)))
    for i in range(30):
        m.add(f"x{i}", "<</Type/XObject/Subtype/Image/Width 1400/Height 1400/BitsPerComponent 8/ColorSpace/DeviceRGB>>", hashlib.shake_128(b"p%d" % i).digest(1400 * 1400 * 3))
    m.write("pictures.pdf")
    seen = 0
    half = lambda: [f for f in os.listdir(WORK / "pictures") if f.startswith(".pdfblood")] if (WORK / "pictures").is_dir() else []
    for how in ("first", "second", "second by a fault", "interrupt"):
        for _ in range(4):
            shutil.rmtree(WORK / "pictures", ignore_errors=True)
            p = subprocess.Popen([BIN, "images", "pictures.pdf", "-o", "pictures"], cwd=WORK, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0)
            second = second_process(p.pid, 0)
            until = spent() + 20
            while not half() and p.poll() is None and spent() < until:
                pass
            try:
                if half() and second:
                    interrupt(p) if how == "interrupt" else end(p.pid if how == "first" else second, by_fault="fault" in how)
                    seen += 1
            except (ProcessLookupError, PermissionError):
                pass
            p.wait(30)
            until = spent() + 3
            while half() and spent() < until:
                time.sleep(0.01)
            check(f"pictures, {how} ended", not half(), half())
    check("some were ended while writing", seen >= 8, seen)


def test_other_inputs():
    """What is read besides the PDF is not replaced either."""
    form = book(1, "/AcroForm<</Fields[{f}]/DA(/Helv 0 Tf 0 g)>>")
    form.add("f", "<</FT/Tx/T(name)/Type/Annot/Subtype/Widget/Rect[10 10 90 30]/P{p1}>>")
    form.write("other.pdf")
    (WORK / "values.json").write_text('{"name": "x"}')
    r = run("form", "other.pdf", "--fill", "values.json", "-o", "values.json", "--force")
    check("the values are an input", r.returncode == 2 and b"also an input" in r.stderr and (WORK / "values.json").read_text() == '{"name": "x"}', (r.returncode, r.stderr))
    if sys.platform == "linux":
        before = (WORK / "other.pdf").read_bytes()
        with open(WORK / "other.pdf", "rb") as f:
            r = subprocess.run([BIN, "rotate", "-", "--by", "90", "-o", "other.pdf", "--force"], cwd=WORK, stdin=f, capture_output=True, timeout=30)
        check("and so is standard input", r.returncode == 2 and b"also an input" in r.stderr and (WORK / "other.pdf").read_bytes() == before, (r.returncode, r.stderr))
    good("split over parts that are there", run("split", "other.pdf", "-o", "over"))
    good("split over parts that are there", run("split", "other.pdf", "-o", "over", "--force"))


def one_group(t):
    """The lines of one group of tests, each in a directory of its own, so that they can run side by side."""
    global WORK
    WORK = WORK / t.__name__
    WORK.mkdir(parents=True)
    book(4).write("a.pdf")
    book(3, tag="B").write("b.pdf")
    lines = io.StringIO()
    with contextlib.redirect_stdout(lines):
        try:
            t()
        except Exception as e:
            failures.append(t.__name__)
            print(f"FAIL {t.__name__}: {type(e).__name__}: {e}\n{''.join(traceback.format_tb(e.__traceback__)[-2:])}")
    # the compiler refuses a directory that holds links or pipes
    for f in list(WORK.rglob("*")):
        if f.is_symlink() or f.is_fifo():
            f.unlink()
    return len(failures), lines.getvalue()


def main():
    shutil.rmtree(WORK, ignore_errors=True)
    wanted = sys.argv[1:]
    tests = [v for k, v in globals().items() if k.startswith("test_") and (not wanted or k.removeprefix("test_") in wanted)]
    failed = 0
    # the longest first
    tests.sort(key=lambda t: t.__name__ not in ("test_many", "test_growth", "test_killed", "test_standard_input", "test_stopped_split"))
    with multiprocessing.Pool(4, maxtasksperchild=1) as pool:
        for n, lines in pool.imap_unordered(one_group, tests):
            print(lines, end="", flush=True)
            failed += n
    print(f"edit: {failed} failures in {len(tests)} groups")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
