"""``kabosu doctor``: diagnose configuration, tools and connections."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from kabosu.errors import KabosuError


def run_doctor(start: Path, config_mode: str | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(check: str, status: str, detail: str) -> None:
        out.append({"check": check, "status": status, "detail": detail})

    from kabosu.toolchains.toolchain import detect_tool, load_toolchain

    for lang in ("c", "cxx", "python"):
        t = detect_tool(lang)
        add(f"tool:{lang}", "ok" if t else "warning", t.version if t else "not found")
    for name in ("rime", "ss-manager", "php"):
        p = shutil.which(name)
        add(f"external:{name}", "ok" if p else "info", p or "not found (optional)")
    try:
        from kabosu.config.loader import load_project

        project = load_project(start, config_mode)
    except KabosuError as exc:
        add("config", "error", str(exc))
        return out
    add("config", "ok", f"{project.config_mode} project {project.id!r} with "
        f"{len(project.problems)} problems")
    try:
        tc = load_toolchain(project.root)
        for w in tc.warnings:
            add("toolchain.lock", "warning", w)
        if tc.locked:
            add("toolchain.lock", "ok", str(tc.lock_path))
    except KabosuError as exc:
        add("toolchain.lock", "error", str(exc))
    from kabosu.judges.registry import all_adapters

    adapters = all_adapters()
    for name, conf in project.judges.items():
        adapter_name = conf.get("adapter", name)
        adapter = adapters.get(adapter_name)
        if adapter is None:
            add(f"judge:{name}", "error", f"unknown adapter {adapter_name!r}")
            continue
        for item in adapter.diagnose(project, name, conf):
            add(f"judge:{name}", item[0], item[1])
    for problem in project.problems:
        if not problem.testsets:
            add(f"problem:{problem.id}", "warning", "no testset")
        if problem.reference_solution is None and problem.judge.mode == "batch":
            add(f"problem:{problem.id}", "warning", "no reference solution")
    return out
