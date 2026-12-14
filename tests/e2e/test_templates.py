"""init/add templates of every problem kind build and pass their tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kabosu.cli.main import main
from kabosu.config.loader import load_project
from tests.conftest import requires_gxx

KINDS = ("checker", "interactive", "multi-pass", "multi-process", "run-twice")


def _make(root: Path, fmt: str) -> Path:
    assert main(["init", str(root), "--format", fmt, "--id", "demo"]) == 0
    for k in KINDS:
        assert main(["add", str(root), "problem", k, "--kind", k]) == 0
    return root


@requires_gxx
@pytest.mark.slow
def test_all_templates_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _make(tmp_path / "demo", "toml")
    capsys.readouterr()
    assert main(["test", str(root), "-j", "4", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    got = {(r["problem_id"], r["solution_id"]): r["expected"]["satisfied"]
           for r in report["results"]}
    assert len(got) == 12
    assert all(got.values()), got


def _model_view(project: object) -> object:
    """A format-independent view of the loaded model (paths made relative)."""
    from dataclasses import asdict

    root = str(project.root)  # type: ignore[attr-defined]
    data = asdict(project)  # type: ignore[call-overload]

    def norm(v: object) -> object:
        if isinstance(v, dict):
            return {k: norm(x) for k, x in v.items() if k not in ("config_path", "origin")}
        if isinstance(v, list | tuple):
            return [norm(x) for x in v]
        if isinstance(v, Path) or (isinstance(v, str) and v.startswith(root)):
            return str(v).replace(root, "<root>").replace(".json", ".X").replace(".toml", ".X")
        return v

    return norm(data)


@requires_gxx
def test_toml_and_json_give_same_model(tmp_path: Path) -> None:
    a = load_project(_make(tmp_path / "a" / "demo", "toml"))
    b = load_project(_make(tmp_path / "b" / "demo", "json"))
    va = json.dumps(_model_view(a), sort_keys=True, default=str).replace(str(tmp_path / "a"), "")
    vb = json.dumps(_model_view(b), sort_keys=True, default=str).replace(str(tmp_path / "b"), "")
    assert va == vb


def test_convert_round_trip(tmp_path: Path) -> None:
    root = _make(tmp_path / "demo", "toml")
    before = json.dumps(_model_view(load_project(root)), sort_keys=True, default=str)
    assert main(["config", "convert", str(root), "--to", "json"]) == 0
    assert not list(root.rglob("kabosu.toml"))
    after = json.dumps(_model_view(load_project(root)), sort_keys=True, default=str)
    assert before == after
