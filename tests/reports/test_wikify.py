from __future__ import annotations

import dataclasses

import pytest

from kabosu.errors import KabosuError
from kabosu.judging.runner import RunOptions, run_tests
from kabosu.model import WikifySpec, WikiSpec
from kabosu.reports import wikify
from tests.conftest import requires_gxx
from tests.judges.fake_servers import FakePukiwiki


@pytest.fixture
def tested(demo):
    project, layout, tc = demo
    problems = tuple(dataclasses.replace(p, title="足し算" if p.id == "aplusb" else p.title,
                                         wiki=WikiSpec(page=f"Contest/{p.id}",
                                                       assignees=("たろう", "hanako"),
                                                       requires_custom_judge=p.id == "checker"))
                     for p in project.problems)
    project = dataclasses.replace(project, problems=problems)
    rep = run_tests(project, layout, tc, RunOptions(jobs=4, cache_tests=True))
    assert rep.ok
    return project, layout, tc


@requires_gxx
def test_build_summary_and_full(tested) -> None:
    project, layout, _ = tested
    out = wikify.build(project, layout)
    summary = out["summary"].read_text()
    assert "|[[足し算>Contest/aplusb]]| たろう,hanako |" in summary
    assert "BGCOLOR(#ffffcc): 1+1" in summary  # one correct solution -> NOTBAD (Rime rule)
    assert "BGCOLOR(#ffcccc): 8" in summary    # fewer than 20 cases -> BAD
    full = out["full"].read_text()
    assert "***足し算" in full and "|CENTER:~reference " in full
    import json
    model = json.loads(out["report"].read_text())
    assert len(model["problems"][0]["cases"][0]["sha256"]) == 64


@requires_gxx
def test_stale_results_are_refused(tested) -> None:
    project, layout, tc = tested
    import json
    p = layout.area("reports", "test-results.json")
    data = json.loads(p.read_text())
    data["fingerprint"] = "0" * 64
    p.write_text(json.dumps(data))
    with pytest.raises(KabosuError, match="do not match"):
        wikify.build(project, layout)
    run_tests(project, layout, tc, RunOptions(jobs=4, cache_tests=True))


def test_escaping() -> None:
    assert wikify.esc("a|b\nc[[d]]") == "a&#x7c;b&br;c&#x5b;&#x5b;d&#x5d;&#x5d;"


@requires_gxx
@pytest.mark.parametrize("encoding", ["utf-8", "euc-jp"])
def test_publish_unchanged_conflict_auth(tested, monkeypatch, encoding) -> None:
    project, layout, _ = tested
    wikify.build(project, layout)
    import shutil
    shutil.rmtree(layout.area("uploads", "wikify"), ignore_errors=True)
    monkeypatch.setenv("KABOSU_WIKI", "user:pw")
    with FakePukiwiki(encoding=encoding, auth=("user", "pw")) as wiki:
        page = "コンテスト/状況"
        proj = dataclasses.replace(project, wikify=WikifySpec(
            publisher="pukiwiki", url=wiki.url + "/index.php", page=page, encoding=encoding,
            credential_ref="env:KABOSU_WIKI"))
        res = wikify.publish(proj, layout)
        assert res["status"] == "updated", res
        assert "足し算" in wiki.pages[page]
        assert wikify.publish(proj, layout)["status"] == "unchanged"
        assert wiki.posts == 1
        wiki.pages[page] = "someone else edited this"
        (layout.area("reports", "wikify", "summary.pukiwiki")).write_text("new report\n")
        assert wikify.publish(proj, layout)["status"] == "conflict"
        assert wiki.pages[page] == "someone else edited this"
        assert wikify.publish(proj, layout, force=True)["status"] == "updated"
        monkeypatch.setenv("KABOSU_WIKI", "user:wrong")
        assert wikify.publish(proj, layout)["status"] == "auth-failed"
