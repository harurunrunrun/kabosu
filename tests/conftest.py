from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from kabosu.build.output import OutputLayout
from kabosu.cli.main import main
from kabosu.config.loader import load_project
from kabosu.toolchains.toolchain import load_toolchain

ROOT = Path(__file__).resolve().parent.parent


def write_script(path: Path, body: str) -> list[str]:
    """Write a Python helper program and return its argv."""
    path.write_text(body)
    return [sys.executable, str(path)]


@pytest.fixture
def py(tmp_path: Path):
    def make(name: str, body: str) -> list[str]:
        return write_script(tmp_path / name, body)

    return make


requires_gxx = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed")
requires_rime = pytest.mark.skipif(shutil.which("rime") is None, reason="rime not installed")


DEMO_KINDS = ("checker", "interactive", "multi-pass", "multi-process", "run-twice")


@pytest.fixture(scope="session")
def demo(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("judges") / "demo"
    assert main(["init", str(root), "--id", "demo"]) == 0
    for k in DEMO_KINDS:
        assert main(["add", str(root), "problem", k, "--kind", k]) == 0
    project = load_project(root)
    layout = OutputLayout(project.output_dir)
    layout.ensure()
    return project, layout, load_toolchain(root)
