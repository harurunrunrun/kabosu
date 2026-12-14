"""Toolchain detection, ``toolchain.lock.json`` and compile/run plans.

Every program role (solution, generator, validator, checker, interactor,
manager, transformer) goes through :func:`plan` so no role keeps an older
compiler or different flags by accident.
"""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kabosu.errors import KabosuError
from kabosu.infrastructure.fs import atomic_write_json, read_json, sha256_file
from kabosu.model import ProgramSpec

LOCK_NAME = "toolchain.lock.json"
LOCK_VERSION = 1

#: language -> (environment variable, default command, version argv)
TOOLS: dict[str, tuple[str | None, str, tuple[str, ...]]] = {
    "c": ("CC", "gcc", ("--version",)),
    "cxx": ("CXX", "g++", ("--version",)),
    "python": ("KABOSU_PYTHON", "python3", ("--version",)),
    "rust": (None, "rustc", ("--version",)),
    "go": (None, "go", ("version",)),
    "java": (None, "javac", ("-version",)),
    "kotlin": (None, "kotlinc", ("-version",)),
}


def bundled_include_dir() -> Path:
    """Directory holding testlib.h and kabosu_random.hpp."""
    here = Path(__file__).resolve()
    installed = here.parent.parent / "_data" / "include"
    if installed.is_dir():
        return installed
    return here.parents[3] / "include"


@dataclass(frozen=True)
class ToolInfo:
    language: str
    command: str
    path: str
    version: str
    target: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {"command": self.command, "path": self.path, "version": self.version,
                "target": self.target}


def _first_line(argv: list[str]) -> str:
    try:
        cp = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise KabosuError(f"cannot run {argv[0]}: {exc}") from exc
    text = (cp.stdout or cp.stderr).strip()
    return text.splitlines()[0] if text else ""


def detect_tool(language: str) -> ToolInfo | None:
    env, default, version_args = TOOLS[language]
    command = (os.environ.get(env) if env else None) or default
    if language == "python" and env and not os.environ.get(env):
        command = "python3"
    path = shutil.which(command)
    if path is None:
        return None
    version = _first_line([path, *version_args])
    target = None
    if language in ("c", "cxx"):
        target = _first_line([path, "-dumpmachine"]) or None
    return ToolInfo(language=language, command=command, path=path, version=version,
                    target=target)


@dataclass
class Toolchain:
    """Resolved tools for one build."""

    tools: dict[str, ToolInfo] = field(default_factory=dict)
    locked: bool = False
    lock_path: Path | None = None
    warnings: list[str] = field(default_factory=list)

    def tool(self, language: str) -> ToolInfo:
        if language in self.tools:
            return self.tools[language]
        info = detect_tool(language)
        if info is None:
            raise KabosuError(f"no tool found for language {language!r}",
                              hint=f"install {TOOLS[language][1]} or run 'kabosu doctor'")
        self.tools[language] = info
        return info


def write_lock(root: Path, profile: str, languages: list[str]) -> dict[str, Any]:
    """Detect installed tools, smoke-test them and write the lock file."""
    tools: dict[str, Any] = {}
    for lang in languages:
        info = detect_tool(lang)
        if info is None:
            continue
        tools[lang] = info.to_json()
    inc = bundled_include_dir()
    headers = {p.name: sha256_file(p) for p in sorted(inc.glob("*.h*"))}
    data = {
        "lock_version": LOCK_VERSION,
        "profile": profile,
        "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": {"system": platform.system().lower(), "machine": platform.machine()},
        "tools": tools,
        "headers": headers,
        "note": "Versions are those installed and verified when the lock was written. "
                "Builds fail if the installed tools differ; run 'kabosu toolchain update' "
                "to re-verify and update.",
    }
    atomic_write_json(root / LOCK_NAME, data)
    return data


def load_toolchain(root: Path, *, allow_drift: bool = False) -> Toolchain:
    lock = root / LOCK_NAME
    tc = Toolchain()
    if not lock.is_file():
        tc.warnings.append(f"no {LOCK_NAME}; using tools found on PATH "
                           "(run 'kabosu toolchain update' to pin them)")
        return tc
    data = read_json(lock)
    if data.get("lock_version") != LOCK_VERSION:
        raise KabosuError(f"unsupported lock_version in {lock}", file=lock)
    tc.locked = True
    tc.lock_path = lock
    for lang, t in data.get("tools", {}).items():
        current = detect_tool(lang)
        locked = ToolInfo(language=lang, command=t["command"], path=t["path"],
                          version=t["version"], target=t.get("target"))
        if current is None or current.version != locked.version or \
                current.target != locked.target:
            msg = (f"toolchain drift for {lang}: lock has {locked.version!r} "
                   f"({locked.target}), found "
                   f"{current.version if current else 'nothing'!r}")
            if not allow_drift:
                raise KabosuError(msg, file=lock,
                                  hint="run 'kabosu toolchain update' or pass --allow-drift")
            tc.warnings.append(msg)
            if current is not None:
                tc.tools[lang] = current
            continue
        tc.tools[lang] = current
    return tc


# ---------------------------------------------------------------------------
# Compile and run plans
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    compile_argv: tuple[str, ...] | None
    compile_cwd: Path
    run_argv: tuple[str, ...]
    depfile: Path | None
    tool: ToolInfo | None
    #: Extra facts that must invalidate the cache when they change.
    identity: dict[str, Any]


class ToolchainError(KabosuError):
    pass


def parse_shebang(source: Path) -> list[str] | None:
    with open(source, "rb") as f:
        first = f.readline().decode("utf-8", errors="replace").strip()
    if not first.startswith("#!"):
        return None
    return first[2:].strip().split()


PY2_MARKERS = ("python2",)


def plan(program: ProgramSpec, out_dir: Path, toolchain: Toolchain) -> Plan:
    """Build the compile and run commands for ``program`` into ``out_dir``."""
    lang = program.language
    src = program.source
    exe = out_dir / (src.stem + ".exe")
    identity: dict[str, Any] = {"language": lang, "standard": program.standard,
                                "flags": list(program.flags), "argv": list(program.argv)}
    if lang in ("c", "cxx"):
        tool = toolchain.tool(lang)
        flags = list(program.flags)
        std = []
        if program.standard and not any(f.startswith("-std=") for f in flags):
            std = [f"-std={program.standard}"]
        includes = [f"-I{out_dir / 'deps'}", f"-I{src.parent}"]
        includes += [f"-I{d}" for d in program.include_dirs]
        includes.append(f"-I{bundled_include_dir()}")
        depfile = out_dir / "deps.d"
        argv = [tool.path, "-o", str(exe), str(src), *std, *flags, *includes,
                "-MMD", "-MF", str(depfile)]
        identity["tool"] = tool.to_json()
        return Plan(tuple(argv), src.parent, (str(exe), *program.argv), depfile, tool,
                    identity)
    if lang == "python":
        tool = toolchain.tool("python")
        identity["tool"] = tool.to_json()
        check = (tool.path, "-m", "py_compile", str(src))
        return Plan(check, src.parent, (tool.path, str(src), *program.argv), None, tool, identity)
    if lang == "script":
        shebang = parse_shebang(src)
        if not shebang:
            raise ToolchainError(f"script has no shebang line: {src}", file=src,
                                 hint="add e.g. '#!/usr/bin/env python3' as the first line")
        if any(m in " ".join(shebang) for m in PY2_MARKERS):
            raise ToolchainError(f"Python 2 script detected: {src}", file=src,
                                 hint="port the script to Python 3; kabosu does not run Python 2")
        interp = shebang[0]
        if interp in ("/usr/bin/env", "/bin/env") and len(shebang) > 1:
            resolved = shutil.which(shebang[1])
            if resolved is None:
                raise ToolchainError(f"interpreter not installed: {shebang[1]}", file=src)
        elif not os.path.exists(interp):
            raise ToolchainError(f"interpreter not found: {interp}", file=src)
        identity["shebang"] = shebang
        return Plan(None, src.parent, (*shebang, str(src), *program.argv), None, None, identity)
    if lang == "rust":
        tool = toolchain.tool("rust")
        identity["tool"] = tool.to_json()
        rust_argv = (tool.path, "-o", str(exe), str(src), *program.flags)
        return Plan(rust_argv, src.parent, (str(exe), *program.argv), None, tool, identity)
    if lang == "go":
        tool = toolchain.tool("go")
        identity["tool"] = tool.to_json()
        go_argv = (tool.path, "build", "-o", str(exe), *program.flags, str(src))
        return Plan(go_argv, src.parent, (str(exe), *program.argv), None, tool, identity)
    if lang == "java":
        tool = toolchain.tool("java")
        identity["tool"] = tool.to_json()
        java = shutil.which("java") or "java"
        java_argv = (tool.path, "-encoding", "UTF-8", "-d", str(out_dir), *program.flags,
                     str(src))
        return Plan(java_argv, src.parent, (java, "-cp", str(out_dir), "Main", *program.argv), None,
                    tool, identity)
    if lang == "kotlin":
        tool = toolchain.tool("kotlin")
        identity["tool"] = tool.to_json()
        kotlin = shutil.which("kotlin") or "kotlin"
        main = src.stem.capitalize() + "Kt"
        kt_argv = (tool.path, "-d", str(out_dir), *program.flags, str(src))
        return Plan(kt_argv, src.parent, (kotlin, "-cp", str(out_dir), main, *program.argv), None,
                    tool, identity)
    raise ToolchainError(f"unsupported language {lang!r}", hint=program.origin)


def parse_depfile(path: Path) -> list[Path]:
    """Parse a Make-style depfile written by -MMD; returns prerequisite paths."""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace").replace("\\\n", " ")
    if ":" not in text:
        return []
    _, rhs = text.split(":", 1)
    out = []
    for tok in shlex.split(rhs.replace("\\ ", "\x00")):
        out.append(Path(tok.replace("\x00", " ")))
    return out


def python_executable() -> str:
    return sys.executable
