from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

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
