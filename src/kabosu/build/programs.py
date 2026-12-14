"""Compile programs with content-based caching."""

from __future__ import annotations

import fcntl
import shutil
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from kabosu.errors import KabosuError
from kabosu.infrastructure.fs import (
    atomic_write_json,
    fingerprint,
    read_json,
    replace_dir,
    sha256_file,
)
from kabosu.model import ProgramSpec
from kabosu.toolchains.toolchain import Plan, Toolchain, parse_depfile, plan

_locks: dict[Path, threading.Lock] = {}
_locks_guard = threading.Lock()


@contextmanager
def path_lock(path: Path) -> Iterator[None]:
    """Serialise work on ``path`` across threads and processes."""
    with _locks_guard:
        lock = _locks.setdefault(path, threading.Lock())
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path.with_name(path.name + ".lock"), "w") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf, fcntl.LOCK_UN)


@dataclass(frozen=True)
class BuiltProgram:
    spec: ProgramSpec
    run_argv: tuple[str, ...]
    fingerprint: str
    directory: Path
    cached: bool


class CompileError(KabosuError):
    pass


def _source_fingerprint(spec: ProgramSpec, p: Plan) -> str:
    deps = [(str(d), sha256_file(d)) for d in spec.dependencies if d.is_file()]
    return fingerprint("program-v1", p.identity, str(spec.source), sha256_file(spec.source), deps,
                       list(p.compile_argv or ()), list(p.run_argv))


def _headers_unchanged(recorded: dict[str, str]) -> bool:
    for path, digest in recorded.items():
        p = Path(path)
        if not p.is_file() or sha256_file(p) != digest:
            return False
    return True


def build_program(spec: ProgramSpec, out_dir: Path, toolchain: Toolchain, *,
                  use_cache: bool = True, problem: str | None = None) -> BuiltProgram:
    with path_lock(out_dir):
        final_plan = plan(spec, out_dir, toolchain)
        src_fp = _source_fingerprint(spec, final_plan)
        manifest_path = out_dir / "manifest.json"
        if use_cache and manifest_path.is_file():
            m = read_json(manifest_path)
            if m.get("source_fingerprint") == src_fp and _headers_unchanged(m.get("headers", {})):
                return BuiltProgram(spec, tuple(m["run_argv"]), m["fingerprint"], out_dir, True)
        staging = out_dir.with_name(out_dir.name + ".staging")
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True)
        deps_dir = staging / "deps"
        deps_dir.mkdir()
        for d in spec.dependencies:
            if d.is_dir():
                shutil.copytree(d, deps_dir / d.name)
            else:
                shutil.copy2(d, deps_dir / d.name)
        stage_plan = plan(spec, staging, toolchain)
        log = staging / "compile.log"
        if stage_plan.compile_argv is not None:
            with open(log, "wb") as lf:
                try:
                    cp = subprocess.run(list(stage_plan.compile_argv), cwd=stage_plan.compile_cwd,
                                        stdout=lf, stderr=subprocess.STDOUT, timeout=600)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise CompileError(f"cannot compile {spec.source.name}: {exc}",
                                       file=spec.source, problem=problem,
                                       action=f"compile {spec.role} {spec.id}") from exc
            if cp.returncode != 0:
                text = log.read_text(encoding="utf-8", errors="replace")
                raise CompileError(
                    f"compile error in {spec.role} {spec.id!r}:\n{text[-4000:]}",
                    file=spec.source, problem=problem, action=f"compile {spec.role} {spec.id}",
                    hint=f"full log: {final_plan.compile_cwd} / {out_dir / 'compile.log'}")
        headers: dict[str, str] = {}
        if stage_plan.depfile is not None:
            for h in parse_depfile(stage_plan.depfile):
                hp = h if h.is_absolute() else (stage_plan.compile_cwd / h)
                if hp.resolve() == spec.source.resolve() or not hp.is_file():
                    continue
                if str(hp).startswith(str(staging)):
                    continue  # copied dependencies are covered by the source fingerprint
                headers[str(hp.resolve())] = sha256_file(hp)
        fp = fingerprint(src_fp, sorted(headers.items()))
        replace_dir(staging, out_dir)
        atomic_write_json(manifest_path, {
            "source_fingerprint": src_fp, "fingerprint": fp, "headers": headers,
            "run_argv": list(final_plan.run_argv),
            "compile_argv": list(final_plan.compile_argv or ()),
            "role": spec.role, "id": spec.id, "source": str(spec.source),
            "tool": final_plan.tool.to_json() if final_plan.tool else None,
        })
        return BuiltProgram(spec, final_plan.run_argv, fp, out_dir, False)
