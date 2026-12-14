from __future__ import annotations

from pathlib import Path

import pytest

from kabosu.compat.rime.importer import import_rime
from kabosu.errors import ConfigError, UnsupportedError
from tests.rime.helpers import copy_fixture


def test_plus_implicit_flags_are_preserved(tmp_path: Path) -> None:
    root = copy_fixture("plus-features", tmp_path)
    project, _ = import_rime(root)
    split = project.problem("split")
    ref = split.solution("reference").program
    # rime_plus prepends -std=c++11 -O2; kabosu must not switch to C++23.
    assert ref.flags[:2] == ("-std=c++11", "-O2")
    assert ref.standard is None
    checker = split.judge.checker
    assert checker is not None and checker.protocol == "testlib-checker"
    assert checker.dependencies and checker.dependencies[0].name == "testlib.h"
    assert split.testsets[0].invalid_inputs == ("*.invalid",)
    assert [s.score for s in split.testsets[0].subtasks] == [30, 70]
    wrong = split.solution("wrong-glob").expectation
    assert wrong.result == "rejected" and wrong.match == "any"
    assert wrong.cases == ("rime-input:2*", "rime-input:9*.in")
    slow = split.solution("slow").expectation
    assert slow.verdicts == ("TLE",)
    assert project.problem("react").judge.interactor.protocol == "kupc-reactive"  # type: ignore[union-attr]
    # Problems are ordered by Rime's id ("A", "B").
    assert [p.id for p in project.problems] == ["split", "react"]


def test_basic_semantics(tmp_path: Path) -> None:
    root = copy_fixture("basic-features", tmp_path)
    project, _ = import_rime(root)
    p = project.problem("sum")
    assert p.solution("ok").program.flags == ("-lm",)  # basic c default, no -O2
    e = p.solution("fails-both").expectation
    assert e.match == "all" and e.cases == ("rime-input:10-big.in", "rime-input:11-big.in")
    assert p.testsets[0].invalid_inputs == ()  # .invalid checks are a rime_plus feature
    assert p.judge.checker is not None and p.judge.checker.protocol == "rime-checker"


def test_wikify_requires_problem_fields(tmp_path: Path) -> None:
    root = copy_fixture("upstream-example", tmp_path)
    project, _ = import_rime(root)
    p = project.problems[0]
    assert p.wiki.page == "A+B" and p.wiki.assignees == ("assignee",)
    (root / "a+b" / "PROBLEM").write_text("problem(time_limit=1.0, id='A')\n")
    with pytest.raises(ConfigError, match="wiki_name"):
        import_rime(root)


def test_unknown_dsl_and_python2_are_reported(tmp_path: Path) -> None:
    root = copy_fixture("basic-features", tmp_path)
    (root / "sum" / "tests" / "TESTSET").write_text("communication(src='x.cpp')\n")
    with pytest.raises(ConfigError, match="unknown Rime DSL name"):
        import_rime(root)
    (root / "sum" / "tests" / "TESTSET").write_text("print 'hello'\n")
    with pytest.raises(ConfigError, match="Python 2"):
        import_rime(root)


def test_merged_test_is_not_silently_ignored(tmp_path: Path) -> None:
    root = copy_fixture("plus-features", tmp_path)
    ts = root / "split" / "tests" / "TESTSET"
    ts.write_text(ts.read_text() + "merged_testset(name='all', input_pattern='*.in')\n")
    with pytest.raises(UnsupportedError, match="merged_testset"):
        import_rime(root)
