from __future__ import annotations

from pathlib import Path

import pytest

from kabosu.build.output import OutputLayout
from kabosu.cli.main import main
from kabosu.config.loader import load_project
from kabosu.toolchains.toolchain import load_toolchain

KINDS = ("checker", "interactive", "multi-pass", "multi-process", "run-twice")


@pytest.fixture(scope="session")
def demo(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("judges") / "demo"
    assert main(["init", str(root), "--id", "demo"]) == 0
    for k in KINDS:
        assert main(["add", str(root), "problem", k, "--kind", k]) == 0
    project = load_project(root)
    layout = OutputLayout(project.output_dir)
    layout.ensure()
    return project, layout, load_toolchain(root)
