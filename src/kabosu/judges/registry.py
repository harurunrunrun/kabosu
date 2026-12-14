"""Explicit adapter registry plus versioned third-party entry points.

Built-in adapters are listed here. Third-party packages register an object
(or zero-argument factory) in the ``kabosu.judges`` entry-point group; it
must have ``api_version == JUDGE_API_VERSION``. Name clashes and
incompatible versions are errors, never silent overrides.
"""

from __future__ import annotations

from importlib import metadata
from typing import Any

from kabosu.errors import KabosuError
from kabosu.judges.base import JUDGE_API_VERSION, JudgeAdapter

ENTRY_POINT_GROUP = "kabosu.judges"
ALIASES = {"codeforces": "polygon"}


def _builtin() -> dict[str, Any]:
    from kabosu.judges.atcoder import AtCoderAdapter
    from kabosu.judges.domjudge import DomjudgeAdapter, IcpcPackageAdapter
    from kabosu.judges.polygon import PolygonAdapter
    from kabosu.judges.yukicoder import YukicoderAdapter

    return {a.name: a for a in (DomjudgeAdapter(), IcpcPackageAdapter(), YukicoderAdapter(),
                                AtCoderAdapter(), PolygonAdapter())}


def all_adapters() -> dict[str, Any]:
    adapters = _builtin()
    for ep in metadata.entry_points(group=ENTRY_POINT_GROUP):
        obj = ep.load()
        adapter = obj() if isinstance(obj, type) or (callable(obj) and
                                                     not hasattr(obj, "api_version")) else obj
        version = getattr(adapter, "api_version", None)
        if version != JUDGE_API_VERSION:
            raise KabosuError(f"judge adapter {ep.name!r} from {ep.value} implements API "
                              f"version {version}, kabosu needs {JUDGE_API_VERSION}")
        if not isinstance(adapter, JudgeAdapter):
            raise KabosuError(f"judge adapter {ep.name!r} does not implement the adapter "
                              "contract (name, api_version, capabilities, export, diagnose)")
        if adapter.name != ep.name:
            raise KabosuError(f"entry point {ep.name!r} provides adapter named "
                              f"{adapter.name!r}")
        if ep.name in adapters or ep.name in ALIASES:
            raise KabosuError(f"judge adapter name {ep.name!r} is already registered")
        adapters[ep.name] = adapter
    return adapters


def get_adapter(name: str) -> Any:
    adapters = all_adapters()
    real = ALIASES.get(name, name)
    if real not in adapters:
        raise KabosuError(f"unknown judge {name!r}",
                          hint=f"available: {', '.join(sorted(adapters))}")
    return adapters[real]
