"""Run the generated DOMjudge package programs through the judgehost ABI."""

from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from kabosu.execution import engine as E
from kabosu.judges.domjudge import DomjudgeAdapter
from tests.conftest import requires_gxx


def unpack(zip_path: Path, dest: Path) -> Path:
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(dest)
        for info in zf.infolist():
            mode = (info.external_attr >> 16) & 0o777
            if mode:
                (dest / info.filename).chmod(mode)
    return dest


def build_validator(d: Path) -> list[str]:
    subprocess.run([str(d / "build")], check=True, cwd=d)
    return [str(d / "run")]


def compare(run: list[str], inp: Path, ans: Path, team: bytes, tmp: Path) -> int:
    fb = tmp / "feedback"
    fb.mkdir(exist_ok=True)
    cp = subprocess.run(run + [str(inp), str(ans), str(fb)], input=team)
    return cp.returncode


@requires_gxx
def test_tokens_use_default_validator(demo, tmp_path: Path) -> None:
    project, layout, tc = demo
    rep = DomjudgeAdapter().export_problem(project, project.problem("aplusb"), layout, tc)
    pkg = unpack(rep.output, tmp_path / "pkg")
    assert not (pkg / "output_validators").exists()
    assert "validation" not in (pkg / "problem.yaml").read_text()


@requires_gxx
@pytest.mark.parametrize("pid,good,bad", [
    ("aplusb", b"3\n", b"3"),                # exact -> generated validator
    ("checker", b"0 5\n", b"1 5\n"),        # testlib checker -> wrapper
])
def test_output_validator_abi(demo, tmp_path: Path, pid: str, good: bytes, bad: bytes) -> None:
    import dataclasses

    project, layout, tc = demo
    problem = project.problem(pid)
    if pid == "aplusb":
        problem = dataclasses.replace(problem, judge=dataclasses.replace(problem.judge,
                                                                         comparison="exact"))
    rep = DomjudgeAdapter().export_problem(project, problem, layout, tc)
    assert rep.ok, rep.render()
    pkg = unpack(rep.output, tmp_path / "pkg")
    (vdir,) = list((pkg / "output_validators").iterdir())
    run = build_validator(vdir)
    sample = sorted((pkg / "data" / "sample").glob("*.in"))[0]
    ans = sample.with_suffix(".ans")
    assert compare(run, sample, ans, good, tmp_path) == 42
    assert compare(run, sample, ans, bad, tmp_path) == 43
    # testlib FAIL / crashes are judge errors, never WA
    if pid == "checker":
        assert compare(run, sample, tmp_path / "missing.ans", good, tmp_path) not in (42, 43)
    text = (pkg / "problem.yaml").read_text()
    assert "validation: custom" in text and "memory: 256" in text
    ini = (pkg / "domjudge-problem.ini").read_text()
    assert "timelimit = 2.0" in ini and f"externalid = {pid}" in ini


@requires_gxx
def test_input_validator_abi(demo, tmp_path: Path) -> None:
    project, layout, tc = demo
    rep = DomjudgeAdapter().export_problem(project, project.problem("aplusb"), layout, tc)
    pkg = unpack(rep.output, tmp_path / "pkg")
    (vdir,) = list((pkg / "input_validators").iterdir())
    subprocess.run([str(vdir / "build")], check=True, cwd=vdir)
    ok = subprocess.run([str(vdir / "run")], input=b"1 2\n")
    bad = subprocess.run([str(vdir / "run")], input=b"1 x\n")
    assert (ok.returncode, bad.returncode) == (42, 43)


@requires_gxx
def test_interactive_wrapper_keeps_answer(demo, tmp_path: Path) -> None:
    project, layout, tc = demo
    p = project.problem("interactive")
    rep = DomjudgeAdapter().export_problem(project, p, layout, tc)
    pkg = unpack(rep.output, tmp_path / "pkg")
    assert "validation: custom interactive" in (pkg / "problem.yaml").read_text()
    run = build_validator(pkg / "output_validators" / "kabosu_interactor")
    sample = sorted((pkg / "data" / "sample").glob("*.in"))[0]
    ans = sample.with_suffix(".ans")
    before = ans.read_bytes()
    sol = layout.program_dir("interactive", "solution", "reference") / "main.exe"
    work = tmp_path / "w"
    work.mkdir()
    fb = work / "feedback"
    fb.mkdir()
    out = E.run_interactive([str(sol)], solution_cwd=str(work), solution_limits=E.Limits(time_s=2),
                            interactor_argv_full=run + [str(sample), str(ans), str(fb)],
                            interactor_protocol="domjudge-validator-v9", work_dir=str(work))
    assert out.verdict == E.AC, out
    assert ans.read_bytes() == before
    assert (fb / "interactor_transcript.txt").exists()


@requires_gxx
def test_multipass_package_runs_like_judgedaemon(demo, tmp_path: Path) -> None:
    project, layout, tc = demo
    p = project.problem("multi-pass")
    rep = DomjudgeAdapter().export_problem(project, p, layout, tc)
    pkg = unpack(rep.output, tmp_path / "pkg")
    y = (pkg / "problem.yaml").read_text()
    assert "validation: custom multi-pass" in y and "validation_passes: 2" in y
    assert "type: pass-fail multi-pass" in y
    run = build_validator(pkg / "output_validators" / "kabosu_multipass")
    sample = sorted((pkg / "data" / "sample").glob("*.in"))[0]
    for sid, verdict in (("reference", E.AC), ("wrong", E.WA)):
        sol = layout.program_dir("multi-pass", "solution", sid) / "main.exe"
        work = tmp_path / sid
        work.mkdir()
        out = E.run_multi_pass([str(sol)], input_path=str(sample),
                               answer_path=str(sample.with_suffix(".ans")), work_dir=str(work),
                               limits=E.Limits(time_s=2), validator_argv=run, max_passes=2)
        assert out.verdict == verdict, (sid, out)


def _compile(tmp: Path, name: str, src: str) -> list[str]:
    (tmp / f"{name}.cpp").write_text(src)
    subprocess.run(["g++", "-O2", "-o", str(tmp / name), str(tmp / f"{name}.cpp")], check=True)
    return [str(tmp / name)]


def _relay_pkg(demo, tmp_path: Path, pid: str) -> tuple[Path, list[str]]:
    project, layout, tc = demo
    rep = DomjudgeAdapter().export_problem(project, project.problem(pid), layout, tc)
    assert rep.ok, rep.render()
    pkg = unpack(rep.output, tmp_path / "pkg")
    y = (pkg / "problem.yaml").read_text()
    assert "type: pass-fail interactive multi-pass" in y and "validation_passes: 2" in y
    assert "validation:" not in y  # would make DOMjudge 9.0.2 use a compare program
    return pkg, build_validator(pkg / "output_validators" / "kabosu_relay")


def _judgedaemon(run: list[str], sol: list[str], pkg: Path, tmp: Path, name: str,
                 limits: E.Limits | None = None) -> E.Outcome:
    """Run every case like DOMjudge: interactive multi-pass, 2 passes."""
    verdicts = []
    for inp in sorted((pkg / "data").rglob("*.in")):
        work = tmp / name / inp.stem
        work.mkdir(parents=True)
        out = E.run_multi_pass(sol, input_path=str(inp), answer_path=str(inp.with_suffix(".ans")),
                               work_dir=str(work), limits=limits or E.Limits(time_s=2),
                               validator_argv=run, max_passes=2, interactive=True)
        verdicts.append(out)
    worst = [o for o in verdicts if o.verdict != E.AC]
    return worst[0] if worst else verdicts[0]


MP_HANG2 = """#include <algorithm>
#include <iostream>
#include <string>
#include <unistd.h>
int main() { int r; std::string s; std::cin >> r >> s;
  if (r == 2) for (;;) pause();
  std::reverse(s.begin(), s.end()); std::cout << s << std::endl; }
"""

MP_INTERLEAVED_MANAGER = """#include <cstdio>
int main() {
  FILE* r1 = fdopen(0, "r"); FILE* w1 = fdopen(1, "w");
  FILE* r2 = fdopen(3, "r"); FILE* w2 = fdopen(4, "w");
  char buf[256];
  fputs("1 abc", w1); fputc(10, w1); fflush(w1); fscanf(r1, "%255s", buf);
  fputs("2 ", w2); fputs(buf, w2); fputc(10, w2); fflush(w2); fscanf(r2, "%255s", buf);
  fputs("again", w1); fputc(10, w1); fflush(w1);   // process 1 again, after process 2
  return 0;
}
"""


@requires_gxx
def test_multi_process_on_domjudge_relay(demo, tmp_path: Path) -> None:
    _, layout, _ = demo
    pkg, run = _relay_pkg(demo, tmp_path, "multi-process")
    sol = lambda sid: [str(layout.program_dir("multi-process", "solution", sid) / "main.exe")]  # noqa: E731
    assert _judgedaemon(run, sol("reference"), pkg, tmp_path, "ref").verdict == E.AC
    assert _judgedaemon(run, sol("wrong"), pkg, tmp_path, "wrong").verdict == E.WA
    hang = _compile(tmp_path, "hang2", MP_HANG2)
    out = _judgedaemon(run, hang, pkg, tmp_path, "hang", E.Limits(time_s=0.5, wall_s=1.5))
    assert out.verdict == E.TLE and len(out.passes) == 2   # process 1 passed, process 2 hung


@requires_gxx
def test_relay_rejects_non_sequential_protocol(demo, tmp_path: Path) -> None:
    _, layout, _ = demo
    pkg, run = _relay_pkg(demo, tmp_path, "multi-process")
    vdir = pkg / "output_validators" / "kabosu_relay"
    mgr = _compile(tmp_path, "interleaved", MP_INTERLEAVED_MANAGER)
    shutil.copy(mgr[0], vdir / "manager_bin")
    sol = [str(layout.program_dir("multi-process", "solution", "reference") / "main.exe")]
    out = _judgedaemon(run, sol, pkg, tmp_path, "inter")
    assert out.verdict == E.JUDGE_ERROR
    assert "not sequential" in (Path(tmp_path / "inter").rglob("judgemessage.txt").__next__()
                                .read_text())


@requires_gxx
def test_run_twice_on_domjudge_relay(demo, tmp_path: Path) -> None:
    _, layout, _ = demo
    pkg, run = _relay_pkg(demo, tmp_path, "run-twice")
    sol = lambda sid: [str(layout.program_dir("run-twice", "solution", sid) / "main.exe")]  # noqa: E731
    assert _judgedaemon(run, sol("reference"), pkg, tmp_path, "ref").verdict == E.AC
    assert _judgedaemon(run, sol("wrong"), pkg, tmp_path, "wrong").verdict == E.WA


@requires_gxx
def test_package_zip_is_deterministic(demo) -> None:
    project, layout, tc = demo
    a = DomjudgeAdapter().export_problem(project, project.problem("aplusb"), layout, tc)
    h1 = a.output.read_bytes()
    b = DomjudgeAdapter().export_problem(project, project.problem("aplusb"), layout, tc)
    assert b.output.read_bytes() == h1
