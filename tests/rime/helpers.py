from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "rime"


def copy_fixture(name: str, dest: Path) -> Path:
    target = dest / name
    shutil.copytree(FIXTURES / name, target,
                    ignore=shutil.ignore_patterns("kabosu-out", "rime-out"))
    return target


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and "kabosu-out" not in p.parts and "rime-out" not in p.parts}


def rime_summary(root: Path, *args: str) -> dict[tuple[str, str], bool]:
    """Run real Rime and parse its Test Summary into {(problem, solution): ok}."""
    cp = subprocess.run(["rime", "test", "-j", "1", *args], cwd=root, capture_output=True,
                        text=True, timeout=600)
    text = cp.stdout
    out: dict[tuple[str, str], bool] = {}
    problem = None
    in_summary = False
    for line in text.splitlines():
        if line.startswith("Test Summary"):
            in_summary = True
            continue
        if not in_summary:
            continue
        if line.startswith("Error Summary"):
            break
        m = re.match(r"^(\S+) \.\.\. \d+ solutions", line)
        if m:
            problem = m.group(1)
            continue
        m = re.match(r"^  (\S+)\s+(OK|FAIL)\b", line)
        if m and problem:
            out[(problem, m.group(1))] = m.group(2) == "OK"
    assert out, f"could not parse Rime output:\n{text[-3000:]}\n{cp.stderr[-2000:]}"
    return out
