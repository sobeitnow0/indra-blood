"""A small, strict PDF reader for the tests of what pdfblood writes. It believes the cross-reference data and fails on
anything odd, so that a wrong offset, a missing object or a stray byte does not go unnoticed."""

import re
import zlib

TOKEN = re.compile(rb"\s*(<<|>>|\[|\]|\(|<[0-9A-Fa-f]*>|/[^\s()<>\[\]{}/%]*|[-+.0-9]+|true|false|null|R\b|[a-z]+)")


# what ends a number, a name or a word: white space, a delimiter, or the end
END = re.compile(rb"[\s()<>\[\]{}/%]|$")


class Name(str):
    pass


class Ref(int):
    pass


class Parser:
    def __init__(self, data, at=0):
        self.data, self.at = data, at

    def token(self):
        m = TOKEN.match(self.data, self.at)
        assert m, f"no token at {self.at}: {self.data[self.at:self.at + 40]!r}"
        self.at = m.end()
        assert m[1][-1:] in b"<>[](" or END.match(self.data, self.at), f"two values run together at {self.at}: {self.data[m.start():self.at + 20]!r}"
        return m[1]

    def string(self):
        out, depth = bytearray(), 1
        while True:
            c = self.data[self.at]
            self.at += 1
            if c == 0x5C:
                e = self.data[self.at]
                self.at += 1
                assert e in b"()\\r", e
                out.append(13 if e == 0x72 else e)
                continue
            depth += (c == 0x28) - (c == 0x29)
            if depth == 0:
                return bytes(out)
            out.append(c)

    def value(self):
        t = self.token()
        if t == b"<<":
            out = {}
            while (k := self.token()) != b">>":
                assert k[:1] == b"/", k
                name = self.name(k)
                assert name not in out, f"{name} twice"
                out[name] = self.value()
                assert out[name] is not None, f"{name} is null"
            return out
        if t == b"[":
            out = []
            while True:
                m = re.compile(rb"\s*\]").match(self.data, self.at)
                if m:
                    self.at = m.end()
                    return out
                out.append(self.value())
        if t == b"(":
            return self.string()
        if t[:1] == b"<":
            return bytes.fromhex(t[1:-1].decode())
        if t[:1] == b"/":
            return self.name(t)
        if t in (b"true", b"false"):
            return t == b"true"
        if t == b"null":
            return None
        m = re.compile(rb" 0 R(?=[\s()<>\[\]{}/%]|$)").match(self.data, self.at)
        if t.isdigit() and m:
            self.at = m.end()
            return Ref(t)
        return float(t) if b"." in t else int(t)

    def name(self, t):
        return Name(re.sub(rb"#(..)", lambda m: bytes([int(m[1], 16)]), t[1:]).decode("latin1"))


class Stream(dict):
    raw = b""

    def data(self):
        filters = self.get("Filter")
        filters = [filters] if isinstance(filters, str) else filters or []
        out = self.raw
        for f in filters:
            assert f == "FlateDecode", f
            d = zlib.decompressobj()
            out = d.decompress(out)
            assert d.eof and not d.unused_data
        return out


class Pdf:
    def __init__(self, data):
        self.bytes, self.where, self.cache = data, {}, {}
        assert re.match(rb"%PDF-[12]\.\d\n%[\x80-\xff]{4}\n", data)
        end = re.search(rb"startxref\n(\d+)\n%%EOF\n\Z", data)
        assert end, data[-60:]
        at = int(end[1])
        if data[at:at + 5] == b"xref\n":
            self.trailer = self.table(at + 5)
        else:
            self.trailer = self.places(at)
        self.root = self[self.trailer["Root"]]
        self.pages = []
        self.walk(self.trailer and self.root["Pages"], None)

    def table(self, at):
        while m := re.compile(rb"(\d+) (\d+)\n").match(self.bytes, at):
            at = m.end()
            for i in range(int(m[2])):
                row = self.bytes[at:at + 20]
                assert re.fullmatch(rb"\d{10} \d{5} [nf] \n", row), row
                if row[17:18] == b"n":
                    self.where[int(m[1]) + i] = (1, int(row[:10]), 0)
                at += 20
        assert self.bytes[at:at + 8] == b"trailer\n"
        return Parser(self.bytes, at + 8).value()

    def places(self, at):
        top = self.indirect(at, None)
        width, data = top["W"], top.data()
        row, above, rows = sum(width) + 1, bytes(sum(width)), []
        for i in range(0, len(data), row):
            assert data[i] == 2
            above = bytes((a + b) & 255 for a, b in zip(data[i + 1:i + row], above))
            rows.append(above)
        assert len(rows) == top["Size"]
        for num, line in enumerate(rows):
            a, b = width[0], width[0] + width[1]
            kind, one, two = (int.from_bytes(x, "big") for x in (line[:a], line[a:b], line[b:]))
            if kind:
                self.where[num] = (kind, one, two)
        return top

    def indirect(self, at, num):
        m = re.compile(rb"(\d+) 0 obj\n").match(self.bytes, at)
        assert m and num in (None, int(m[1])), (num, self.bytes[at:at + 20])
        p = Parser(self.bytes, m.end())
        value = p.value()
        if self.bytes[p.at:p.at + 8] == b"\nstream\n":
            s = Stream(value)
            start = p.at + 8
            s.raw = self.bytes[start:start + value["Length"]]
            assert self.bytes[start + value["Length"]:].startswith(b"\nendstream\nendobj\n")
            return s
        assert self.bytes[p.at:].startswith(b"\nendobj\n")
        return value

    def __getitem__(self, ref):
        if not isinstance(ref, Ref):
            return ref
        if ref not in self.cache:
            kind, one, two = self.where[ref]
            if kind == 1:
                self.cache[ref] = self.indirect(one, int(ref))
            else:
                box = self[Ref(one)]
                data = box.data()
                numbers = list(map(int, data[:box["First"]].split()))
                assert len(numbers) == 2 * box["N"] and numbers[2 * two] == ref
                self.cache[ref] = Parser(data, box["First"] + numbers[2 * two + 1]).value()
        return self.cache[ref]

    def get(self, holder, *keys):
        """The value under a path of keys, with references followed; None when there is none."""
        here = self[holder]
        for k in keys:
            if here is None or (isinstance(here, dict) and k not in here):
                return None
            here = self[here[k]]
        return here

    def walk(self, ref, parent):
        node = self[ref]
        assert node.get("Parent") == parent
        if node["Type"] == "Page":
            self.pages.append(ref)
            return 1
        count = sum(self.walk(k, ref) for k in node["Kids"])
        assert count == node["Count"], node
        return count

    def reachable(self):
        """All objects that something leads to; none may be missing."""
        seen, todo = set(), [self.trailer["Root"], self.trailer.get("Info")]
        while todo:
            v = todo.pop()
            if isinstance(v, Ref):
                if v in seen:
                    continue
                seen.add(v)
                v = self[v]
            todo += v.values() if isinstance(v, dict) else v if isinstance(v, list) else []
        return seen

    def everything(self):
        """All that the file says, streams unpacked: to look for what must not be in it."""
        out = [self.bytes]
        for num in self.where:
            v = self[Ref(num)]
            out.append(repr(v).encode("latin1", "replace"))
            if isinstance(v, Stream) and v.get("Filter", "FlateDecode") == "FlateDecode":
                try:
                    out.append(v.data())
                except zlib.error:
                    out.append(v.raw)
        return b"\n".join(out)

    def tree(self, root, kind="Names"):
        node = self[root]
        if node is None:
            return {}
        out = {}
        pairs = self[node.get(kind, [])]
        for k, v in zip(pairs[::2], pairs[1::2]):
            assert k not in out
            out[k] = v
        for kid in node.get("Kids", []):
            part = self.tree(kid, kind)
            assert not set(part) & set(out)
            limits = self[kid]["Limits"]
            assert limits == [min(part), max(part)], limits
            out.update(part)
        assert list(out) == sorted(out), "the keys are not in order"
        return out

    def bookmarks(self):
        out = []

        def level(parent, depth):
            node, at, before, shown = self[parent], self[parent].get("First"), None, 0
            while at is not None:
                item = self[at]
                assert item["Parent"] == parent and item.get("Prev") == before
                out.append((depth, item["Title"], item))
                below = level(at, depth + 1) if "First" in item else 0
                assert abs(item.get("Count", 0)) == below
                shown += 1 + (below if item.get("Count", 0) > 0 else 0)
                before, at = at, item.get("Next")
            assert node.get("Last") == before
            return shown

        if "Outlines" in self.root:
            assert level(self.root["Outlines"], 0) == self[self.root["Outlines"]]["Count"]
        return out
