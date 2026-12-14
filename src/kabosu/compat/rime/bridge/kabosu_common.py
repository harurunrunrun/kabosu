"""Shared helpers for the kabosu bridge scripts in an exported Rime project.

Standard library plus the bundled ``kabosu_engine`` only: an exported
project must work without kabosu installed.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import kabosu_engine as E  # noqa: E402

CONFIG_NAME = "kabosu_bridge.json"


def load_config() -> dict:
    with open(os.path.join(HERE, CONFIG_NAME), encoding="utf-8") as f:
        return json.load(f)


def export_root() -> str:
    # <root>/<problem>/<testset>/kabosu_common.py
    return os.path.dirname(os.path.dirname(HERE))


def _program_key(spec: dict) -> str:
    h = hashlib.sha256(json.dumps(spec, sort_keys=True).encode())
    with open(os.path.join(HERE, spec["source"]), "rb") as f:
        h.update(f.read())
    return h.hexdigest()[:16]


def program_argv(name: str, cfg: dict) -> list[str]:
    """Return the run argv of helper program ``name``, compiling it once."""
    spec = cfg["programs"][name]
    src = os.path.join(HERE, spec["source"])
    lang = spec["language"]
    if lang == "python":
        return [sys.executable, src, *spec.get("argv", [])]
    if lang not in ("c", "cxx"):
        raise SystemExit(f"kabosu bridge: unsupported helper language {lang}")
    bin_dir = os.path.join(HERE, ".kabosu-bin")
    os.makedirs(bin_dir, exist_ok=True)
    exe = os.path.join(bin_dir, f"{name}-{_program_key(spec)}.exe")
    with open(os.path.join(bin_dir, ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not os.path.exists(exe):
            compiler = os.environ.get("CXX" if lang == "cxx" else "CC",
                                      "g++" if lang == "cxx" else "gcc")
            tmp = exe + ".tmp"
            argv = [compiler, "-o", tmp, src]
            if spec.get("standard"):
                argv.append(f"-std={spec['standard']}")
            argv += spec.get("flags", [])
            argv += [f"-I{HERE}", f"-I{os.path.join(export_root(), 'common')}"]
            cp = subprocess.run(argv, capture_output=True, text=True)
            if cp.returncode != 0:
                sys.stderr.write(cp.stdout + cp.stderr)
                raise SystemExit(f"kabosu bridge: failed to compile {spec['source']}")
            os.replace(tmp, exe)
    return [exe, *spec.get("argv", [])]


def limits(cfg: dict) -> E.Limits:
    lim = cfg["limits"]
    return E.Limits(time_s=lim.get("time_s"), wall_s=lim.get("wall_s"),
                    memory_bytes=lim.get("memory_bytes"), output_bytes=lim.get("output_bytes"))


def judge_config(cfg: dict) -> E.JudgeConfig:
    j = cfg["judge"]
    if j["comparison"] == "checker":
        return E.JudgeConfig(comparison="checker", checker_argv=program_argv("checker", cfg),
                             checker_protocol=j["checker_protocol"])
    return E.JudgeConfig(comparison=j["comparison"], abs_eps=j.get("abs_eps", 1e-9),
                         rel_eps=j.get("rel_eps", 1e-9))


def answer_for(input_path: str) -> str:
    stem = input_path[:-3] if input_path.endswith(".in") else input_path
    for ext in (".diff", ".ans"):
        if os.path.exists(stem + ext):
            return stem + ext
    empty = os.path.join(os.path.dirname(input_path), ".kabosu-empty-answer")
    if not os.path.exists(empty):
        open(empty, "wb").close()
    return empty


def fresh_dir(path: str) -> str:
    if os.path.exists(path):
        shutil.rmtree(path)
    os.makedirs(path)
    return path
