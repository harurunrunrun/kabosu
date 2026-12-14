from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from kabosu.errors import KabosuError
from kabosu.judges.atcoder import AtCoderAdapter
from kabosu.judges.polygon import PolygonAdapter, sign
from kabosu.judges.registry import get_adapter
from kabosu.judges.upload import run_upload
from kabosu.judges.yukicoder import YukicoderAdapter
from tests.conftest import requires_gxx
from tests.judges.fake_servers import FakePolygon, FakeYukicoder


def with_targets(project, pid: str, target: str, values: dict):
    problems = tuple(dataclasses.replace(p, targets={**p.targets, target: values})
                     if p.id == pid else p for p in project.problems)
    return dataclasses.replace(project, problems=problems)


# ------------------------------------------------------------------ yukicoder

@requires_gxx
def test_yukicoder_sync(demo, monkeypatch) -> None:
    project, layout, tc = demo
    shutil.rmtree(layout.area("uploads"), ignore_errors=True)
    monkeypatch.setenv("KABOSU_TEST_YK", "ypt_test")
    with FakeYukicoder() as server:
        server.add_problem("123")
        server.problems["123"]["in"]["stale.txt"] = b"old\n"
        proj = with_targets(project, "checker", "yukicoder", {"problem_id": "123"})
        proj = dataclasses.replace(proj, judges={"yk": {
            "adapter": "yukicoder", "api_base_url": server.url + "/api",
            "credential_ref": "env:KABOSU_TEST_YK", "lang_ids": {"cxx": "cpp23"},
            "poll_seconds": 0.01}})
        kw = dict(problem_ids=["checker"], dry_run=False, non_interactive=True,
                  target_name=None, skip_tests=True)
        res = run_upload(YukicoderAdapter(), proj, layout, tc, **kw)
        # An unmanaged remote file blocks deletion unless adopted.
        assert not res.ok and any(r["status"] == "failed" and "in files" in r["subject"]
                                  for r in res.results)
        proj = dataclasses.replace(proj, judges={"yk": {**proj.judges["yk"],
                                                        "adopt_existing": True}})
        res = run_upload(YukicoderAdapter(), proj, layout, tc, **kw)
        assert res.ok, res.render()
        p = server.problems["123"]
        assert "stale.txt" not in p["in"]
        assert set(p["in"]) == set(p["out"]) and "00sample1.txt" in p["in"]
        assert p["edit"]["judgeType"] == 1 and p["edit"]["timeLimitMs"] == 2000
        assert p["code"]["langId"] == "cpp23"
        assert "kabosu_testlib_main" in p["code"]["source"]
        assert p["validator"] is not None
        before = len([r for r in server.requests if r[0] == "POST"])
        res = run_upload(YukicoderAdapter(), proj, layout, tc, **kw)
        assert res.ok
        assert len([r for r in server.requests if r[0] == "POST"]) == before  # no re-upload


@requires_gxx
def test_yukicoder_rejects_submit_token(demo, monkeypatch) -> None:
    project, layout, tc = demo
    monkeypatch.setenv("KABOSU_TEST_YK", "ysb_nope")
    proj = with_targets(project, "aplusb", "yukicoder", {"problem_id": "1"})
    proj = dataclasses.replace(proj, judges={"yk": {"adapter": "yukicoder",
                                                    "credential_ref": "env:KABOSU_TEST_YK"}})
    with pytest.raises(KabosuError, match="ysb_"):
        run_upload(YukicoderAdapter(), proj, layout, tc, problem_ids=["aplusb"],
                   dry_run=True, non_interactive=True, target_name=None, skip_tests=True)


@requires_gxx
def test_yukicoder_judge_wrapper_compiles_and_maps_argv(demo, tmp_path: Path) -> None:
    project, layout, tc = demo
    rep = YukicoderAdapter().export_problem(project, project.problem("checker"), layout, tc)
    assert rep.ok, rep.render()
    src = rep.output / "judge" / "judge.cpp"
    exe = tmp_path / "judge"
    subprocess.run(["g++", "-O2", "-o", str(exe), str(src)], check=True)
    inp = tmp_path / "in"
    inp.write_text("5\n")
    ans = tmp_path / "ans"
    ans.write_text("0 5\n")
    ok = subprocess.run([str(exe), str(inp), str(ans), "src", str(tmp_path / "score")],
                        input=b"2 3\n")
    bad = subprocess.run([str(exe), str(inp), str(ans), "src", str(tmp_path / "score")],
                         input=b"2 2\n")
    assert ok.returncode == 0 and bad.returncode != 0
    assert ans.read_text() == "0 5\n"


# ------------------------------------------------------------------ polygon

def test_polygon_signature_matches_spec() -> None:
    # Worked example computed from API.md's rule: rand + sha512(rand/method?sorted#secret)
    p = sign("problem.info", {"problemId": "7"}, "KEY", "SECRET", now=1700000000, rand="abcdef")
    expected = hashlib.sha512(
        b"abcdef/problem.info?apiKey=KEY&problemId=7&time=1700000000#SECRET").hexdigest()
    assert p["apiSig"] == "abcdef" + expected
    assert p["time"] == "1700000000" and p["apiKey"] == "KEY"


@requires_gxx
def test_polygon_sync(demo, monkeypatch) -> None:
    project, layout, tc = demo
    shutil.rmtree(layout.area("uploads"), ignore_errors=True)
    monkeypatch.setenv("KABOSU_PG_KEY", "k")
    monkeypatch.setenv("KABOSU_PG_SECRET", "s")
    with FakePolygon() as server:
        proj = dataclasses.replace(project, judges={"pg": {
            "adapter": "polygon", "api_base_url": server.url + "/api", "key_ref":
            "env:KABOSU_PG_KEY", "secret_ref": "env:KABOSU_PG_SECRET", "allow_create": True,
            "poll_seconds": 0.01}})
        res = run_upload(get_adapter("codeforces"), proj, layout, tc,
                         problem_ids=["interactive"], dry_run=False, non_interactive=True,
                         target_name=None, skip_tests=True)
        assert res.ok, res.render()
        methods = [m for m, _ in server.calls]
        assert methods[0] == "problem.create"
        for m in ("problem.updateInfo", "problem.saveFile", "problem.setInteractor",
                  "problem.saveSolution", "problem.saveTest", "problem.commitChanges",
                  "problem.buildPackage", "problem.packages"):
            assert m in methods, m
        info = dict(next(p for m, p in server.calls if m == "problem.updateInfo"))
        assert info["interactive"] == "true" and info["timeLimit"] == "2000"
        tags = {p["name"]: p["tag"] for m, p in server.calls if m == "problem.saveSolution"}
        assert tags == {"reference.cpp": "MA", "wrong.cpp": "RJ"}
        assert "judge-verified" in res.verification


@requires_gxx
def test_polygon_run_twice_mapping(demo) -> None:
    project, layout, tc = demo
    p = project.problem("run-twice")
    # The template uses a transformer, which Polygon cannot express.
    assert not PolygonAdapter().export_problem(project, p, layout, tc).ok
    identity = dataclasses.replace(p, judge=dataclasses.replace(p.judge, transformer=None))
    rep = PolygonAdapter().export_problem(project, identity, layout, tc)
    assert rep.ok, rep.render()
    m = json.loads((rep.output / "kabosu-polygon.json").read_text())
    assert m["info"]["runTwice"] is True and m["info"]["interactiveSecondRun"] is False


# ------------------------------------------------------------------ atcoder

@requires_gxx
def test_atcoder_pack_and_uploader(demo, tmp_path: Path) -> None:
    project, layout, tc = demo
    rep = AtCoderAdapter().export_problem(project, project.problem("checker"), layout, tc)
    assert rep.ok, rep.render()
    assert (rep.output / "etc" / "output_checker.cpp").is_file()
    assert (rep.output / "etc" / "score.txt").read_text() == "All(100): *\n"
    assert sorted(p.name for p in (rep.output / "in").iterdir()) == \
        sorted(p.name for p in (rep.output / "out").iterdir())
    script = project.root / "tools" / "upload.sh"
    script.parent.mkdir(exist_ok=True)
    log = tmp_path / "calls.txt"
    script.write_text(f"echo \"$@\" >> {log}\n")
    proj = with_targets(project, "checker", "atcoder", {"task_id": "abc001_a"})
    proj = with_targets(proj, "aplusb", "atcoder", {"task_id": None})
    proj = dataclasses.replace(proj, judges={"ac": {
        "adapter": "atcoder", "uploader": "tools/upload.sh", "uploader_command": ["sh"]}})
    res = run_upload(AtCoderAdapter(), proj, layout, tc, problem_ids=["checker", "aplusb"],
                     dry_run=False, non_interactive=True, target_name=None, skip_tests=True)
    assert res.ok, res.render()
    assert "remote content not verified" in res.verification
    calls = log.read_text().split()
    assert calls[0] == "abc001_a" and calls[1].endswith("packages/atcoder/checker")
    assert {r["subject"]: r["status"] for r in res.results}["aplusb"] == "skipped"
