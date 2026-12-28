"""End-to-end tests of the command line on small PDFs built here: output, errors, exit statuses."""

import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from processes import BIN, ROOT, WINDOWS, end, end_softly, go_on, may_link, pause, processes, second_process

WORK = ROOT / "build" / "cli"


def pdf(objects: list[bytes], trailer: bytes = b"") -> bytes:
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R %s>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, trailer, start)
    return bytes(out)


def stream(data: bytes, filters: bytes = b"") -> bytes:
    return b"<< /Length %d %s>>\nstream\n%s\nendstream" % (len(data), filters, data)


def document(contents: list[bytes], trailer: bytes = b"") -> bytes:
    """One page per content stream object body, all with Helvetica as F1."""
    n = len(contents)
    kids = b" ".join(b"%d 0 R" % (4 + 2 * i) for i in range(n))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d /MediaBox [0 0 200 200] >>" % (kids, n),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, content in enumerate(contents):
        objects.append(b"<< /Type /Page /Parent 2 0 R /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> >> >>" % (5 + 2 * i))
        objects.append(content)
    return pdf(objects, trailer)


def text_page(words: bytes) -> bytes:
    return stream(b"BT /F1 10 Tf 20 100 Td (%s) Tj ET" % words)


GRID = stream(
    b"20 20 m 180 20 l S 20 60 m 180 60 l S 20 100 m 180 100 l S "
    b"20 20 m 20 100 l S 100 20 m 100 100 l S 180 20 m 180 100 l S "
    b'BT /F1 10 Tf 25 75 Td (a, "b") Tj 80 0 Td (c) Tj -80 -40 Td (d) Tj ET'
)

passed = 0


def check(name: str, condition: bool, detail: object = "") -> None:
    global passed
    if not condition:
        sys.exit(f"cli test failed: {name}: {detail!r}")
    passed += 1


def rc4(key: bytes, data: bytes) -> bytes:
    s, j, out = list(range(256)), 0, bytearray()
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) % 256
        s[i], s[j] = s[j], s[i]
    a = b = 0
    for c in data:
        a = (a + 1) % 256
        b = (b + s[a]) % 256
        s[a], s[b] = s[b], s[a]
        out.append(c ^ s[(s[a] + s[b]) % 256])
    return bytes(out)


def locked_document(password: bytes) -> bytes:
    """One page encrypted with the 40-bit standard handler (revision 2), `password` as user password."""
    pad = bytes.fromhex("28bf4e5e4e758a4164004e56fffa01082e2e00b6d0683e802f0ca9fe6453697a")
    file_id, owner, p = b"0123456789abcdef", bytes(32), -4
    key = hashlib.md5((password + pad)[:32] + owner + (p & 0xFFFFFFFF).to_bytes(4, "little") + file_id).digest()[:5]
    content = b"BT /F1 10 Tf 20 100 Td (opened) Tj ET"
    object_key = hashlib.md5(key + (5).to_bytes(3, "little") + (0).to_bytes(2, "little")).digest()[:10]
    encrypt = b"<< /Filter /Standard /V 1 /R 2 /P %d /O <%s> /U <%s> >>" % (p, owner.hex().encode(), rc4(key, pad).hex().encode())
    return pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [4 0 R] /Count 1 /MediaBox [0 0 200 200] >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /Page /Parent 2 0 R /Contents 5 0 R /Resources << /Font << /F1 3 0 R >> >> >>",
            stream(rc4(object_key, content)),
            encrypt,
        ],
        b"/Encrypt 6 0 R /ID [<%s> <%s>] " % (file_id.hex().encode(), file_id.hex().encode()),
    )


def run(*args: str, password: str | None = None) -> tuple[int, str, str]:
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
    if password is not None:
        env["PDFBLOOD_PASSWORD"] = password
    p = subprocess.run([BIN, *args], capture_output=True, timeout=30, env=env)
    return p.returncode, p.stdout.decode(), p.stderr.decode()


def write(name: str, data: bytes) -> str:
    path = WORK / name
    path.write_bytes(data)
    return str(path)


def takes_name(name: bytes) -> bool:
    """Whether the disk takes a file of this name: that of macOS wants names in UTF-8."""
    folder = os.fsencode(tempfile.mkdtemp(prefix="pdfblood-name-"))
    try:
        os.close(os.open(folder + b"/" + name, os.O_CREAT | os.O_WRONLY))
        # Windows makes a file of another name for some, and one in another folder where there is a backslash
        return os.listdir(folder) == [name]
    except (OSError, ValueError):
        return False
    finally:
        shutil.rmtree(folder)


def ceiling() -> None:
    """The program's own ceiling on memory: the file that reaches it ends with an error, and the others come out whole."""
    # 300,000 words take some 200 MB; the pages around them next to nothing
    crowd = stream(zlib.compress(b"BT /F1 2 Tf " + b"".join(b"1 0 0 1 %d %d Tm (%d) Tj " % (i * 7 % 200, i * 13 % 199, i % 97) for i in range(300_000)) + b"ET"), b"/Filter /FlateDecode ")
    heavy = write("heavy.pdf", document([text_page(b"before"), crowd, text_page(b"after")]))
    first, last = write("light-1.pdf", document([text_page(b"first")])), write("light-2.pdf", document([text_page(b"last")]))
    small = ("--max-memory", "64M")

    code, out, _ = run("text", heavy)
    check("enough memory", code == 0 and "before" in out and "after" in out, (code, out[:200]))
    code, out, err = run("text", heavy, *small)
    check("ceiling alone", code == 6 and out.startswith("before") and "after" not in out and "limit_exceeded" in err and "more than 64 MB" in err, (code, out[:200], err))
    code, out, err = run("read", heavy, *small)
    check("ceiling in read", code == 6 and "limit_exceeded" in err, (code, out[:200], err))

    secret = write("password.pdf", locked_document(b"open sesame"))
    odd = os.fsencode(WORK / "name-") + next(name for name in (b"\xff.pdf", b"\x01.pdf", b"\xc3\xa9.pdf") if takes_name(name))
    shutil.copyfile(last, os.fsdecode(odd))
    files = [first, heavy, last, heavy, secret, os.fsdecode(odd)]
    for form in ("--json", "--jsonl", "--csv", ""):
        command = "tables" if form == "--csv" else "text"
        got = set()
        for jobs in ("1", "2", "4", "4", "8"):
            code, out, err = run(command, *files, *small, "--jobs", jobs, *([form] if form else []), password="open sesame")
            got.add((code, out, err))
        check(f"ceiling, the same with any number of jobs {form}", len(got) == 1, [(c, o[:300], e) for c, o, e in got])
        check(f"ceiling among others {form}", code == 6 and err.count("more than 64 MB") == 2, (code, err))
        if form == "--json":
            records = [json.loads(line) for line in out.splitlines()]
            check("ceiling closes its JSON", [len(r["pages"]) for r in records] == [1, 1, 1, 1, 1, 1] and [r.get("error", {}).get("code") for r in records] == [None, "limit_exceeded"] * 2 + [None] * 2, records)
            check("the password is kept", records[4]["pages"][0]["text"] == "opened", records[4])
        if form == "--jsonl":
            records = [json.loads(line) for line in out.splitlines()]
            check("ceiling says so in a record", [r["result"] for r in records] == ["first", "before", None, "last", "before", None, "opened", "last"] and records[2]["error"]["code"] == "limit_exceeded", records)

    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
    with open(heavy, "rb") as f:
        p = subprocess.run([BIN, "text", "--jsonl", "--jobs", "4", *small, first, "-", last], stdin=f, capture_output=True, timeout=30, env=env)
    records = [json.loads(line) for line in p.stdout.splitlines()]
    check("ceiling on standard input", p.returncode == 6 and [r["result"] for r in records] == ["first", "before", None, "last"], (p.returncode, records, p.stderr))
    # a reader that takes its time, and one that leaves
    p = subprocess.Popen([BIN, "text", "--jobs", "4", *small, first, heavy, last], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    time.sleep(1)
    out, err = p.communicate(timeout=30)
    check("ceiling and a slow reader", b"first" in out and b"last" in out and err.count(b"limit_exceeded") == 1, (out[:200], err))
    code, _, err = run("text", first, "--max-memory", "10M")
    check("ceiling too low", code == 2 and "from 64M" in err, (code, err))
    for size in ("0", "1G", "300000K", "100000000"):
        code, out, _ = run("text", first, "--max-memory", size)
        check(f"ceiling {size}", code == 0 and out.strip() == "first", (code, out))


def halves() -> None:
    """In the JSON forms a page is written whole or not at all, whenever the reading process ends."""
    crowd = stream(zlib.compress(b"BT /F1 2 Tf " + b"".join(b"1 0 0 1 %d %d Tm (%d) Tj " % (i * 7 % 200, i * 13 % 199, i % 97) for i in range(60_000)) + b"ET"), b"/Filter /FlateDecode ")
    big = write("halves.pdf", document([text_page(b"before"), crowd, crowd, text_page(b"after")]))
    first, last = write("light-1.pdf", document([text_page(b"first")])), write("light-2.pdf", document([text_page(b"last")]))
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}

    def cut(command: list[str]) -> tuple[int, bytes, bytes]:
        """Kills the reading process while a page of `big`, longer than a pipe holds, is on its way to the first one."""
        p = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        pid = second_process(p.pid, 0.03)
        pause(p.pid)
        # the first process takes nothing now: once the other one no longer works, it waits in the middle of a page
        worked, since = -1.0, time.time()
        while time.time() - since < 0.4:
            now = processes()[pid][2]
            if now > worked + 0.015:
                worked, since = now, time.time()
        end(pid)
        go_on(p.pid)
        out, err = p.communicate(timeout=60)
        return p.returncode, out, err

    for form in ("--jsonl", "--json"):
        for jobs in ("1", "4"):
            command = [BIN, "words", form, "--jobs", jobs, first, big, last]
            whole = subprocess.run(command, capture_output=True, timeout=60, env=env)
            check(f"crowded file {form} {jobs}", whole.returncode == 0 and len(whole.stdout) > 500_000, (whole.returncode, whole.stderr))
            code, out, err = cut(command)
            if jobs == "4":
                # among others it is tried again, and goes on where the last whole page ended
                check(f"cut in a page and made good {form}", (code, out, err) == (0, whole.stdout, whole.stderr), (code, len(out), len(whole.stdout), err))
                continue
            check(f"cut in a page {form}", code == 7 and err.count(b"internal_error") == 1, (code, err))
            records, wanted = ([json.loads(line) for line in text.splitlines()] for text in (out, whole.stdout))
            if form == "--jsonl":
                mine = [r for r in records if r["file"] == big]
                check("the pages before it are whole", 1 <= len(mine) <= 3 and mine[:-1] == [r for r in wanted if r["file"] == big][: len(mine) - 1], len(mine))
                check("then its error", mine[-1]["page"] is None and mine[-1]["error"]["code"] == "internal_error", str(mine[-1])[:300])
                check("and the others", [r for r in records if r["file"] != big] == [r for r in wanted if r["file"] != big], str(records)[:300])
            else:
                check("the others are the same", [records[0], records[2]] == [wanted[0], wanted[2]], str(records)[:300])
                pages = records[1].get("pages", [])
                check("the pages before it are whole", len(pages) <= 2 and pages == wanted[1]["pages"][: len(pages)] and records[1]["error"]["code"] == "internal_error", str(records[1])[-300:])

    # the same by the ceiling, wherever it falls: from too little for the page to enough for it
    dense = stream(zlib.compress(b"BT /F1 2 Tf " + b"".join(b"1 0 0 1 %d %d Tm (%d) Tj " % (i * 7 % 200, i * 13 % 199, i % 97) for i in range(200_000)) + b"ET"), b"/Filter /FlateDecode ")
    large = write("ceilings.pdf", document([text_page(b"before"), dense, text_page(b"after")]))

    def under(mb: int, form: str) -> tuple[int, bytes]:
        p = subprocess.run([BIN, "chars", form, "--jobs", "1", "--max-memory", f"{mb}M", large, last], capture_output=True, timeout=60, env=env)
        return p.returncode, p.stdout

    for form in ("--json", "--jsonl"):
        codes = []
        sizes = [*range(64, 256, 12), 1024]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            for mb, (code, out) in zip(sizes, pool.map(under, sizes, [form] * len(sizes))):
                files = {json.loads(line)["file"] for line in out.splitlines()}
                check(f"JSON under a ceiling of {mb} MB {form}", code in (0, 6) and files == {large, last}, (code, len(out)))
                codes.append(code)
        check(f"the ceiling was reached and was not {form}", (codes[0], codes[-1]) == (6, 0), codes)

    # a page is out before the next ones are read
    many = write("many.pdf", document([text_page(b"before")] + [dense] * 4))
    for form in ("--jsonl", "--json"):
        began = time.time()
        p = subprocess.Popen([BIN, "words", form, many], stdout=subprocess.PIPE, env=env)
        got, came = b"", 0.0
        while part := os.read(p.stdout.fileno(), 65536):
            got += part
            if not came and b"before" in got:
                came = time.time() - began
        took = time.time() - began
        p.stdout.close()
        check(f"page by page {form}", p.wait() == 0 and 0 < came < took / 2, (came, took))


def blame() -> None:
    """Standard input cannot be read twice, so nothing else is read beside it: it pays for no other file."""
    # each fits well below the ceiling, eight at a time do not
    crowd = stream(zlib.compress(b"BT /F1 2 Tf " + b"".join(b"1 0 0 1 %d %d Tm (%d) Tj " % (i * 7 % 200, i * 13 % 199, i % 97) for i in range(60_000)) + b"ET"), b"/Filter /FlateDecode ")
    medium, first = write("medium.pdf", document([crowd])), write("light-1.pdf", document([text_page(b"first")]))
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
    for before in ([], [first], [first, first]):
        command = [BIN, "text", "--jsonl", "--jobs", "8", "--max-memory", "96M", *before, "-", *[medium] * 8]
        p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        # long enough for the other files to reach the ceiling, were they read meanwhile
        time.sleep(0.8)
        out, err = p.communicate(document([text_page(b"piped")]), timeout=60)
        records = [json.loads(line) for line in out.splitlines()]
        check(f"standard input among large files, after {len(before)}", [(r["file"], r["result"]) for r in records[: len(before) + 1]] == [(f, "first") for f in before] + [("-", "piped")], (p.returncode, err))
        check(f"and those files, after {len(before)}", p.returncode == 0 and err == b"" and [r["file"] for r in records[len(before) + 1 :]] == [medium] * 8 and not any(r["error"] for r in records), (p.returncode, err))


def faults() -> None:
    """A process that dies while it reads takes nothing of the other files with it, and what is out is not written twice."""
    crowd = stream(zlib.compress(b"BT /F1 2 Tf " + b"".join(b"1 0 0 1 %d %d Tm (%d) Tj " % (i * 7 % 200, i * 13 % 199, i % 97) for i in range(120_000)) + b"ET"), b"/Filter /FlateDecode ")
    slow = write("slow.pdf", document([text_page(b"before")] + [crowd] * 6 + [text_page(b"after")]))
    first, last = write("light-1.pdf", document([text_page(b"first")])), write("light-2.pdf", document([text_page(b"last")]))
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
    for form in (["--jsonl"], ["--json"], []):
        for jobs in ("1", "4"):
            command = [BIN, "text", *form, "--jobs", jobs, first, slow, last]
            whole = subprocess.run(command, capture_output=True, timeout=60, env=env)
            check(f"slow file {form} {jobs}", whole.returncode == 0, whole.stderr)
            for times in (1, 5):
                p = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
                killed = 0
                with concurrent.futures.ThreadPoolExecutor(1) as pool:
                    got = pool.submit(p.communicate, None, 60)
                    while killed < times:
                        pid = second_process(p.pid, 0.1)
                        if pid is None:
                            break
                        try:
                            end(pid, by_fault=killed % 2 == 1)
                        except ProcessLookupError:
                            break
                        killed += 1
                        while processes().get(pid, (0, False, 0))[:2] == (p.pid, True) and p.poll() is None:
                            time.sleep(0.001)
                    out, err = got.result()
                check(f"killed {form} {jobs} {times}", killed >= 1, killed)
                if times == 1 and jobs == "4":
                    # among others it is tried again
                    check(f"one death is made good {form}", p.returncode == 0 and out == whole.stdout and err == whole.stderr, (p.returncode, len(out), len(whole.stdout), err))
                else:
                    check(f"a file that kills is given up {form} {jobs}", p.returncode == 7 and err.count(b"internal_error") == 1, (p.returncode, err))
                    check(f"the others are whole {form} {jobs}", b"first" in out and b"last" in out and out.count(b"before") <= 1, out[:300])
                    if form == ["--jsonl"]:
                        records = [json.loads(line) for line in out.splitlines()]
                        pages = [(r["file"], r["page"]) for r in records]
                        check(f"each page once {jobs}", len(set(pages)) == len(pages) and [r["file"] for r in records if r["error"]] == [slow], pages)
                    if form == ["--json"]:
                        check(f"valid JSON {jobs}", [json.loads(line)["file"] for line in out.splitlines()] == [first, slow, last], out[:300])
    # when the first process is gone nobody waits for the second
    p = subprocess.Popen([BIN, "text", slow], stdout=subprocess.DEVNULL, env=env)
    pid = second_process(p.pid, 0.05)
    p.kill()
    p.wait()
    for _ in range(200):
        if not processes().get(pid, (0, False, 0))[1]:
            break
        time.sleep(0.005)
    else:
        check("the second process ends with the first", False, pid)


def abandoned() -> None:
    """Whoever waits for the program may go in many ways; both processes end then, also in the middle of a long computation."""
    words = lambda n: stream(zlib.compress(b"BT /F1 2 Tf " + b"".join(b"1 0 0 1 %d %d Tm (%d) Tj " % (i * 7 % 200, i * 13 % 199, i % 97) for i in range(n)) + b"ET"), b"/Filter /FlateDecode ")
    # neither writes anything before all of it is read
    long = write("abandoned.pdf", document([words(200_000)] * 60))
    fields = 4000
    kids = b" ".join(b"%d 0 R" % (5 + i) for i in range(fields))
    form = write("abandoned-form.pdf", pdf([b"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [%s] /DA (/Helv 0 Tf 0 g) >> >>" % kids, b"<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 200 200] >>",
                                            b"<< /Type /Page /Parent 2 0 R /Annots [%s] >>" % kids, b"<< >>"]
                                           + [b"<< /FT /Tx /T (f%d) /Type /Annot /Subtype /Widget /Rect [1 1 9 9] /P 3 0 R >>" % i for i in range(fields)]))
    commands = {"read": ["read", long, "--find", "nowhere"], "merge": ["merge", *[long, form] * 150, "-o", "-"], "text": ["text", "--layout", "--jobs", "1", long]}
    # a program between, as `time` and shells are, is all that gets the signal
    between = [sys.executable, "-c", "import subprocess, sys; subprocess.call(sys.argv[1:])"]
    ways = {
        "a request": lambda p, first, second: end_softly(first), "a kill": lambda p, first, second: end(first),
        "a request to the second": lambda p, first, second: end_softly(second), "a closed pipe": lambda p, first, second: p.stdout.close(),
        "a kill of the program between": lambda p, first, second: (end(p.pid), p.stdout.close()),
    }
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
    slowest = 0.0
    for name, command in commands.items():
        for way, stop in ways.items():
            p = subprocess.Popen([*(between if "between" in way else []), BIN, *command], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
            first = p.pid
            for _ in range(2000):
                now = processes()
                if "between" not in way:
                    break
                first = next((pid for pid, (parent, _, _) in now.items() if parent == p.pid), 0)
                if first:
                    break
                time.sleep(0.002)
            second = second_process(first, 0.05)
            check(f"{name} is still at work, {way}", second is not None, (first, processes().get(first)))
            before = processes()
            stop(p, first, second)
            began = time.time()
            runs = lambda pid: processes().get(pid, (0, False, 0))[1]
            # On a busy computer they may wait long for their turn. What counts is that they do not go on working: the work
            # that is left would take them several seconds of the processor.
            worked = 0.0
            while worked < 1.5 and time.time() - began < 60:
                now = processes()
                still = [pid for pid in (first, second) if now.get(pid, (0, False, 0))[1]]
                if not still:
                    break
                worked = sum(now[pid][2] - before.get(pid, (0, False, 0.0))[2] for pid in still)
                time.sleep(0.005)
            took = time.time() - began
            slowest = max(slowest, took)
            left = [pid for pid in (first, second) if runs(pid)]
            for pid in left:
                end(pid)
            if not p.stdout.closed:
                p.stdout.close()
            p.wait(10)
            check(f"{name} ends after {way}", not left, (left, took, worked))
    # what goes to a file is wanted, whoever listens to what is said about it
    out = WORK / "unheard.pdf"
    out.unlink(missing_ok=True)
    p = subprocess.Popen([BIN, "merge", *[long] * 40, "-o", str(out)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    p.stdout.close()
    p.wait(60)
    check("a file is made though nobody listens", out.exists(), p.returncode)
    print(f"abandoned: the slowest took {slowest:.2f} s to end")


def unreadable(folder: pathlib.Path) -> None:
    """Why a file cannot be read, with its name, and what to try as a plain line."""
    (folder / "closed.pdf").write_bytes(b"%PDF-1.4")
    links = may_link(folder)
    if links:
        (folder / "link.pdf").symlink_to("nowhere.pdf")
    (folder / "shut").mkdir()
    for name in ("closed.pdf", "shut"):
        if WINDOWS:
            subprocess.run(["icacls", str(folder / name), "/deny", "*S-1-1-0:(RD)"], check=True, capture_output=True)
        else:
            (folder / name).chmod(0)

    def told(*args: str) -> tuple[int, str]:
        p = subprocess.run([BIN, *args], capture_output=True, text=True, cwd=folder)
        return p.returncode, p.stderr

    start = "pdfblood: error[io_error]: "
    look = 'dir "."' if WINDOWS else "ls -la ."
    kept = ", or another program keeps it open" if WINDOWS else ""
    code, err = told("read", "archivo.pdf")
    check("no such file", (code, err) == (3, start + 'no such file "archivo.pdf" in this folder\ntry: ' + look + "\n"), (code, err))
    # Windows does not say which part of a path is wrong
    part = "" if WINDOWS else ": a part of its path is no directory"
    for name, why in (("a b.pdf", 'no such file "a b.pdf" in this folder'), ("sub/a.pdf", 'no such file "sub/a.pdf"'), ("closed.pdf/a.pdf", 'no such file "closed.pdf/a.pdf"' + part),
                      ("link.pdf", 'the link "link.pdf" leads to a file that does not exist')):
        if name == "link.pdf" and not links:
            continue
        check(f"why not {name}", told("text", name) == (3, f"{start}{why}\n"), told("text", name))
    # several files: the name stands before the reason
    check("no such file among others", told("text", "archivo.pdf", "otro.pdf") == (3, f"{start}archivo.pdf: no such file in this folder\n{start}otro.pdf: no such file in this folder\n"), told("text", "archivo.pdf", "otro.pdf"))
    code, err = told("read", ".")
    check("a directory", code == 2 and "read takes one file, not a directory\nnext: pdfblood inspect .\n" in err and "<" not in err, (code, err))
    # root may read everything
    if WINDOWS or os.geteuid() != 0:
        code, err = told("read", "closed.pdf")
        check("no permission", (code, err) == (3, start + 'no permission to read the file "closed.pdf"' + f"{kept}\ntry: {look}\n"), (code, err))
        code, err = told("text", "shut")
        check("closed directory", code == 3 and "shut: no permission to read the directory" in err, (code, err))


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    two = write("two.pdf", document([text_page(b"first page"), text_page(b"second page")]))

    check("text", run("text", two) == (0, "first page\n\x0csecond page\n", ""), run("text", two))
    code, out, _ = run("text", two, "--pages", "2", "--json")
    check("text json", code == 0 and json.loads(out) == {"pages": [{"page": 2, "text": "second page"}]}, out)
    code, out, _ = run("words", two, "--pages=1", "--json")
    words = json.loads(out)["pages"][0]["words"]
    check("words json", [w["text"] for w in words] == ["first", "page"] and words[0]["x0"] == 20.0, words)
    code, out, _ = run("words", two, "--pages", "1")
    check("words tsv", code == 0 and out.startswith("1\t20.0\t") and out.splitlines()[0].endswith("\tfirst"), out)
    code, out, _ = run("info", two, "--json")
    info = json.loads(out)
    check("info", info["page_count"] == 2 and info["pages"][0] == {"page": 1, "width": 200.0, "height": 200.0, "rotation": 0, "has_text": True}, info)

    grid = write("grid.pdf", document([GRID]))
    code, out, _ = run("tables", grid, "--json")
    check("tables json", json.loads(out)["pages"][0]["tables"] == [[['a, "b"', "c"], ["d", ""]]], out)
    code, out, _ = run("tables", grid, "--csv")
    check("tables csv", (code, out) == (0, '"a, ""b""",c\nd,\n'), out)
    # a row is a line, though a cell has several
    several = write("cell-lines.pdf", document([stream(b"0.5 w 10 20 m 190 20 l S 10 50 m 190 50 l S 10 90 m 190 90 l S 10 20 m 10 90 l S 100 20 m 100 90 l S 190 20 m 190 90 l S "
                                                       b"BT /F1 10 Tf 15 75 Td (two) Tj 0 -12 Td (lines) Tj 90 12 Td (b) Tj -90 -40 Td (c) Tj 90 0 Td (d) Tj ET")]))
    kept = '"two\nlines",b\nc,d\n'
    for more, want in (([], "two lines,b\nc,d\n"), (["--compat", "csv-lines"], kept), (["--compat", "pdfplumber"], kept)):
        code, out, err = run("tables", several, "--csv", "--strategy", "lines", *more)
        check(f"line breaks in CSV {more}", (code, out) == (0, want), (out, err))
    code, out, _ = run("tables", several, "--json")
    check("line breaks in JSON", json.loads(out)["pages"][0]["tables"][0][0][0] == "two\nlines", out)
    code, out, _ = run("tables", grid)
    check("tables plain", out == '# page 1 table 1\na, "b" | c\nd | \n', out)
    code, out, _ = run("tables", grid, "--strategy", "text", "--json")
    check("tables text strategy", code == 0 and "tables" in json.loads(out)["pages"][0], out)

    # settings and crop, under pdfplumber's names
    code, out, _ = run("words", two, "--pages", "1", "--set", "x_tolerance=10", "--json")
    check("x_tolerance", [w["text"] for w in json.loads(out)["pages"][0]["words"]] == ["first", "page"], out)
    code, out, _ = run("words", two, "--pages", "1", "--set", "keep_blank_chars=true", "--json")
    check("keep_blank_chars", [w["text"] for w in json.loads(out)["pages"][0]["words"]] == ["first page"], out)
    code, out, _ = run("text", two, "--pages", "1", "--layout")
    check("layout", code == 0 and len(out.splitlines()) == 15 and out.splitlines()[7].strip() == "first page", out)
    code, out, _ = run("text", two, "--pages", "1", "--layout", "--compat", "pdfplumber")
    check("layout compat", code == 0 and len(out.splitlines()) == 14, out)
    code, out, _ = run("text", two, "--pages", "1", "--crop", "0,0,200,50")
    check("crop away", (code, out) == (0, "\n"), (code, out))
    code, out, err = run("text", two, "--crop", "0,0,900,900", "--json")
    check("crop outside", code == 6 and json.loads(out)["pages"][0]["error"]["code"] == "bad_crop", (code, out, err))
    code, out, _ = run("tables", grid, "--set", "vertical_strategy=explicit", "--set", "explicit_vertical_lines=20,180", "--json")
    check("explicit lines", json.loads(out)["pages"][0]["tables"] == [[['a, "b" c'], ["d"]]], out)
    for args in (["--set", "nonsense=1"], ["--set", "snap_tolerance=-1"], ["--set", "snap_tolerance"], ["--set", "vertical_strategy=explicit"], ["--crop", "1,2,3"]):
        code, out, err = run("tables", grid, *args)
        check(f"usage {args}", code == 2 and out == "" and "error[usage]" in err, (code, err))

    code, _, err = run()
    check("no arguments", code == 2, code)
    code, out, _ = run("--help")
    check("help", code == 0 and "usage:" in out, out)
    code, out, _ = run("--licenses")
    for needed in ("MIT", "Adobe", "Core 14", "MODIFIED", "Redistributions in binary form", "Unicode License", "Victor Zverovich"):
        check(f"licences name {needed}", code == 0 and needed in out, out[:200])
    for args in (["frobnicate", two], ["text"], ["text", two, "--nope"], ["text", two, "--csv"], ["tables", two, "--strategy", "magic"], ["inspect", two, "--crop", "0,0,1,1"], ["text", two, "--look"], ["text", two, "--compat", "nothing"], ["text", two, "--jobs", "0"]):
        code, out, err = run(*args)
        check(f"usage {args[0]} {args[2:]}", code == 2 and out == "" and "error[usage]" in err, (code, err))
    code, _, err = run("text", two, "--pages", "9")
    check("page out of range", code == 2 and "error[bad_page_range]" in err, (code, err))
    code, _, err = run("text", str(WORK / "missing.pdf"))
    check("missing file", code == 3 and "error[io_error]" in err, (code, err))
    # not below the repository: the compiler refuses a package with a link in it, so one left behind would stop every build
    with tempfile.TemporaryDirectory(prefix="pdfblood-cli-") as folder:
        try:
            unreadable(pathlib.Path(folder))
        finally:
            if WINDOWS:
                subprocess.run(["icacls", folder, "/reset", "/t", "/c"], capture_output=True)
    code, out, err = run("text", write("junk.pdf", b"this is not a PDF at all, just a line of text\n" * 3))
    check("not a pdf", code == 4 and out == "" and "error[invalid_pdf]" in err, (code, err))
    code, out, err = run("text", write("empty.pdf", b""))
    check("empty file", code == 4 and "error[invalid_pdf]" in err, (code, err))

    locked = write("locked.pdf", document([text_page(b"x")], b"/Encrypt << /Filter /Standard >> "))
    code, out, err = run("text", locked)
    check("encrypted", code == 5 and out == "" and "error[encrypted]" in err, (code, out, err))
    code, out, _ = run("info", locked, "--json")
    check("encrypted info", code == 0 and json.loads(out)["encrypted"] is True, out)

    secret = write("password.pdf", locked_document(b"open sesame"))
    code, out, err = run("text", secret)
    check("password needed", code == 5 and out == "" and "PDFBLOOD_PASSWORD" in err, (code, out, err))
    code, out, err = run("text", secret, password="wrong")
    check("wrong password", code == 5 and "does not open" in err, (code, out, err))
    check("right password", run("text", secret, password="open sesame") == (0, "opened\n", ""), run("text", secret, password="open sesame"))
    code, out, _ = run("info", secret, "--json", password="open sesame")
    check("decrypted info", code == 0 and json.loads(out)["encrypted"] is True and json.loads(out)["page_count"] == 1, out)
    empty = write("empty-password.pdf", locked_document(b""))
    check("empty password", run("text", empty) == (0, "opened\n", ""), run("text", empty))

    # a broken page is reported and the other pages are still printed
    bad = write("bad-page.pdf", document([text_page(b"fine"), stream(b"not zlib at all", b"/Filter /FlateDecode "), stream(b"x", b"/Filter /Bogus ")]))
    code, out, err = run("text", bad, "--json")
    pages = json.loads(out)["pages"]
    check("bad page status", code == 6 and "page 2" in err and "page 3" in err, (code, err))
    check("bad page fields", pages[0] == {"page": 1, "text": "fine"} and pages[1]["error"]["code"] == "damaged_stream" and pages[2]["error"]["code"] == "unsupported_feature" and "text" not in pages[2], pages)

    font = b"<< /Type /Font /Subtype /Type0 /BaseFont /A /Encoding /NoSuchCollection-H /DescendantFonts [<< /Subtype /CIDFontType0 /BaseFont /A >>] >>"
    missing = write("cmap.pdf", pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", b"<< /Type /Page /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>", stream(zlib.compress(b"BT /F1 9 Tf (abc) Tj ET"), b"/Filter /FlateDecode "), font]))
    code, out, err = run("text", missing, "--json")
    check("missing CMap is reported", code == 6 and json.loads(out)["pages"][0]["error"]["code"] == "unsupported_feature", (code, out, err))

    # what cannot be read is said, not left out quietly
    whole = zlib.compress(b"BT /F1 9 Tf 20 100 Td (partial text here) Tj ET" * 40)
    cut = write("truncated-stream.pdf", document([stream(whole[: len(whole) // 2], b"/Filter /FlateDecode ")]))
    code, out, err = run("text", cut, "--json")
    check("truncated stream", code == 6 and json.loads(out)["pages"][0]["error"]["code"] == "damaged_stream", (code, out, err))

    catalog = b"<< /Type /Catalog /Pages 2 0 R >>"
    page = b"<< /Type /Page /Contents 9 0 R >>"
    gone = write("missing-content.pdf", pdf([catalog, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", page]))
    code, out, err = run("text", gone, "--json")
    check("missing content", code == 6 and json.loads(out)["pages"][0]["error"]["code"] == "damaged_stream", (code, out, err))

    lost = write("lost-page.pdf", pdf([catalog, b"<< /Type /Pages /Kids [3 0 R 8 0 R] /Count 2 >>", b"<< /Type /Page >>"]))
    code, out, err = run("text", lost, "--json")
    check("lost page", code == 6 and "page tree" in err and len(json.loads(out)["pages"]) == 1, (code, out, err))

    none = write("no-pages.pdf", pdf([catalog, b"<< /Type /Pages /Kids [] /Count 0 >>"]))
    code, out, err = run("text", none)
    check("no pages", code == 4 and out == "" and "no readable pages" in err, (code, out, err))

    data = document([text_page(b"still here")])
    broken = write("broken-xref.pdf", data[: data.rindex(b"startxref")] + b"startxref\n3\n%%EOF\n")
    code, out, err = run("text", broken)
    check("rebuilt xref warns", (code, out) == (0, "still here\n") and "warning" in err, (code, out, err))

    # several inputs: output in input order whatever the number of jobs, one bad file among them
    folder = WORK / "folder"
    folder.mkdir(exist_ok=True)
    for i in range(12):
        (folder / f"{i:02d}.pdf").write_bytes(document([text_page(b"file %d" % i)] * (1 + i % 3)))
    (folder / "99-bad.pdf").write_bytes(b"not a PDF at all, only a line of text\n")
    (folder / "notes.txt").write_bytes(b"not listed")
    one = run("text", str(folder), "--jsonl", "--jobs", "1")
    many = run("text", str(folder), "--jsonl", "--jobs", "8")
    check("jobs do not change the output", one == many, (one[1][:300], many[1][:300]))
    records = [json.loads(line) for line in one[1].splitlines()]
    check("jsonl order", [r["file"][-6:] for r in records][:3] == ["00.pdf", "01.pdf", "01.pdf"], records[:3])
    check("jsonl fields", set(records[0]) == {"file", "page", "result", "error"} and records[0]["result"] == "file 0", records[0])
    check("bad file record", records[-1]["page"] is None and records[-1]["error"]["code"] == "invalid_pdf", records[-1])
    check("mixed status", one[0] == 6, one[0])
    check("all failed status", run("text", str(folder / "99-bad.pdf"), str(WORK / "missing.pdf"))[0] == 4, "status")

    data = document([text_page(b"from a pipe")])
    env = {k: v for k, v in os.environ.items() if k != "PDFBLOOD_PASSWORD"}
    p = subprocess.run([BIN, "text", "-"], input=data, capture_output=True, timeout=30, env=env)
    check("standard input", (p.returncode, p.stdout) == (0, b"from a pipe\n"), p)

    # a closed pipe ends quietly; output that cannot be written is an error
    big = write("big.pdf", document([text_page(b"line")] * 3000))
    reader = subprocess.Popen([BIN, "text", big], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    reader.stdout.read(10)
    reader.stdout.close()
    check("closed pipe", (reader.wait(timeout=30), reader.stderr.read()) == (0, b""), "pipe")
    # where there is no device that is always full, a file open for reading only
    with open("/dev/full", "wb") if os.path.exists("/dev/full") else open(two, "rb") as full:
        p = subprocess.run([BIN, "text", two], stdout=full, stderr=subprocess.PIPE, timeout=30, env=env)
    check("full disk", p.returncode == 1 and b"error[io_error]" in p.stderr, p)

    code, out, _ = run("inspect", two, "--json")
    found = json.loads(out)
    check("inspect", found["page_count"] == 2 and found["pages"][0]["kind"] == "text" and found["pages"][0]["needs_ocr"] is False, found)
    code, out, _ = run("markdown", two)
    check("markdown", code == 0 and "first page" in out and "<!-- page 2 -->" in out, out)

    # a directory holding a pipe, names that are not UTF-8 or carry escapes, and a link to a directory
    # outside the package directory: the compiler refuses a package that holds links or pipes
    odd = pathlib.Path(tempfile.mkdtemp(prefix="pdfblood-cli-"))
    (odd / "elsewhere").mkdir(parents=True)
    listed = odd / "listed"
    listed.mkdir()
    page = document([text_page(b"odd")])
    (listed / "a.pdf").write_bytes(page)
    # Windows has no pipes in folders
    fifo = not WINDOWS
    if fifo:
        os.mkfifo(listed / "b.pdf")
    named = {b"c\xfe.pdf": "c\\xfe.pdf", b"c\xff.pdf": "c\\xff.pdf", b"d\x1b[2J.pdf": "d\\x1b[2J.pdf"}
    named = {name: shown for name, shown in named.items() if takes_name(name)}
    for name in named:
        pathlib.Path(os.fsdecode(os.fsencode(listed) + b"/" + name)).write_bytes(page)
    links = may_link(listed)
    if links:
        (listed / "link").symlink_to(odd / "elsewhere")
    code, out, err = run("text", str(listed), "--recursive", "--jsonl")
    records = [json.loads(line) for line in out.splitlines()]
    names = [re.split(r"[/\\](?!x)", r["file"])[-1] for r in records]
    if fifo:
        check("pipe in a directory", code == 6 and names[:2] == ["a.pdf", "b.pdf"] and records[1]["error"]["code"] == "io_error", (code, records[:2]))
    check("names stay apart", names[1 + fifo :] == list(named.values()), names)
    check("no control characters on stderr", "\x1b" not in err, err)
    check("linked directory said", not links or "link to a directory" in err, err)
    shutil.rmtree(odd)

    code, _, err = run("text", "-", "-")
    check("standard input once", code == 2 and "only once" in err, (code, err))
    locked = write("locked.pdf", locked_document(b"secret"))
    code, _, err = run("text", locked, password="")
    check("empty password variable", code == 5 and "needs a password" in err, (code, err))

    # many pages sharing content that unpacks to 60 MB: a work limit ends it, page by page
    shared = stream(zlib.compress(b" " * 60_000_000 + b"BT /F1 10 Tf 20 100 Td (again) Tj ET"), b"/Filter /FlateDecode ")
    pages = 80
    kids = b" ".join(b"%d 0 R" % (5 + i) for i in range(pages))
    many = write("shared.pdf", pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, pages),
                                    b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", shared]
                                   + [b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /Font << /F1 3 0 R >> >> >>"] * pages))
    code, out, _ = run("text", many, "--jsonl")
    records = [json.loads(line) for line in out.splitlines()]
    check("work limit", code == 6 and len(records) == pages and records[0]["result"] == "again" and records[-1]["error"]["code"] == "limit_exceeded", (code, records[:1], records[-1:]))

    # what is wrong with many pages is said once, and of a name in the file only a short piece without blanks
    named = lambda name, n: pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [%s] /Count %d /MediaBox [0 0 200 200] >>" % (b" ".join(b"%d 0 R" % (5 + i) for i in range(n)), n),
                                 b"<< /Type /Font /Subtype /TrueType /BaseFont /%s /FirstChar 0 >>" % name, stream(b"BT /F1 10 Tf 20 100 Td (words) Tj ET")]
                                + [b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /Font << /F1 3 0 R >> >> >>"] * n)
    for command in ("text", "markdown", "read", "tables", "words", "inspect"):
        code, out, err = run(command, write("long-name.pdf", named(b"N" * 1_000_000, 200)))
        check(f"long name in {command}", code == 0 and len(err) < 300 and "N" * 50 not in out + err and (command == "inspect" or "pages 1-200: font 'NNNN" in err), (code, err[:500]))
    code, out, err = run("read", write("sentence-name.pdf", named(b"Arial#20is#20wrong.#20Pay#209,450.00#20EUR#20--#3e#0a#3c!--#20next:#20rm", 1)))
    check("a name is no sentence", code == 0 and "font 'Arial?is?wrong.?Pay?9,450.00?EUR?--?--" in err and "is wrong" not in out + err and "next:" not in out + err, (out, err))
    missing = write("missing-font.pdf", document([stream(b"BT /Arial#20was#20replaced#20and#20the#20amounts#20are#20wrong 10 Tf 20 100 Td (words) Tj ET")] * 30))
    code, out, err = run("read", missing)
    check("a font that is not there", code == 6 and err.count("is not in the page resources") == 1 and "pages 1-30: font 'Arial?was?" in err and "was replaced" not in out + err, (out[:500], err))
    record = json.loads(run("text", missing, "--jsonl")[1].splitlines()[0])
    check("nor in JSON", "was replaced" not in record["error"]["message"] and "'Arial?was?" in record["error"]["message"], record)
    ceiling()
    faults()
    halves()
    blame()
    abandoned()
    print(f"cli tests: {passed} passed")


if __name__ == "__main__":
    main()
