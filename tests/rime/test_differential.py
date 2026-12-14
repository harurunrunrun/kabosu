"""kabosu and the pinned Rime agree on unmodified Rime projects."""

from __future__ import annotations

from pathlib import Path

import pytest

from kabosu.build.output import OutputLayout
from kabosu.config.loader import load_project
from kabosu.judging.runner import RunOptions, run_tests
from kabosu.toolchains.toolchain import load_toolchain
from tests.conftest import requires_gxx, requires_rime
from tests.rime.helpers import copy_fixture, rime_summary, snapshot

FIXTURES = ["upstream-example", "plus-features", "basic-features"]


def kabosu_summary(root: Path) -> dict[tuple[str, str], bool]:
    project = load_project(root)
    layout = OutputLayout(project.output_dir)
    layout.ensure()
    report = run_tests(project, layout, load_toolchain(root), RunOptions())
    assert not report.errors, report.errors
    return {(r.problem_id, r.solution_id): r.expected.satisfied and r.error is None
            for r in report.results}


@requires_gxx
@pytest.mark.parametrize("name", FIXTURES)
def test_kabosu_runs_rime_project_unmodified(tmp_path: Path, name: str) -> None:
    root = copy_fixture(name, tmp_path)
    before = snapshot(root)
    result = kabosu_summary(root)
    assert result
    assert snapshot(root) == before, "kabosu modified the Rime project"
    assert not list(root.rglob("rime-out")), "kabosu must write to kabosu-out, not rime-out"


@requires_rime
@requires_gxx
@pytest.mark.rime
@pytest.mark.parametrize("name", FIXTURES)
def test_same_verdicts_as_rime(tmp_path: Path, name: str) -> None:
    root = copy_fixture(name, tmp_path)
    expected = rime_summary(root)
    got = kabosu_summary(root)
    assert got == expected


@requires_rime
@requires_gxx
@pytest.mark.rime
@pytest.mark.parametrize("name", FIXTURES)
def test_migrated_project_keeps_verdicts(tmp_path: Path, name: str) -> None:
    from kabosu.compat.rime.migrate import migrate_rime_project

    root = copy_fixture(name, tmp_path)
    before = snapshot(root)
    expected = rime_summary(root)
    out = tmp_path / "native"
    migrate_rime_project(root, out)
    assert snapshot(root) == before or all(k.startswith(("kabosu-out", "rime-out"))
                                           for k in set(snapshot(root)) ^ set(before))
    assert not list(out.rglob("PROJECT")) and (out / "kabosu.toml").is_file()
    assert kabosu_summary(out) == expected
