"""Run solutions against built testsets and check expectations."""

from __future__ import annotations

import json
import shutil
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from kabosu.build.output import OutputLayout
from kabosu.build.programs import BuiltProgram, build_program
from kabosu.build.testsets import BuiltCase, BuiltTestset, build_testset
from kabosu.errors import KabosuError
from kabosu.execution import engine as E
from kabosu.infrastructure.fs import atomic_write_json, fingerprint, read_json
from kabosu.judging.expectations import evaluate
from kabosu.model import ProblemSpec, ProgramSpec, ProjectSpec, SolutionSpec
from kabosu.model.results import CaseResult, ExpectationResult, SolutionResult, TestRunReport
from kabosu.toolchains.toolchain import Toolchain


@dataclass
class RunOptions:
    jobs: int = 1
    use_cache: bool = True
    cache_tests: bool = False
    keep_going: bool = True
    precise: bool = False
    transcripts: bool = True


@dataclass
class JudgePrograms:
    checker: BuiltProgram | None = None
    interactor: BuiltProgram | None = None
    manager: BuiltProgram | None = None
    transformer: BuiltProgram | None = None

    def fingerprints(self) -> dict[str, str | None]:
        return {k: (v.fingerprint if v else None) for k, v in asdict_shallow(self).items()}


def asdict_shallow(obj: Any) -> dict[str, Any]:
    return {k: getattr(obj, k) for k in obj.__dataclass_fields__}


@dataclass
class ProblemBuild:
    problem: ProblemSpec
    solutions: dict[str, BuiltProgram]
    judge: JudgePrograms
    testsets: list[BuiltTestset]
    warnings: list[str] = field(default_factory=list)
    #: Solutions that failed to build (not the reference): id -> message.
    solution_errors: dict[str, str] = field(default_factory=dict)


def engine_limits(problem: ProblemSpec) -> E.Limits:
    lim = problem.limits
    return E.Limits(
        time_s=lim.time_seconds,
        wall_s=max(lim.time_seconds * 2.0, lim.time_seconds + 1.0),
        memory_bytes=lim.memory_mib * 1024 * 1024 if lim.memory_mib else None,
        output_bytes=lim.output_mib * 1024 * 1024 if lim.output_mib else None,
    )


def apply_constraints(project: ProjectSpec, problem: ProblemSpec, layout: OutputLayout
                      ) -> ProblemSpec:
    """Compile every program of the problem against its generated constraint header."""
    import dataclasses

    from kabosu.documents.build import constraint_header, with_constraints

    params = constraint_header(project, layout, problem)
    if params is None:
        return problem

    def w(spec: ProgramSpec | None) -> ProgramSpec | None:
        return None if spec is None else with_constraints(problem, spec, params)

    j = problem.judge
    judge = dataclasses.replace(j, checker=w(j.checker), interactor=w(j.interactor),
                                manager=w(j.manager), transformer=w(j.transformer))
    sols = tuple(dataclasses.replace(s, program=with_constraints(problem, s.program, params))
                 for s in problem.solutions)
    tss = tuple(dataclasses.replace(
        t, validators=tuple(with_constraints(problem, v, params) for v in t.validators),
        generators=tuple(dataclasses.replace(g, program=with_constraints(problem, g.program,
                                                                          params))
                         for g in t.generators)) for t in problem.testsets)
    return dataclasses.replace(problem, judge=judge, solutions=sols, testsets=tss)


def build_problem(project: ProjectSpec, problem: ProblemSpec, layout: OutputLayout,
                  toolchain: Toolchain, *, use_cache: bool = True,
                  only_solution: str | None = None) -> ProblemBuild:
    problem = apply_constraints(project, problem, layout)
    def prog(spec: ProgramSpec | None, role: str) -> BuiltProgram | None:
        if spec is None:
            return None
        return build_program(spec, layout.program_dir(problem.id, role, spec.id), toolchain,
                             use_cache=use_cache, problem=problem.id)

    j = problem.judge
    judge = JudgePrograms(checker=prog(j.checker, "checker"),
                          interactor=prog(j.interactor, "interactor"),
                          manager=prog(j.manager, "manager"),
                          transformer=prog(j.transformer, "transformer"))
    sols: dict[str, BuiltProgram] = {}
    errors: dict[str, str] = {}
    for s in problem.solutions:
        if only_solution is None or s.id == only_solution or s.id == problem.reference_solution:
            try:
                built = prog(s.program, "solution")
            except KabosuError as exc:
                if s.id == problem.reference_solution:
                    raise
                errors[s.id] = str(exc)
                continue
            assert built is not None
            sols[s.id] = built
    reference = sols.get(problem.reference_solution) if problem.reference_solution else None
    testsets = [build_testset(project, problem, t, layout, toolchain, use_cache=use_cache,
                              reference=reference) for t in problem.testsets]
    warnings = [w for t in testsets for w in t.warnings]
    if not problem.testsets:
        warnings.append(f"{problem.id}: no testset")
    return ProblemBuild(problem, sols, judge, testsets, warnings, errors)


def judge_config(problem: ProblemSpec, judge: JudgePrograms) -> E.JudgeConfig:
    j = problem.judge
    if j.comparison == "checker":
        assert judge.checker is not None and j.checker is not None
        return E.JudgeConfig(comparison="checker", checker_argv=list(judge.checker.run_argv),
                             checker_protocol=j.checker.protocol or "testlib-checker")
    return E.JudgeConfig(comparison=j.comparison, abs_eps=j.float_absolute_error,
                         rel_eps=j.float_relative_error)


def run_case(problem: ProblemSpec, judge: JudgePrograms, solution: BuiltProgram,
             case: BuiltCase, work: Path, *, transcripts: bool = True) -> E.Outcome:
    """Run one solution on one case according to the problem's execution mode."""
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    limits = engine_limits(problem)
    j = problem.judge
    argv = list(solution.run_argv)
    if j.mode == "batch":
        run_dir = work / "cwd"
        run_dir.mkdir()
        out = work / "output"
        v, res = E.run_batch(argv, cwd=str(run_dir), input_path=str(case.input),
                             output_path=str(out), stderr_path=str(work / "solution.stderr"),
                             limits=limits)
        if v != E.AC:
            return E.Outcome(verdict=v, processes={"solution": res})
        o = E.judge_output(judge_config(problem, judge), input_path=str(case.input),
                           output_path=str(out), answer_path=str(case.answer),
                           work_dir=str(work), source_path=str(solution.spec.source))
        o.processes["solution"] = res
        return o
    if j.mode == "interactive":
        assert judge.interactor is not None and j.interactor is not None
        proto = j.interactor.protocol or "testlib-interactor"
        if proto == "kupc-reactive":
            return _run_kupc_reactive(problem, judge, solution, case, work, argv)
        iargv = E.interactor_argv(proto, list(judge.interactor.run_argv), str(case.input),
                                  str(case.answer), str(work))
        run_dir = work / "cwd"
        run_dir.mkdir()
        return E.run_interactive(argv, solution_cwd=str(run_dir), solution_limits=limits,
                                 interactor_argv_full=iargv, interactor_protocol=proto,
                                 work_dir=str(work),
                                 transcript_path=str(work / "transcript.jsonl")
                                 if transcripts else None, case_id=case.id)
    if j.mode == "multi-pass":
        assert judge.manager is not None
        return E.run_multi_pass(argv, input_path=str(case.input), answer_path=str(case.answer),
                                work_dir=str(work), limits=limits,
                                validator_argv=list(judge.manager.run_argv),
                                max_passes=j.max_passes, interactive=j.interactive_passes,
                                case_id=case.id)
    if j.mode == "multi-process":
        assert judge.manager is not None
        return E.run_multi_process(argv, input_path=str(case.input),
                                   answer_path=str(case.answer), work_dir=str(work),
                                   limits=limits, manager_argv=list(judge.manager.run_argv),
                                   processes=j.processes, case_id=case.id)
    if j.mode == "run-twice":
        inter_argv = list(judge.interactor.run_argv) if judge.interactor else []
        inter_proto = (j.interactor.protocol if j.interactor else None) or ""
        first = E.StageSpec(kind=j.first_run, interactor_argv=inter_argv,
                            interactor_protocol=inter_proto)
        second = E.StageSpec(kind=j.second_run, interactor_argv=inter_argv,
                             interactor_protocol=inter_proto)
        return E.run_twice(argv, input_path=str(case.input), answer_path=str(case.answer),
                           work_dir=str(work), limits=limits, first=first, second=second,
                           transformer_argv=list(judge.transformer.run_argv)
                           if judge.transformer else None,
                           judge=judge_config(problem, judge), case_id=case.id)
    raise KabosuError(f"unknown execution mode {j.mode!r}", problem=problem.id)


def _run_kupc_reactive(problem: ProblemSpec, judge: JudgePrograms, solution: BuiltProgram,
                       case: BuiltCase, work: Path, argv: list[str]) -> E.Outcome:
    """Rime Plus ``kupc_reactive_runner``: the reactive program gets the
    solution command as one quoted argument, reads the test input on stdin
    and writes the output that is judged afterwards. Like Rime, the time
    limit is a wall-clock limit on the reactive program."""
    assert judge.interactor is not None
    run_dir = work / "cwd"
    run_dir.mkdir()
    out = work / "output"
    lim = problem.limits
    limits = E.Limits(wall_s=lim.time_seconds,
                      memory_bytes=lim.memory_mib * 1024 * 1024 if lim.memory_mib else None)
    cmd = "'" + " ".join(argv) + "'"
    v, res = E.run_batch(list(judge.interactor.run_argv) + [cmd], cwd=str(run_dir),
                         input_path=str(case.input), output_path=str(out),
                         stderr_path=str(work / "reactive.stderr"), limits=limits)
    if v != E.AC:
        return E.Outcome(verdict=v, processes={"reactive": res})
    o = E.judge_output(judge_config(problem, judge), input_path=str(case.input),
                       output_path=str(out), answer_path=str(case.answer), work_dir=str(work))
    o.processes["reactive"] = res
    return o


def _case_result(case: BuiltCase, o: E.Outcome) -> CaseResult:
    sol = o.processes.get("solution") or next(
        (p for k, p in o.processes.items() if k.endswith("solution")), None)
    peak = None
    times = [p.cpu_s for k, p in o.processes.items()
             if ("solution" in k or k.startswith("process")) and p.cpu_s is not None]
    mems = [p.max_rss_bytes for k, p in o.processes.items()
            if ("solution" in k or k.startswith("process")) and p.max_rss_bytes is not None]
    if mems:
        peak = max(mems)
    return CaseResult(
        case_id=case.id, verdict=o.verdict,
        time_s=max(times) if times else (sol.cpu_s if sol else None),
        memory_bytes=peak, message=o.message[-2000:], score=o.score,
        raw={k: asdict(v) for k, v in o.processes.items()}, passes=o.passes)


def run_solution_tests(project: ProjectSpec, pb: ProblemBuild, testset: BuiltTestset,
                  solution: SolutionSpec, layout: OutputLayout, opts: RunOptions
                  ) -> SolutionResult:
    problem = pb.problem
    built = pb.solutions[solution.id]
    run_root = layout.run_dir(problem.id, testset.testset_id, solution.id)
    run_root.mkdir(parents=True, exist_ok=True)
    judge_fp = pb.judge.fingerprints()
    limits = engine_limits(problem)
    exclusive = threading.Lock()

    def key(case: BuiltCase) -> str:
        return fingerprint("case-result-v1", E.ENGINE_VERSION, built.fingerprint,
                           case.input_sha256, case.answer_sha256, judge_fp,
                           asdict(limits), problem.judge.mode, problem.judge.comparison)

    def one(case: BuiltCase) -> CaseResult:
        cache_file = run_root / f"{case.id}.result.json"
        k = key(case)
        if opts.cache_tests and cache_file.is_file():
            data = read_json(cache_file)
            if data.get("key") == k:
                r = CaseResult(**data["result"])
                r.cached = True
                return r
        o = run_case(problem, pb.judge, built, case, run_root / case.id,
                     transcripts=opts.transcripts)
        r = _case_result(case, o)
        atomic_write_json(cache_file, {"key": k, "result": asdict(r)})
        return r

    cases = testset.cases
    if opts.jobs > 1 and not opts.precise:
        with ThreadPoolExecutor(max_workers=opts.jobs) as ex:
            results = list(ex.map(one, cases))
        # Re-check TLE without concurrent load, like Rime's exclusive retry.
        for i, r in enumerate(results):
            if r.verdict == "TLE" and not r.cached:
                with exclusive:
                    results[i] = one(cases[i])
    else:
        results = [one(c) for c in cases]
    verdicts = {r.case_id: r.verdict for r in results}
    subtasks = next((t.subtasks for t in problem.testsets if t.id == testset.testset_id), ())
    exp = evaluate(solution.expectation, verdicts, subtasks)
    return SolutionResult(problem.id, testset.testset_id, solution.id, exp, results)


def run_tests(project: ProjectSpec, layout: OutputLayout, toolchain: Toolchain, opts: RunOptions,
              problem_ids: list[str] | None = None, solution_id: str | None = None
              ) -> TestRunReport:
    report = TestRunReport(run_id=uuid.uuid4().hex[:12], fingerprint="")
    report.warnings.extend(toolchain.warnings)
    fps = []
    for problem in project.problems:
        if problem_ids is not None and problem.id not in problem_ids:
            continue
        try:
            pb = build_problem(project, problem, layout, toolchain, use_cache=opts.use_cache,
                               only_solution=solution_id)
        except KabosuError as exc:
            report.errors.append(str(exc))
            if not opts.keep_going:
                break
            continue
        report.warnings.extend(pb.warnings)
        for ts in pb.testsets:
            fps.append(ts.fingerprint)
            for s in problem.solutions:
                if solution_id is not None and s.id != solution_id:
                    continue
                if s.id in pb.solution_errors:
                    report.results.append(SolutionResult(
                        problem.id, ts.testset_id, s.id,
                        ExpectationResult(False, "build failed"), [], pb.solution_errors[s.id]))
                    continue
                try:
                    report.results.append(run_solution_tests(project, pb, ts, s, layout, opts))
                except KabosuError as exc:
                    report.results.append(SolutionResult(
                        problem.id, ts.testset_id, s.id,
                        ExpectationResult(False, "error"), [], str(exc)))
    report.fingerprint = fingerprint(fps)
    out = layout.area("reports", "test-results.json")
    atomic_write_json(out, report.to_json())
    hist = layout.area("reports", "runs", f"{report.run_id}.json")
    hist.parent.mkdir(parents=True, exist_ok=True)
    hist.write_text(json.dumps(report.to_json(), indent=2, ensure_ascii=False), encoding="utf-8")
    return report
