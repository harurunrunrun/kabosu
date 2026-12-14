"""Resolve credential references without ever storing secrets in configs.

Supported references:

* ``env:NAME``: the value of environment variable NAME
* ``file:PATH``: the first line of a file (relative to the project root)
* ``rime-config:KIND``: values written in a Rime PROJECT file (imported
  projects only; kept in memory, never written to reports)
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from kabosu.errors import KabosuError


def resolve(ref: str | None, *, root: Path, rime: dict[str, Any] | None = None,
            what: str = "credential") -> str:
    if not ref:
        raise KabosuError(f"no {what} configured", hint="set credential_ref, e.g. env:NAME")
    kind, _, value = ref.partition(":")
    if kind == "env":
        if value not in os.environ:
            raise KabosuError(f"environment variable {value} is not set ({what})",
                              hint=f"export {value}=...")
        return os.environ[value]
    if kind == "file":
        path = (root / value).expanduser()
        if not path.is_file():
            raise KabosuError(f"credential file not found: {path}")
        return path.read_text(encoding="utf-8").splitlines()[0].strip()
    if kind == "rime-config":
        calls = (rime or {}).get("_secrets", {}).get("project_calls", [])
        for c in calls:
            if c["call"] == f"{value}_config":
                names = {"domjudge": ("url", "contest_id", "username", "password"),
                         "atcoder": ("upload_script", "contest_url", "username", "password"),
                         "wikify": ("url", "page", "encoding", "auth_realm", "auth_username",
                                    "auth_password")}[value]
                kw = dict(zip(names, c["args"], strict=False))
                kw.update(c["kwargs"])
                user = kw.get("username") or kw.get("auth_username") or ""
                password = kw.get("password") or kw.get("auth_password") or ""
                return f"{user}:{password}"
        raise KabosuError(f"no {value}_config() in the Rime PROJECT")
    raise KabosuError(f"unknown credential reference {ref!r}", hint="use env:NAME or file:PATH")


def split_basic(value: str) -> tuple[str, str]:
    user, sep, password = value.partition(":")
    if not sep:
        raise KabosuError("credential must have the form USER:PASSWORD")
    return user, password
