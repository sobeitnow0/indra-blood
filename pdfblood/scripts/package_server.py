"""Serves build/release as GitHub, npm's registry and PyPI would, for tests. Listens on this computer only.

  package_server.py RELEASE PORT

  /releases/latest/download/FILE, /releases/download/vVERSION/FILE     PDFBLOOD_RELEASES=http://127.0.0.1:PORT/releases
  /npm/                                                                npm --registry http://127.0.0.1:PORT/npm/
  /simple/                                                             pip --index-url http://127.0.0.1:PORT/simple/
  /bad/releases/...                                                    the same releases with one byte of each archive changed
  /cut/releases/...                                                    archives that break off
"""

import base64
import hashlib
import http.server
import json
import pathlib
import re
import sys
import tarfile
import urllib.parse

RELEASE = pathlib.Path(sys.argv[1]).resolve()
PORT = int(sys.argv[2])
HERE = f"http://127.0.0.1:{PORT}"


def npm_package(name: str) -> "bytes | None":
    for path in (RELEASE / "npm").glob("*.tgz"):
        with tarfile.open(path) as tar:
            about = json.load(tar.extractfile("package/package.json"))
        if about["name"] == name:
            data = path.read_bytes()
            about["dist"] = {
                "tarball": f"{HERE}/npm/-/{path.name}",
                "shasum": hashlib.sha1(data).hexdigest(),
                "integrity": "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode(),
            }
            number = about["version"]
            return json.dumps({"name": name, "dist-tags": {"latest": number}, "versions": {number: about}}).encode()
    return None


def simple() -> bytes:
    links = ""
    for path in sorted((RELEASE / "pypi").iterdir()):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        links += f'<a href="{HERE}/pypi/{path.name}#sha256={digest}" data-requires-python="&gt;=3.9">{path.name}</a><br>\n'
    return f"<!DOCTYPE html><html><body>\n{links}</body></html>".encode()


def answer(path: str) -> "tuple[bytes, str] | None":
    if path == "/simple/pdfblood/":
        return simple(), "text/html"
    match = re.fullmatch(r"/npm/((?:@[a-z0-9-]+/)?[a-z0-9-]+)", urllib.parse.unquote(path))
    if match:
        found = npm_package(match[1])
        return (found, "application/json") if found else None
    match = re.fullmatch(r"(/bad|/cut)?/releases/(?:latest/download|download/v([0-9.]+))/([A-Za-z0-9_.-]+)", path)
    folder = "github" if match else {"/npm/-": "npm", "/pypi": "pypi"}.get(path.rpartition("/")[0])
    if not folder:
        return None
    if match and match[2] and f"pdfblood-{match[2]}.tar.gz" not in {p.name for p in (RELEASE / "pypi").iterdir()}:
        return None
    file = RELEASE / folder / path.rpartition("/")[2]
    if not file.is_file():
        return None
    data = file.read_bytes()
    if match and match[1] and file.name.startswith("pdfblood-"):
        data = data[: len(data) // 2] if match[1] == "/cut" else data[:-9] + bytes([data[-9] ^ 1]) + data[-8:]
    return data, "application/octet-stream"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        got = answer(self.path)
        data, kind = got or (b"not found", "text/plain")
        self.send_response(200 if got else 404)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command == "GET":
            try:
                self.wfile.write(data)
            except ConnectionError:
                pass  # brew asks for the size first and hangs up

    do_HEAD = do_GET

    def log_message(self, *_: object) -> None:
        pass


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
