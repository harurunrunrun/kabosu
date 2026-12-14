"""In-process fake judge servers for contract tests.

They model the behaviour read from the pinned sources (see
docs/research/upstream-baseline.md); passing against them is
"contract-tested", not "remote-verified".
"""

from __future__ import annotations

import base64
import io
import json
import re
import threading
import zipfile
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse


def parse_multipart(headers: Any, body: bytes) -> dict[str, list[tuple[str | None, bytes]]]:
    msg = BytesParser(policy=HTTP).parsebytes(
        f"Content-Type: {headers['Content-Type']}\r\n\r\n".encode() + body)
    out: dict[str, list[tuple[str | None, bytes]]] = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        out.setdefault(name, []).append((part.get_filename(), part.get_payload(decode=True)))
    return out


class FakeServer:
    def __init__(self, handler_cls: type) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.httpd.fake = self  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.requests: list[tuple[str, str]] = []

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def __enter__(self) -> FakeServer:
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.httpd.shutdown()


class Base(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:  # silence
        pass

    @property
    def fake(self) -> Any:
        return self.server.fake  # type: ignore[attr-defined]

    def body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n)

    def send(self, code: int, data: Any = None, raw: bytes | None = None,
             ctype: str = "application/json") -> None:
        payload = raw if raw is not None else (json.dumps(data).encode() if data is not None
                                               else b"")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


# ---------------------------------------------------------------------------
# DOMjudge 9.0.2
# ---------------------------------------------------------------------------


class FakeDomjudge(FakeServer):
    def __init__(self, user: str = "admin", password: str = "secret") -> None:
        super().__init__(DomjudgeHandler)
        self.auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        self.problems: dict[str, dict[str, Any]] = {}  # externalid -> {"cases": {...}}
        self.problemset: bytes | None = None
        self.fail_next_post: str | None = None
        self.drop_next_post = False
        self.posts = 0


class DomjudgeHandler(Base):
    def _auth(self) -> bool:
        if self.headers.get("Authorization") != self.fake.auth:
            self.send(401, {"message": "unauthorized"})
            return False
        return True

    def do_GET(self) -> None:  # noqa: N802
        self.fake.requests.append(("GET", self.path))
        if not self._auth():
            return
        path = urlparse(self.path).path
        if path == "/api/v4/info":
            return self.send(200, {"version": "2023-06", "domjudge": {"version": "9.0.2"}})
        m = re.fullmatch(r"/api/v4/contests/(\w+)/problems", path)
        if m:
            return self.send(200, [{"id": k, "externalid": k, "label": k}
                                   for k in self.fake.problems])
        if re.fullmatch(r"/api/v4/contests/\w+/problemset", path):
            if self.fake.problemset is None:
                return self.send(404, {"message": "no problemset"})
            return self.send(200, raw=self.fake.problemset, ctype="application/pdf")
        self.send(404, {"message": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        self.fake.requests.append(("POST", self.path))
        if not self._auth():
            return
        path = urlparse(self.path).path
        body = self.body()
        if re.fullmatch(r"/api/v4/contests/\w+/problems", path):
            self.fake.posts += 1
            if self.fake.drop_next_post:
                self.fake.drop_next_post = False
                self.close_connection = True
                self.wfile.flush()
                return  # no response at all: the outcome is unknown to the client
            form = parse_multipart(self.headers, body)
            zdata = form["zip"][0][1]
            target = form.get("problem", [(None, b"")])[0][1].decode() or None
            with zipfile.ZipFile(io.BytesIO(zdata)) as zf:
                ini = zf.read("domjudge-problem.ini").decode()
                eid = re.search(r"externalid = (\S+)", ini).group(1)  # type: ignore[union-attr]
                cases = {n for n in zf.namelist() if re.match(r"data/(sample|secret)/.*\.in$", n)
                         and n[:-3] + ".ans" in zf.namelist()}
                subs = [n for n in zf.namelist() if n.startswith("submissions/")]
            if self.fake.fail_next_post == eid:
                self.fake.fail_next_post = None
                return self.send(200, {"problem_id": eid, "messages": {
                    "danger": ["Error: validator build failed"]}})
            if target is not None and target != eid:
                return self.send(400, {"message": "External ID does not match"})
            existed = eid in self.fake.problems
            old = self.fake.problems.get(eid, {}).get("cases", set())
            # 9.0.2: cases missing from the zip are deleted (full replacement).
            self.fake.problems[eid] = {"cases": cases, "submissions": subs}
            info = [f"Removed {len(old - cases)} testcase(s)"] if existed else []
            return self.send(200, {"problem_id": eid, "messages": {"info": info, "warning": [],
                                                                   "danger": []}})
        if re.fullmatch(r"/api/v4/contests/\w+/problemset", path):
            return self._problemset(body)
        self.send(404, {"message": "not found"})

    def do_PUT(self) -> None:  # noqa: N802
        self.fake.requests.append(("PUT", self.path))
        if not self._auth():
            return
        if re.fullmatch(r"/api/v4/contests/\w+/problemset", urlparse(self.path).path):
            return self._problemset(self.body())
        self.send(404, {"message": "not found"})

    def _problemset(self, body: bytes) -> None:
        form = parse_multipart(self.headers, body)
        self.fake.problemset = form["problemset"][0][1]
        self.send(204)


# ---------------------------------------------------------------------------
# yukicoder (OpenAPI v2.0.0 subset)
# ---------------------------------------------------------------------------


class FakeYukicoder(FakeServer):
    def __init__(self, token: str = "ypt_test") -> None:
        super().__init__(YukicoderHandler)
        self.token = token
        self.problems: dict[str, dict[str, Any]] = {}
        self.normalize = False

    def add_problem(self, pid: str) -> None:
        self.problems[pid] = {"edit": {"title": "", "timeLimitMs": 2000}, "in": {}, "out": {},
                              "code": None, "validator": None, "editorial": None}


class YukicoderHandler(Base):
    def _check(self) -> str | None:
        if self.headers.get("Authorization") != f"Bearer {self.fake.token}":
            self.send(401, raw=b"unauthorized", ctype="text/plain")
            return None
        m = re.match(r"/api/v1/problems/(\d+)/", urlparse(self.path).path)
        if not m or m.group(1) not in self.fake.problems:
            self.send(404, raw=b"no problem", ctype="text/plain")
            return None
        return m.group(1)

    def do_GET(self) -> None:  # noqa: N802
        self.fake.requests.append(("GET", self.path))
        pid = self._check()
        if pid is None:
            return
        p = self.fake.problems[pid]
        path = urlparse(self.path).path.split(f"/{pid}/", 1)[1]
        import hashlib

        if path == "edit":
            return self.send(200, p["edit"])
        m = re.fullmatch(r"file/(in|out)", path)
        if m:
            return self.send(200, [{"name": n, "size": len(d),
                                    "sha256": hashlib.sha256(d).hexdigest()}
                                   for n, d in sorted(p[m.group(1)].items())])
        if path in ("code", "validator"):
            v = p[path] or {}
            return self.send(200, {**v, "status": "AC" if path == "code" else "OK",
                                   "latestCheck": 2, "testCaseLatest": 1})
        self.send(404, raw=b"?", ctype="text/plain")

    def do_POST(self) -> None:  # noqa: N802
        self.fake.requests.append(("POST", self.path))
        pid = self._check()
        if pid is None:
            return
        m = re.fullmatch(r"file/(in|out)", urlparse(self.path).path.split(f"/{pid}/", 1)[1])
        body = self.body()
        assert len(body) <= 30 * 1024 * 1024
        form = parse_multipart(self.headers, body)
        names = []
        for fname, data in form.get("newfiles", []):
            clean = re.sub(r"[^A-Za-z0-9._]", "", fname or "")
            if self.fake.normalize:
                data = data.replace(b"\r\n", b"\n")
            self.fake.problems[pid][m.group(1)][clean] = data  # type: ignore[union-attr]
            names.append(clean)
        self.send(200, {"Message": "ok", "FileNames": names})

    def do_DELETE(self) -> None:  # noqa: N802
        self.fake.requests.append(("DELETE", self.path))
        pid = self._check()
        if pid is None:
            return
        m = re.fullmatch(r"file/(in|out)/(.+)", urlparse(self.path).path.split(f"/{pid}/", 1)[1])
        self.fake.problems[pid][m.group(1)].pop(m.group(2), None)  # type: ignore[union-attr]
        self.send(200, {"Message": "deleted"})

    def do_PATCH(self) -> None:  # noqa: N802
        self.fake.requests.append(("PATCH", self.path))
        pid = self._check()
        if pid is None:
            return
        data = json.loads(self.body())
        allowed = {"title", "timeLimitMs", "memoryLimit", "epsMode", "eps", "judgeType", "html",
                   "markdown"}
        unknown = [k for k in data if k not in allowed]
        if unknown:
            return self.send(403, raw=f"unknown field {unknown}".encode(), ctype="text/plain")
        self.fake.problems[pid]["edit"].update(data)
        self.send(200, {"Message": "updated", "LatestModNanoTime": "1"})

    def do_PUT(self) -> None:  # noqa: N802
        self.fake.requests.append(("PUT", self.path))
        pid = self._check()
        if pid is None:
            return
        what = urlparse(self.path).path.split(f"/{pid}/", 1)[1]
        self.fake.problems[pid][what] = json.loads(self.body())
        self.send(200, {"Message": "ok", "status": "WJ"})


# ---------------------------------------------------------------------------
# Polygon API
# ---------------------------------------------------------------------------


class FakePolygon(FakeServer):
    def __init__(self, key: str = "k", secret: str = "s") -> None:
        super().__init__(PolygonHandler)
        self.key = key
        self.secret = secret
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.next_id = 1000
        self.packages: list[dict[str, Any]] = []


class PolygonHandler(Base):
    def do_POST(self) -> None:  # noqa: N802
        import hashlib

        method = urlparse(self.path).path.rsplit("/", 1)[1]
        params = {k: v[0] for k, v in parse_qs(self.body().decode(),
                                               keep_blank_values=True).items()}
        sig = params.pop("apiSig", "")
        rand, digest = sig[:6], sig[6:]
        query = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        want = hashlib.sha512(f"{rand}/{method}?{query}#{self.fake.secret}".encode()).hexdigest()
        if params.get("apiKey") != self.fake.key or digest != want:
            return self.send(200, {"status": "FAILED", "comment": "Incorrect signature"})
        self.fake.calls.append((method, params))
        if method == "problem.create":
            self.fake.next_id += 1
            return self.send(200, {"status": "OK", "result": {"id": self.fake.next_id}})
        if method == "problem.commitChanges":
            return self.send(200, {"status": "OK", "result": {
                "committed": True, "conflictOccurred": False, "message": "ok"}})
        if method == "problem.buildPackage":
            self.fake.packages.append({"id": len(self.fake.packages) + 1, "revision": 2,
                                       "state": "READY", "type": "linux"})
            return self.send(200, {"status": "OK"})
        if method == "problem.packages":
            return self.send(200, {"status": "OK", "result": self.fake.packages})
        if method == "problem.info":
            return self.send(200, {"status": "OK", "result": {"timeLimit": 1000}})
        self.send(200, {"status": "OK"})


# ---------------------------------------------------------------------------
# PukiWiki 1.5 (edit form with digest)
# ---------------------------------------------------------------------------


class FakePukiwiki(FakeServer):
    def __init__(self, encoding: str = "utf-8", auth: tuple[str, str] | None = None) -> None:
        super().__init__(PukiwikiHandler)
        self.encoding = encoding
        self.pages: dict[str, str] = {}
        self.auth = ("Basic " + base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
                     if auth else None)
        self.posts = 0


class PukiwikiHandler(Base):
    def _ok(self) -> bool:
        if self.fake.auth and self.headers.get("Authorization") != self.fake.auth:
            self.send(401, raw=b"auth", ctype="text/html")
            return False
        return True

    def _page(self, qs: dict[str, list[str]]) -> str:
        from urllib.parse import unquote_to_bytes

        raw = self.path.split("page=", 1)[1].split("&", 1)[0]
        return unquote_to_bytes(raw).decode(self.fake.encoding)

    def do_GET(self) -> None:  # noqa: N802
        import hashlib
        import html as h

        if not self._ok():
            return
        qs = parse_qs(urlparse(self.path).query)
        page = self._page(qs)
        text = self.fake.pages.get(page, "")
        enc = self.fake.encoding
        if qs.get("cmd") == ["source"]:
            body = f'<html><body><pre id="source">{h.escape(text)}</pre></body></html>'
            return self.send(200, raw=body.encode(enc), ctype=f"text/html; charset={enc}")
        digest = hashlib.md5(text.encode(enc)).hexdigest()
        body = (f'<html><body><form action="./" method="post"><div>'
                f'<input type="hidden" name="encode_hint" value="ぷ" />'
                f'<input type="hidden" name="cmd" value="edit" />'
                f'<input type="hidden" name="page" value="{h.escape(page)}" />'
                f'<input type="hidden" name="digest" value="{digest}" />'
                f'<textarea name="msg">{h.escape(text)}</textarea>'
                f'<textarea name="original" style="display:none">{h.escape(text)}</textarea>'
                f'<input type="submit" name="write" value="更新" />'
                f'<input type="submit" name="cancel" value="キャンセル" /></div></form>'
                f'<form><input type="hidden" name="digest" value="ffffffffffffffffffffffffffffffff" />'
                f'</form></body></html>')
        self.send(200, raw=body.encode(enc), ctype=f"text/html; charset={enc}")

    def do_POST(self) -> None:  # noqa: N802
        import hashlib

        if not self._ok():
            return
        enc = self.fake.encoding
        form = {k: v[0] for k, v in parse_qs(self.body().decode("ascii"),
                                             encoding=enc).items()}
        page = form["page"]
        current = self.fake.pages.get(page, "")
        self.fake.posts += 1
        if form.get("digest") != hashlib.md5(current.encode(enc)).hexdigest():
            return self.send(200, raw="<h1>更新の衝突が発生しました</h1>".encode(enc),
                             ctype="text/html")
        self.fake.pages[page] = form["msg"].replace("\r\n", "\n")
        self.send(200, raw=b"<html>ok</html>", ctype="text/html")
