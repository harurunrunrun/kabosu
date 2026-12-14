"""Small HTTP client (urllib) with multipart, retries and secret-free logs.

Only idempotent requests (GET/HEAD, or calls marked ``idempotent=True``) are
retried. A write whose response was lost is reported as ``unknown`` by the
caller, never blindly re-sent.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Any

from kabosu.errors import KabosuError


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8")) if self.body else None

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class HttpError(KabosuError):
    def __init__(self, message: str, status: int | None = None, body: str = "",
                 lost: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.body = body
        #: True when the request may have reached the server (outcome unknown).
        self.lost = lost


def multipart(fields: dict[str, str], files: list[tuple[str, str, bytes, str]]
              ) -> tuple[bytes, str]:
    boundary = "kabosu-" + uuid.uuid4().hex
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                     .encode() + value.encode("utf-8") + b"\r\n")
    for name, filename, data, ctype in files:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
                     f'filename="{filename}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
                     + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


@dataclass
class HttpClient:
    base_url: str
    headers: dict[str, str] = field(default_factory=dict)
    timeout: float = 120.0
    retries: int = 3
    log: list[dict[str, Any]] = field(default_factory=list)
    sleep: Any = time.sleep

    @staticmethod
    def basic_auth(user: str, password: str) -> dict[str, str]:
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        return {"Authorization": f"Basic {token}"}

    def request(self, method: str, path: str, *, body: bytes | None = None,
                content_type: str | None = None, query: dict[str, str] | None = None,
                idempotent: bool | None = None, expect: tuple[int, ...] = (200, 201, 204)
                ) -> Response:
        url = path if path.startswith("http") else self.base_url.rstrip("/") + "/" + \
            path.lstrip("/")
        if query:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
        safe = method in ("GET", "HEAD") if idempotent is None else idempotent
        attempts = self.retries if safe else 1
        last: Exception | None = None
        for attempt in range(attempts):
            req = urllib.request.Request(url, data=body, method=method)
            for k, v in self.headers.items():
                req.add_header(k, v)
            if content_type:
                req.add_header("Content-Type", content_type)
            entry: dict[str, Any] = {"method": method, "url": url.split("?")[0],
                                     "attempt": attempt + 1}
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    r = Response(resp.status, dict(resp.headers), resp.read())
                entry["status"] = r.status
                self.log.append(entry)
                if r.status not in expect:
                    raise HttpError(f"{method} {entry['url']}: unexpected HTTP {r.status}",
                                    r.status, r.text[:2000])
                return r
            except urllib.error.HTTPError as exc:
                data = exc.read()
                entry["status"] = exc.code
                self.log.append(entry)
                if exc.code == 429 and attempt + 1 < max(attempts, 2):
                    wait = float(exc.headers.get("Retry-After", "5") or 5)
                    self.sleep(min(wait, 300))
                    attempts = max(attempts, 2)
                    continue
                if safe and exc.code >= 500 and attempt + 1 < attempts:
                    self.sleep(2 ** attempt)
                    continue
                raise HttpError(f"{method} {entry['url']}: HTTP {exc.code}", exc.code,
                                data.decode("utf-8", errors="replace")[:2000]) from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                entry["error"] = str(exc)
                self.log.append(entry)
                last = exc
                if safe and attempt + 1 < attempts:
                    self.sleep(2 ** attempt)
                    continue
                raise HttpError(f"{method} {entry['url']}: {exc}", lost=not safe) from exc
        raise HttpError(f"{method} {url}: {last}")

