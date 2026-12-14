"""Adding an adapter from a separate distribution requires no core change."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from kabosu.errors import KabosuError
from kabosu.judges.registry import all_adapters, get_adapter
from tests.conftest import requires_gxx

PLUGIN = Path(__file__).resolve().parent.parent / "fixtures" / "plugin"


def install(tmp: Path, entries: str) -> Path:
    site = tmp / "site"
    shutil.copytree(PLUGIN, site)
    dist = site / "kabosu_example_judge-0.1.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: kabosu-example-judge\n"
                                   "Version: 0.1\n")
    (dist / "entry_points.txt").write_text(f"[kabosu.judges]\n{entries}\n")
    return site


@requires_gxx
def test_third_party_adapter(tmp_path, monkeypatch, demo, capsys) -> None:
    site = install(tmp_path, "example-judge = kabosu_example_judge:ExampleJudge")
    monkeypatch.syspath_prepend(str(site))
    adapter = get_adapter("example-judge")
    assert adapter.capabilities().formats == ("json-lines",)
    project, layout, tc = demo
    (rep,) = adapter.export(project, layout, tc, problem_ids=["aplusb"])
    assert rep.ok
    lines = rep.output.read_text().splitlines()
    assert json.loads(lines[0])["id"] == "00-sample1"
    from kabosu.cli.main import main
    assert main(["judges", "list", "--json"]) == 0
    names = [r["name"] for r in json.loads(capsys.readouterr().out)]
    assert "example-judge" in names and "domjudge" in names


def test_incompatible_version_and_duplicates(tmp_path, monkeypatch) -> None:
    site = install(tmp_path, "old-judge = kabosu_example_judge:OldJudge")
    monkeypatch.syspath_prepend(str(site))
    with pytest.raises(KabosuError, match="API version 0"):
        all_adapters()


def test_name_clash_is_an_error(tmp_path, monkeypatch) -> None:
    site = install(tmp_path, "domjudge = kabosu_example_judge:ExampleJudge")
    monkeypatch.syspath_prepend(str(site))
    with pytest.raises(KabosuError):
        all_adapters()
