from __future__ import annotations

import dataclasses

import pytest

from kabosu.judges.domjudge import DomjudgeAdapter
from kabosu.judges.upload import run_upload
from kabosu.model import DocumentsSpec
from tests.conftest import requires_gxx
from tests.judges.fake_servers import FakeDomjudge

PROBLEMS = ["aplusb", "checker"]


@pytest.fixture
def setup(demo, tmp_path, monkeypatch):
    project, layout, tc = demo
    monkeypatch.setenv("KABOSU_TEST_DJ", "admin:secret")
    pdf = layout.area("problemset", "ja", "problemset.pdf")
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF-1.4 fake problem set\n")
    with FakeDomjudge() as server:
        proj = dataclasses.replace(
            project, documents=DocumentsSpec(languages=("ja",), problemset_language="ja"),
            judges={"dj": {"adapter": "domjudge", "api_base_url": server.url + "/api/v4",
                           "contest_id": "c1", "credential_ref": "env:KABOSU_TEST_DJ"}})
        import shutil
        shutil.rmtree(layout.area("uploads"), ignore_errors=True)
        yield proj, layout, tc, server


def upload(setup, **kw):
    proj, layout, tc, _ = setup
    args = dict(problem_ids=PROBLEMS, dry_run=False, non_interactive=True, target_name=None,
                problemset=True, skip_tests=True)
    args.update(kw)
    return run_upload(DomjudgeAdapter(), proj, layout, tc, **args)


@requires_gxx
def test_dry_run_changes_nothing(setup) -> None:
    res = upload(setup, dry_run=True)
    server = setup[3]
    assert res.ok and res.dry_run
    assert [o.action for o in res.plan.operations] == ["create", "create", "upload"]
    assert server.posts == 0 and server.problemset is None


@requires_gxx
def test_upload_then_rerun_is_idempotent(setup) -> None:
    server = setup[3]
    res = upload(setup)
    assert res.ok, res.render()
    assert set(server.problems) == {"aplusb", "checker"}
    # Jury solutions are not auto-submitted by the sync package.
    assert server.problems["aplusb"]["submissions"] == []
    assert server.problemset == b"%PDF-1.4 fake problem set\n"
    assert "readback-verified" in res.verification
    assert res.receipt is not None and res.receipt.is_file()
    posts = server.posts
    again = upload(setup)
    assert again.ok
    assert server.posts == posts  # nothing re-sent
    assert {r["status"] for r in again.results} == {"skipped"}


@requires_gxx
def test_case_removal_syncs_full_package(setup) -> None:
    proj, layout, tc, server = setup
    assert upload(setup).ok
    full = set(server.problems["aplusb"]["cases"])
    # Remove one local case by pruning the built package before upload.
    pkg = layout.area("packages", "domjudge")
    rep = DomjudgeAdapter().export_problem(proj, proj.problem("aplusb"), layout, tc)
    assert rep.ok
    import zipfile
    src = pkg / "aplusb.upload.zip"
    with zipfile.ZipFile(src) as zf:
        names = zf.namelist()
        data = {n: zf.read(n) for n in names}
    victim = "data/secret/random-05"
    with zipfile.ZipFile(src, "w") as zf:
        for n, d in data.items():
            if not n.startswith(victim):
                zf.writestr(n, d)
    from kabosu.judges import upload as U
    plan_ctx = None  # use the lower-level API to skip re-export
    del plan_ctx
    adapter = DomjudgeAdapter()
    ctx = U.UploadContext(proj, layout, tc, "dj", proj.judges["dj"], ["aplusb"],
                          layout.area("uploads", "dj"))
    plan = adapter.plan_upload(ctx)
    assert [o.action for o in plan.operations] == ["update"]
    res = U.UploadResult("domjudge", "dj", plan.remote, False, plan)
    adapter.apply_upload(ctx, plan, res)
    assert res.ok, res.render()
    assert server.problems["aplusb"]["cases"] == full - {victim + ".in"}


@requires_gxx
def test_unmanaged_remote_problem_is_not_overwritten(setup) -> None:
    proj, layout, tc, server = setup
    server.problems["aplusb"] = {"cases": {"data/secret/handmade.in"}, "submissions": []}
    res = upload(setup)
    assert not res.ok
    assert server.problems["aplusb"]["cases"] == {"data/secret/handmade.in"}
    assert server.problemset is None  # problem set is not updated when a problem failed
    proj2 = dataclasses.replace(proj, judges={"dj": {**proj.judges["dj"],
                                                     "adopt_existing": True}})
    res2 = run_upload(DomjudgeAdapter(), proj2, layout, tc, problem_ids=PROBLEMS, dry_run=False,
                      non_interactive=True, target_name="dj", problemset=True, skip_tests=True)
    assert res2.ok, res2.render()
    assert "data/secret/handmade.in" not in server.problems["aplusb"]["cases"]


@requires_gxx
def test_rejected_import_and_lost_response(setup) -> None:
    server = setup[3]
    server.fail_next_post = "checker"
    res = upload(setup)
    assert not res.ok
    statuses = {r["subject"]: r["status"] for r in res.results}
    assert statuses["problem checker"] == "failed"
    assert statuses["problemset.pdf"] == "skipped"
    server.drop_next_post = True
    res = upload(setup, problem_ids=["checker"], problemset=False)
    assert {r["status"] for r in res.results} == {"unknown"}
    assert server.posts >= 2


@requires_gxx
def test_wrong_credentials(setup, monkeypatch) -> None:
    monkeypatch.setenv("KABOSU_TEST_DJ", "admin:wrong")
    from kabosu.errors import KabosuError
    with pytest.raises(KabosuError, match="401"):
        upload(setup)


@requires_gxx
def test_full_flow_runs_local_tests_first(setup) -> None:
    res = upload(setup, skip_tests=False, problemset=False)
    assert res.ok, res.render()
