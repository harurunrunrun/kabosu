"""Rime Plus result-cache bug (bytes vs str) and kabosu's behaviour.

Rime 46b39bc stores the verdict as JSON text, then on reading calls
``.encode('ascii')`` and compares the resulting bytes with the str
``TestVerdict.msg``; the list is empty and indexing it raises IndexError.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from kabosu.cli.main import main
from tests.conftest import requires_gxx, requires_rime
from tests.rime.helpers import copy_fixture


@requires_rime
@pytest.mark.rime
def test_upstream_rime_cache_bug_reproduces(tmp_path: Path) -> None:
    root = copy_fixture("plus-features", tmp_path)
    subprocess.run(["rime", "test", "-C", "split"], cwd=root, capture_output=True, timeout=600)
    second = subprocess.run(["rime", "test", "-C", "split"], cwd=root, capture_output=True,
                            text=True, timeout=600)
    assert "IndexError" in second.stdout + second.stderr


@requires_gxx
def test_kabosu_cached_results_reload(tmp_path: Path, capsys: pytest.CaptureFixture[str]
                                      ) -> None:
    import json

    root = copy_fixture("plus-features", tmp_path)
    assert main(["test", str(root / "split"), "--cache-tests", "--json"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert main(["test", str(root / "split"), "--cache-tests", "--json"]) == 0
    second = json.loads(capsys.readouterr().out)
    assert all(c["cached"] for r in second["results"] for c in r["cases"])
    key = lambda d: sorted((r["solution_id"], r["expected"]["satisfied"],  # noqa: E731
                            tuple(c["verdict"] for c in r["cases"])) for r in d["results"])
    assert key(first) == key(second)
