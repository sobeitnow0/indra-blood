"""What is particular to Windows: names of files, patterns, devices, files that others hold, the console and its shells.

Run it on Windows, as a user without rights of an administrator: python -X utf8 tools/windows_test.py
"""

import base64
import ctypes
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cli_test
from cli_test import check, document, text_page
from pdf_reader import Pdf
from processes import BIN, end, interrupt, kernel32, measured, processes, second_process

ONE = document([text_page(b"the text of one page")])
CLEAN = {k: v for k, v in os.environ.items() if not k.startswith("PDFBLOOD_")}


def call(args: list[str], cwd: pathlib.Path, seconds: float = 30, **more) -> tuple[int, str, str]:
    p = subprocess.run([BIN, *args], capture_output=True, timeout=seconds, cwd=cwd, env=CLEAN, **more)
    return p.returncode, p.stdout.decode(), p.stderr.decode()


def long(path: pathlib.Path) -> str:
    """A path as Python has to say it when it is longer than 260 characters."""
    return "\\\\?\\" + str(path)


def spellings(home: pathlib.Path) -> None:
    """Every way to say where a file is gives the same text, and the name comes back as it was given."""
    folder = home / "two words" / "\u00e9t\u00e9 \u6f22\u5b57 \U0001f4c4"
    folder.mkdir(parents=True)
    file = folder / "a file.pdf"
    file.write_bytes(ONE)
    whole = str(file)
    ways = [whole, whole.replace("\\", "/"), long(file), "\\\\.\\" + whole, whole[2:], ".\\a file.pdf", "a file.pdf", "..\\" + folder.name + "\\a file.pdf", "./a file.pdf", whole[:2] + "a file.pdf", "A FILE.PDF",
            whole[0].lower() + whole[1:]]
    for way in ways:
        code, out, err = call(["text", "--jsonl", way], folder)
        check(f"path {way!r}", code == 0 and [(r["file"], r["result"]) for r in map(json.loads, out.splitlines())] == [(way, "the text of one page")] and err == "", (code, out, err))
    share = f"\\\\localhost\\{whole[0]}$" + whole[2:]
    if os.path.exists(share):
        check("a share", call(["text", share], home)[:2] == (0, "the text of one page\n"), call(["text", share], home))
    else:
        print("NOT TRIED: a path on a share, which this user may not open")
    code, out, _ = call(["text", "--jsonl", "--recursive", str(home / "two words")], home)
    check("names in folders", [json.loads(line)["file"] for line in out.splitlines()] == [whole], out)
    code, out, _ = call(["text", "--jsonl", "--recursive", str(home / "two words").replace("\\", "/")], home)
    check("names keep the sign that was given", [json.loads(line)["file"] for line in out.splitlines()] == [whole.replace("\\", "/")], out)
    for way, why in (("nowhere.pdf", 'no such file "nowhere.pdf" in this folder'), ("x\\nowhere.pdf", 'no such file "x\\nowhere.pdf"'), ("Q:\\nowhere.pdf", 'no such file "Q:\\nowhere.pdf"')):
        check(f"not there {way}", call(["text", way], home) == (3, "", f"pdfblood: error[io_error]: {why}\n"), call(["text", way], home))


def depths(home: pathlib.Path) -> None:
    """Paths longer than 260 characters, from the root of the disk, from here and found in folders."""
    top = home / "deep"
    folder = top
    while len(str(folder)) < 700:
        folder = folder / ("d" * 60)
    os.makedirs(long(folder))
    pathlib.Path(long(folder / "a.pdf")).write_bytes(ONE)
    inner = str((folder / "a.pdf").relative_to(home))
    for way in (str(folder / "a.pdf"), inner, ".\\" + inner, "deep\\..\\" + inner, inner.replace("\\", "/"), long(folder / "a.pdf")):
        check(f"long path {way[:20]}", call(["text", way], home) == (0, "the text of one page\n", ""), call(["text", way], home))
    for way in (str(top), "deep", ".\\deep"):
        code, out, err = call(["text", "--jsonl", "--recursive", way], home)
        check(f"long paths in {way[:20]}", code == 0 and len(out.splitlines()) == 1 and json.loads(out)["file"].endswith("d\\a.pdf"), (code, out, err))
    code, out, _ = call(["text", "deep" + "\\*" * (inner.count("\\") - 1) + "\\*.pdf"], home)
    check("long paths by a pattern", (code, out) == (0, "the text of one page\n"), (code, out))
    # one that is short itself, in a folder that is not
    near = home / "n"
    while len(str(near)) < 200:
        near = near / ("n" * 20)
    os.makedirs(near)
    leaf = "m" * 80 + ".pdf"
    pathlib.Path(long(near / leaf)).write_bytes(ONE)
    check("short name in a long folder", call(["text", leaf], near) == (0, "the text of one page\n", ""), call(["text", leaf], near))


def patterns(home: pathlib.Path) -> None:
    """`cmd` and PowerShell leave patterns to the program."""
    folder = home / "patterns"
    for name in ("b.pdf", "A.PDF", "\u00c9t\u00e9.pdf", "c.pdfx", "notes.txt", "sub1/x.pdf", "sub2/x.pdf", "sub2/y.pdf", "[1].pdf", "in/ab1.pdf", "in/s/-", "in/s/x.pdf"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(ONE)

    def names(*args: str) -> list[str]:
        return [json.loads(line)["file"] for line in call(["text", "--jsonl", *args], folder)[1].splitlines()]

    for args, wanted in ((["*.pdf"], ["A.PDF", "[1].pdf", "b.pdf", "\u00c9t\u00e9.pdf"]), (["?.pdf"], ["A.PDF", "b.pdf"]), (["\u00e9*"], ["\u00c9t\u00e9.pdf"]), ([".\\*.pdfx"], [".\\c.pdfx"]), (["sub*\\x.pdf"], ["sub1\\x.pdf", "sub2\\x.pdf"]),
                         (["*/*.pdf"], ["in/ab1.pdf", "sub1/x.pdf", "sub2/x.pdf", "sub2/y.pdf"]), (["sub2\\*", "b.pdf"], ["sub2\\x.pdf", "sub2\\y.pdf", "b.pdf"]), (["sub?"], ["sub1\\x.pdf", "sub2\\x.pdf", "sub2\\y.pdf"]), (["[1].pdf"], ["[1].pdf"]),
                         ([long(folder) + "\\b*"], [long(folder) + "\\b.pdf"]), (["in\\ab?.pdf"], ["in\\ab1.pdf"]), (["in\\?\\x.pdf"], ["in\\s\\x.pdf"]), (["su?2\\x.pdf"], ["sub2\\x.pdf"])):
        check(f"pattern {args}", names(*args) == wanted, names(*args))
    # `?` as the third character, and a file whose name would mean standard input
    check("third character", call(["text", "ab?.pdf"], folder / "in")[:2] == (0, "the text of one page\n"), call(["text", "ab?.pdf"], folder / "in"))
    code, out, _ = call(["text", "--jsonl", "*"], folder / "in" / "s", 10)
    check("a file named -", code == 0 and [json.loads(line)["file"] for line in out.splitlines()] == [".\\-", "x.pdf"], (code, out))
    # one name is as good as that name itself: nothing says which file it is
    check("one name", call(["text", "b*"], folder) == (0, "the text of one page\n", ""), call(["text", "b*"], folder))
    check("no name", call(["text", "z*.pdf"], folder) == (3, "", 'pdfblood: error[io_error]: no file has a name like "z*.pdf"\n'), call(["text", "z*.pdf"], folder))
    check("read one name", call(["read", "b*"], folder)[0] == 0, call(["read", "b*"], folder))
    code, out, err = call(["read", "*.pdf"], folder)
    check("read several names", (code, out) == (2, "") and "takes one file" in err and 'next: pdfblood inspect "*.pdf"' in err, (code, out, err))


def devices(home: pathlib.Path) -> None:
    """The names that Windows keeps for devices do not make the program wait."""
    for name in ("CON", "con", "NUL", "nul.pdf", "AUX", "PRN", "COM1", "LPT1", "CONIN$", "\\\\.\\NUL", str(home / "CON"), str(home / "con.pdf")):
        r, w = os.pipe()
        try:
            code, out, err = call(["text", name], home, 10, stdin=r)
        finally:
            os.close(r)
            os.close(w)
        check(f"device {name}", code == 3 and out == "" and "error[io_error]" in err, (code, out, err))


def held(home: pathlib.Path) -> None:
    """Files that other programs have open."""
    file = home / "held.pdf"
    file.write_bytes(ONE)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    for share, wanted in ((0, 3), (1, 0), (7, 0)):
        handle = kernel32.CreateFileW(str(file), ctypes.c_uint32(0xC0000000), share, None, 3, 0, None)
        code, out, err = call(["text", "held.pdf"], home)
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        check(f"open elsewhere, shared {share}", code == wanted and ("another program keeps it open" in err) == (wanted == 3), (code, out, err))
    # while it is read, others may do what they like with it
    big = home / "big.pdf"
    big.write_bytes(document([text_page(b"line")] * 20_000))
    p = subprocess.Popen([BIN, "text", str(big)], stdout=subprocess.PIPE, env=CLEAN)
    p.stdout.read(10)
    big.rename(home / "moved.pdf")
    p.stdout.read()
    check("renamed while it is read", p.wait(30) == 0, p.returncode)


def streams(home: pathlib.Path) -> None:
    """Nothing is added to what goes in and out, and nobody is left waiting."""
    file = home / "two pages.pdf"
    # a control-Z ends a text file for some programs
    file.write_bytes(document([text_page(b"one"), text_page(b"two")]) + b"\r\n%\x1a\r\n")
    for command in (["text"], ["words", "--jsonl"], ["markdown"], ["read"], ["tables", "--csv"], ["inspect"]):
        p = subprocess.run([BIN, *command, str(file)], capture_output=True, env=CLEAN, timeout=30)
        check(f"line ends of {command}", p.returncode == 0 and b"\r" not in p.stdout + p.stderr, p)
        with file.open("rb") as f:
            q = subprocess.run([BIN, *command, "-"], stdin=f, capture_output=True, env=CLEAN, timeout=30)
        check(f"standard input of {command}", q.returncode == 0 and (command[0] != "text" or q.stdout == p.stdout), q)
    check("line ends of errors", b"\r" not in subprocess.run([BIN, "read"], capture_output=True, env=CLEAN).stderr, "stderr")
    check("almost no environment", subprocess.run([BIN, "text", str(file)], capture_output=True, env={}, timeout=30).stdout == b"one\n\x0ctwo\n", "environment")
    # these are words between two processes of ours, and nobody else's
    for words in ([":reader", "4", "8"], [":reader", "0", "0"], [":reader", "99999999999", "x"], [":reader"]):
        code, out, err = call(words, home, 10)
        check(f"not a reader {words}", code == 2 and "error[usage]" in err, (code, out, err))

    slow = home / "slow.pdf"
    slow.write_bytes(document([text_page(b"line")] * 60_000))
    for closed in (False, True):
        p = subprocess.Popen([BIN, "chars", "--jsonl", str(slow)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=CLEAN, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        second = second_process(p.pid, 0.02)
        if closed:
            p.stdout.close()
        else:
            p.send_signal(signal.CTRL_BREAK_EVENT)
        code = p.wait(20)
        check(f"ended by the reader or the keyboard, {closed}", second is not None and code == (0 if closed else 0xC000013A) and p.stderr.read() == b"", code)
        time.sleep(0.2)
        check("and nothing is left", second not in processes(), second)


def apart(home: pathlib.Path) -> None:
    """Started by a program that has no console, as services and editors do: what goes in and out is still theirs."""
    file = home / "apart.pdf"
    file.write_bytes(ONE)
    for flags in (0x8, subprocess.CREATE_NO_WINDOW):
        for args, given in ((["text", "-"], ONE), (["text", str(file)], b""), (["read", str(file)], b""), (["read", "-"], ONE)):
            p = subprocess.run([BIN, *args], input=given, capture_output=True, env=CLEAN, timeout=20, creationflags=flags)
            check(f"without a console {flags} {args[0]} {args[1][-1]}", p.returncode == 0 and b"the text of one page" in p.stdout, p)


def many(home: pathlib.Path) -> None:
    """The list of the files goes from one process to the other whole, also when it is longer than 16 MB."""
    folder = home / "many"
    while len(str(folder)) < 1000:
        folder = folder / ("m" * 200)
    os.makedirs(long(folder))
    count = 9000
    for i in range(count):
        pathlib.Path(long(folder / f"{i:05d}.pdf")).touch()
    code, out, err = call(["info", "--jsonl", "--recursive", str(home / "many")], home, 120)
    lines = out.splitlines()
    check("a long list", code == 4 and len(lines) == count and json.loads(lines[-1])["file"].endswith(f"{count - 1:05d}.pdf") and "internal_error" not in out + err, (code, len(lines), err[:300]))


def left(folder: pathlib.Path) -> list[str]:
    return [f for f in os.listdir(long(folder)) if f.startswith(".pdfblood")]


def writing(home: pathlib.Path) -> None:
    """New files: names that Windows refuses, long paths, files that others have open, and several runs at a time."""
    folder = home / "writing"
    folder.mkdir()
    (folder / "in.pdf").write_bytes(document([text_page(b"one"), text_page(b"two")]))
    turn = ["rotate", "in.pdf", "--by", "90", "-o"]

    for name in ("ab:c.pdf", "a?.pdf", "a*.pdf", "a|b.pdf", 'a"b.pdf', "<a>.pdf", "dot.pdf.", "blank ", "CON", "con.pdf", "Aux.pdf", "COM1.pdf", "lpt9", "com\u00b2.pdf", "con .pdf", "nul.pdf", "sub\\prn.txt"):
        code, _, err = call([*turn, name], folder, 10)
        check(f"refused name {name!r}", code == 2 and "on Windows" in err and "\n" in err, (code, err))
        for command in (["split", "in.pdf", "-o", name], ["images", "in.pdf", "-o", name]):
            code, _, err = call(command, folder, 10)
            check(f"refused folder {name!r} {command[0]}", code == 2 and "on Windows" in err, (code, err))
    check("NUL takes everything", call([*turn, "NUL"], folder, 10)[0] == 0, call([*turn, "NUL"], folder, 10))
    check("nothing was made", os.listdir(folder) == ["in.pdf"], os.listdir(folder))
    code, _, err = call([*turn, "IN.PDF", "--force"], folder)
    check("the input by another case", code == 2 and "also an input" in err, (code, err))

    # places for new files
    for place in ("com0.pdf", " con.pdf", "out.pdf", ".\\o2.pdf", "./o3.pdf", str(folder / "o4.pdf"), long(folder / "o5.pdf"), f"{str(folder)[:2]}o6.pdf", "two words \u00e9 \u6f22.pdf"):
        code, out, err = call([*turn, place], folder)
        check(f"output {place!r}", code == 0 and out.startswith(place + ": 2 pages") and err == "", (code, out, err))
    check("all of them are there", len([f for f in os.listdir(folder) if f.endswith(".pdf")]) == 10, os.listdir(folder))
    deep = folder
    while len(str(deep)) < 400:
        deep = deep / ("w" * 60)
    os.makedirs(long(deep))
    inner = str(deep.relative_to(folder))
    for place in (str(deep / "a.pdf"), inner + "\\b.pdf", inner.replace("\\", "/") + "/c.pdf"):
        check("output with a long path", call([*turn, place], folder)[0] == 0, call([*turn, place], folder))
    check("a new folder with a long path", call(["split", "in.pdf", "-o", inner + "\\parts"], folder)[0] == 0 and sorted(os.listdir(long(deep / "parts"))) == ["in-1.pdf", "in-2.pdf"], os.listdir(long(deep)))
    check("they are whole", all(len(Pdf(pathlib.Path(long(deep / f)).read_bytes()).pages) == n for f, n in (("a.pdf", 2), ("b.pdf", 2), ("c.pdf", 2), ("parts/in-1.pdf".replace("/", "\\"), 1))) and not left(deep), os.listdir(long(deep)))
    code, out, err = call(["merge", "in.pdf", inner + "\\?.pdf", "-o", "all.pdf"], folder)
    check("merge takes a pattern", code == 0 and "8 pages" in out, (code, out, err))
    code, _, err = call(["split", "o?.pdf", "-o", "x"], folder)
    check("split takes no pattern for several", code == 2 and "several have a name like this" in err, (code, err))

    # a junction is a link to a folder that anybody may make
    (folder / "other").mkdir()
    (folder / "other" / "mine.txt").write_text("mine")
    grey = cli_test.stream(bytes(range(64)), b"/Type /XObject /Subtype /Image /Width 8 /Height 8 /BitsPerComponent 8 /ColorSpace /DeviceGray ")
    (folder / "picture.pdf").write_bytes(cli_test.pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 9 9] >>", b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /XObject << /I 5 0 R >> >> >>", cli_test.stream(b"9 0 0 9 0 0 cm /I Do"), grey]))
    (folder / "pictures").mkdir()
    for name in ("pictures\\p001-01.png", "to-other", "out-link.pdf"):
        subprocess.run(["cmd", "/c", "mklink", "/J", name, "other"], cwd=folder, check=True, capture_output=True)
    # over ssh Windows lets no program go through one that an ordinary user has made
    try:
        followed = os.listdir(folder / "to-other") == ["mine.txt"]
    except OSError:
        followed = False
        print("NOT TRIED: to go through a junction, which Windows does not allow in this session")
    for more in ([], ["--force"]):
        code, _, err = call(["images", "picture.pdf", "-o", "pictures", *more], folder)
        check(f"a junction with the name of a picture {more}", code in (0, 1) and (code == 1 or more == ["--force"]) and os.listdir(folder / "other") == ["mine.txt"] and not left(folder / "pictures"), (code, err, os.listdir(folder / "other")))
        print(f"junction in the place of a picture {more}: status {code}, {err.strip()[:100]}")
        code, _, err = call([*turn, "out-link.pdf", *more], folder)
        check(f"a junction with the name of the output {more}", (code == 2 and "is a directory" in err or not followed) and code != 0 and os.listdir(folder / "other") == ["mine.txt"], (code, err))
    code, _, err = call(["images", "picture.pdf", "-o", "to-other"], folder)
    check("pictures into a folder through a junction", not followed or code == 0 and sorted(os.listdir(folder / "other")) == ["mine.txt", "p001-01.png"], (code, err))
    for name in ("to-other", "out-link.pdf"):
        os.rmdir(folder / name)
    if os.path.isjunction(folder / "pictures" / "p001-01.png"):
        os.rmdir(folder / "pictures" / "p001-01.png")

    # a file that another program has open
    kernel32.CreateFileW.restype = ctypes.c_void_p
    for share, may in ((0, False), (1, False), (3, False), (7, True)):
        (folder / "held.pdf").write_bytes(b"mine")
        handle = kernel32.CreateFileW(str(folder / "held.pdf"), ctypes.c_uint32(0x80000000), share, None, 3, 0, None)
        code, _, err = call([*turn, "held.pdf", "--force"], folder)
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        now = (folder / "held.pdf").read_bytes()
        check(f"output open elsewhere, shared {share}", (code == 0 and now[:5] == b"%PDF-") if may else (code == 1 and "another program has it open" in err and now == b"mine"), (code, err, now[:10]))
        check("and nothing is left over", not left(folder), left(folder))
    os.chmod(folder / "held.pdf", 0o444)
    code, _, err = call([*turn, "held.pdf", "--force"], folder)
    check("a file for reading only", (code == 0) == (len((folder / "held.pdf").read_bytes()) > 4) and code in (0, 1) and not left(folder), (code, err))
    os.chmod(folder / "held.pdf", 0o666)

    # several at once: without --force one of them makes the file, with it all do, or say why not
    for more in ([], ["--force"]):
        runs = [subprocess.Popen([BIN, *turn, "same.pdf", *more], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=CLEAN) for _ in range(12)]
        ended = [(p.communicate(timeout=60)[1].decode(), p.returncode) for p in runs]
        good = [code for _, code in ended].count(0)
        check(f"twelve at once {more}", good == 1 if not more else good >= 1, ended)
        check(f"and what the others say {more}", all(code == 0 or (code == 1 and ("exists" in err or "another program" in err)) for err, code in ended), ended)
        check(f"one whole file {more}", len(Pdf((folder / "same.pdf").read_bytes()).pages) == 2 and not left(folder), left(folder))
        print(f"twelve runs onto one file {more}: {good} wrote it")

    # whoever is ended, and however, the half-made file goes
    heavy = cli_test.stream(os.urandom(30_000_000).replace(b"endstream", b""), b"/Type /XObject /Subtype /Image /Width 1 /Height 1 /BitsPerComponent 8 /ColorSpace /DeviceGray ")
    (folder / "heavy.pdf").write_bytes(cli_test.pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 9 9] >>", b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /XObject << /I 5 0 R >> >> >>", cli_test.stream(b"/I Do"), heavy]))
    seen = 0
    for who in ("first", "second", "second by a fault", "keyboard"):
        for _ in range(4):
            p = subprocess.Popen([BIN, "merge", *["heavy.pdf"] * 12, "-o", "ended.pdf", "--force"], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=CLEAN, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            until = time.time() + 10
            while not left(folder) and p.poll() is None and time.time() < until:
                time.sleep(0.001)
            second = second_process(p.pid, 0)
            if left(folder) and second:
                seen += 1
                interrupt(p) if who == "keyboard" else end(p.pid if who == "first" else second, by_fault="fault" in who)
            err = p.communicate(timeout=30)[1].decode()
            until = time.time() + 3
            while (left(folder) or second in processes()) and time.time() < until:
                time.sleep(0.01)
            check(f"{who} ended: nothing is left", not left(folder) and second not in processes(), (left(folder), second))
            check(f"{who} ended: the status", p.returncode == 0 or ("internal_error" in err and p.returncode == 7 if who.startswith("second") else p.returncode in (1, 0xC000013A)), (p.returncode, err))
    # the window of its console is closed
    closed = 0
    for _ in range(4):
        p = subprocess.Popen([BIN, "merge", *["heavy.pdf"] * 12, "-o", "ended.pdf", "--force"], cwd=folder, env=CLEAN, creationflags=subprocess.CREATE_NEW_CONSOLE)
        while not left(folder) and p.poll() is None:
            time.sleep(0.001)
        # of the processes of a console the newest is told first; this one joins it to find the window
        kernel32.FreeConsole()
        window = ctypes.c_void_p(0)
        if kernel32.AttachConsole(p.pid):
            kernel32.GetConsoleWindow.restype = ctypes.c_void_p
            window = ctypes.c_void_p(kernel32.GetConsoleWindow())
            kernel32.FreeConsole()
        if window.value and left(folder):
            closed += bool(ctypes.windll.user32.PostMessageW(window, 0x10, 0, 0))
        p.wait(30)
        until = time.time() + 5
        while left(folder) and time.time() < until:
            time.sleep(0.01)
        check("the window closed: nothing is left", not left(folder), left(folder))
    print(f"windows closed while writing: {closed} of 4")
    print(f"ended while writing: {seen} of 16")
    check("some were ended while writing", seen >= 8, seen)


def memory(home: pathlib.Path) -> None:
    """The ceiling holds, counted by the system and with all that belongs to the program."""
    import zlib
    crowd = cli_test.stream(zlib.compress(b"BT /F1 2 Tf " + b"".join(b"1 0 0 1 %d %d Tm (%d) Tj " % (i * 7 % 200, i * 13 % 199, i % 97) for i in range(1_500_000)) + b"ET"), b"/Filter /FlateDecode ")
    file = home / "heavy.pdf"
    file.write_bytes(document([text_page(b"before"), crowd]))
    for most in (64, 128):
        with (home / "err").open("wb") as err:
            code, _, _, peak = measured([BIN, "text", "--max-memory", f"{most}M", str(file)], 60, subprocess.DEVNULL, err, CLEAN)
        said = (home / "err").read_text()
        print(f"--max-memory {most}M: {peak // 1024} MB at most")
        # the watch looks once in a tick of the system's clock, 16 ms; what is written in that time comes on top
        check(f"ceiling of {most} MB", code == 6 and f"more than {most} MB" in said and peak < (most + 64) * 1024, (code, peak, said))


NAMES = ["plain.pdf", "two words.pdf", "it's.pdf", "''.pdf", "'; mkdir PWNED; '.pdf", "$(mkdir PWNED).pdf", "`whoami`.pdf", "$HOME.pdf", "$env!USERNAME.pdf", "%USERNAME%.pdf", "%.pdf", "a;whoami;.pdf", "a&whoami&.pdf",
         "a&&mkdir PWNED&.pdf", "^&mkdir PWNED.pdf", "(mkdir PWNED).pdf", "@(mkdir PWNED).pdf", "@a.pdf", "a,b.pdf", "#.pdf", "~.pdf", "!!.pdf", "!PATH!.pdf", "-dash.pdf", "--help", "{mkdir PWNED}.pdf", "[a].pdf", "a=b.pdf", "caf\u00e9.pdf", "\u6f22\u5b57.pdf",
         "\u201c; mkdir PWNED; \u201d.pdf", "\u201e; mkdir PWNED.pdf", "\u2018; mkdir PWNED; \u2019.pdf", "\u200b.pdf", "a\u00a0b.pdf", "1.pdf", "+.pdf"]


def shells(home: pathlib.Path) -> None:
    """The commands that are offered work as they are in cmd, PowerShell and the bash of Git, and do nothing else."""
    programs = home / "bin"
    programs.mkdir()
    shutil.copy(BIN, programs / "pdfblood.exe")
    bash = pathlib.Path(os.environ.get("ProgramFiles", "C:\\Program Files")) / "Git" / "bin" / "bash.exe"
    # cmd reads the line as it stands, so it must not be quoted once more
    ways = {"cmd": lambda c: f'cmd.exe /d /s /c "{c}"', "powershell": lambda c: ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(c.encode("utf-16-le")).decode()]}
    if bash.exists():
        ways["bash"] = lambda c: [str(bash), "-c", c]
    else:
        print("NOT TRIED: the bash of Git, which is not here")
    environment = CLEAN | {"PATH": f"{programs};{os.environ['PATH']}"}
    pages = document([text_page(b"page %d of a file" % i + b" filler" * 30) for i in range(40)])
    ran, none = 0, []
    for name in NAMES:
        work = home / "work"
        work.mkdir()
        (work / name).write_bytes(pages)
        arg = ".\\" + name if name.startswith("-") else name
        code, out, err = call(["read", arg, "--max-bytes", "2000"], work)
        commands = re.findall("^<!-- next: (pdfblood read .*) -->$", out, re.M)
        code, _, err = call(["read", arg, "--pages", "99"], work)
        commands += re.findall("^next: (pdfblood read .*)$", err, re.M)
        (work / name).write_bytes(b"no PDF " * 20)
        tries = re.findall("^try: (dir .*)$", call(["read", arg], work)[2], re.M)
        (work / name).write_bytes(pages)
        risky = set(name) & set('"$%!`\u201c\u201d\u201e\u200b')
        check(f"a command, or none, for {name!r}", (len(commands) == 0 and not tries) if risky else (len(commands) >= 2 and len(tries) == 1), (commands, tries, out[-300:], err))
        if risky:
            none.append(name)
            check(f"and why {name!r}", "characters that are not safe" in out, out[-300:])
        for command in commands + tries:
            for shell, line in ways.items():
                p = subprocess.run(line(command), cwd=work, env=environment, capture_output=True, timeout=60)
                ran += 1
                check(f"{shell} runs {command!r}", p.returncode == 0 and (b"<!-- page " in p.stdout if command.startswith("pdfblood") else len(p.stdout) > 5), p)
                check(f"{shell} does nothing else with {command!r}", os.listdir(work) == [name], os.listdir(work))
        shutil.rmtree(work)
    # the folder of a file at the root of a disk is that root
    _, _, err = call(["read", f"{str(home)[:2]}\\nowhere.pdf"], home)
    command = re.findall("^try: (dir .*)$", err, re.M)[0]
    for shell, line in ways.items():
        p = subprocess.run(line(command), cwd=home, env=environment, capture_output=True, timeout=60)
        check(f"{shell} shows the root of the disk", p.returncode == 0 and b"Windows" in p.stdout, (command, p))
    # bash takes a word that starts with a slash for a path of its own
    (home / "find.pdf").write_bytes(document([text_page(b"a /slash and value here" + b" filler" * 40) for _ in range(60)]))
    for words, given in (("/slash", 0), ("value here", 1)):
        out = call(["read", "find.pdf", f"--find={words}", "--max-bytes", "2000"], home)[1]
        offered = [c for c in re.findall("^<!-- next: (.*) -->$", out, re.M) if "--find" in c]
        check(f"command to go on with {words!r}", len(offered) == given, (offered, out[-400:]))
        for command in offered:
            for shell, line in ways.items():
                p = subprocess.run(line(command), cwd=home, env=environment, capture_output=True, timeout=60)
                check(f"{shell} goes on with {words!r}", p.returncode == 0 and b"lines with matches" in p.stdout, p)
    check("no single quotes", "'" not in call(["read", "find.pdf"], home)[1] + call(["read"], home)[2], call(["read", "find.pdf"], home)[1][-500:])
    print(f"{ran} commands run in {', '.join(ways)}; no command for {len(none)} of {len(NAMES)} names")


def main() -> None:
    home = pathlib.Path(tempfile.mkdtemp(prefix="pdfblood-windows-")).resolve()
    parts = {"spellings": spellings, "depths": depths, "patterns": patterns, "devices": devices, "held": held, "streams": streams, "apart": apart, "many": many, "writing": writing, "memory": memory, "shells": shells}
    try:
        for name in sys.argv[1:] or parts:
            began = time.time()
            parts[name](home)
            print(f"{name}: {cli_test.passed} passed so far, {time.time() - began:.1f} s", flush=True)
    finally:
        shutil.rmtree(long(home), ignore_errors=True)


if __name__ == "__main__":
    main()
