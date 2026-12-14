"""Write native configuration files.

Two operations are kept apart on purpose:

* :func:`write_new` produces a normalised new file (used by ``init``,
  ``add`` and ``config convert``). Comments cannot be carried over.
* :func:`append_to_array` edits an existing TOML file in place and keeps
  its comments and formatting (tomlkit). JSON files are rewritten with
  stable indentation because JSON has no comments.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import tomlkit

from kabosu.infrastructure.fs import atomic_write_bytes


def dumps(data: dict[str, Any], fmt: str) -> str:
    if fmt == "toml":
        return tomlkit.dumps(data)
    if fmt == "json":
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    raise ValueError(fmt)


def write_new(path: Path, data: dict[str, Any]) -> None:
    fmt = "toml" if path.suffix == ".toml" else "json"
    atomic_write_bytes(path, dumps(data, fmt).encode("utf-8"))


def append_to_array(path: Path, key: str, value: str) -> None:
    """Append ``value`` to the top-level array ``key`` if not present."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".toml":
        doc = tomlkit.parse(text)
        arr = doc.get(key)
        if arr is None:
            doc[key] = [value]
        elif value not in arr:
            arr.append(value)
        atomic_write_bytes(path, tomlkit.dumps(doc).encode("utf-8"))
    else:
        data = json.loads(text)
        arr = data.setdefault(key, [])
        if value not in arr:
            arr.append(value)
        atomic_write_bytes(path, dumps(data, "json").encode("utf-8"))
