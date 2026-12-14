"""``kabosu export rime``: write a standalone Rime (Plus) project.

The result runs with the pinned Rime's ``build`` and ``test`` without kabosu
installed. Every testset carries:

* the verified ``.in``/``.diff`` files (``snapshot``), or the generator
  sources plus recorded arguments and seeds (``regenerable``)
* the real validators, registered as Rime validators
* ``kabosu_bridge.py`` (Rime reactive): runs the solution with the real
  limits and execution mode via the bundled engine
* ``kabosu_judge.py`` (Rime judge): comparison / checker / verdict record
* ``kabosu_prepare.py`` (Rime generator): compiles helpers, regenerates data
* ``kabosu_engine.py``: a verbatim copy of :mod:`kabosu.execution.engine`

Anything that cannot be expressed is listed in the conversion report; strict
mode fails on ``unsupported`` items.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from kabosu.build.output import OutputLayout
from kabosu.compat.rime.importer import RIME_BASELINE
from kabosu.errors import KabosuError
from kabosu.execution import engine as E
from kabosu.infrastructure.fs import atomic_write_json, sha256_file
from kabosu.judging.patterns import RIME_PREFIX
from kabosu.judging.runner import build_problem, engine_limits
from kabosu.model import ProblemSpec, ProgramSpec, ProjectSpec, SolutionSpec
from kabosu.model.conversion import ConversionReport
from kabosu.toolchains.toolchain import Toolchain, bundled_include_dir

BRIDGE_DIR = Path(__file__).resolve().parent / "bridge"
BRIDGE_FILES = ("kabosu_bridge.py", "kabosu_judge.py", "kabosu_prepare.py", "kabosu_common.py")
#: kabosu verdict -> what Rime reports for it through the bridge.
RIME_VERDICT = {"WA": "WA", "PE": "WA", "QLE": "WA", "TLE": "TLE", "MLE": "RE", "OLE": "RE",
                "RE": "RE"}
def _py(v: Any) -> str:
    """Python literal for DSL arguments (round-trips through ast.literal_eval)."""
    return repr(v)


def _rime_code_call(prog: ProgramSpec, role: str, src_name: str, extra: dict[str, Any],
                    report: ConversionReport, subject: str) -> str:
    extra = dict(extra)
    common = extra.pop("_common", [])
    if prog.language in ("c", "cxx"):
        flags = ([f"-std={prog.standard}"] if prog.standard else []) + list(prog.flags)
        prefix = prog.language
        kw: dict[str, Any] = {"src": src_name, "flags": flags}
        if role == "solution":
            # rime_plus accepts dependency= only for testset programs. Solutions are
            # compiled in <problem>/rime-out/<solution>/, so reach the project's common/.
            kw["flags"] = flags + ["-I../../../common"]
        else:
            kw["dependency"] = sorted(set(common) | {"testlib.h", "kabosu_random.hpp"})
    elif prog.language in ("python", "script"):
        prefix = "script"
        kw = {"src": src_name}
        if prog.argv:
            kw["run_flags"] = list(prog.argv)
    else:
        report.add("unsupported", subject, f"language {prog.language} is not exported")
        prefix = prog.language
        kw = {"src": src_name}
    kw.update(extra)
    args = ", ".join(f"{k}={_py(v)}" for k, v in kw.items())
    return f"{prefix}_{role}({args})"


def _copy_source(prog: ProgramSpec, dest_dir: Path, name: str, report: ConversionReport,
                 subject: str) -> str:
    """Copy a program source; Python sources get a shebang if they lack one."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / name
    data = prog.source.read_bytes()
    if prog.language == "python" and not data.startswith(b"#!"):
        data = b"#!/usr/bin/env python3\n" + data
        report.add("adapted", subject, "added '#!/usr/bin/env python3' (Rime runs scripts by "
                   "shebang)")
    target.write_bytes(data)
    if prog.language in ("python", "script"):
        target.chmod(0o755)
    for dep in prog.dependencies:
        if dep.is_file():
            shutil.copy2(dep, dest_dir / dep.name)
    return name


def _expectation_lines(sol: SolutionSpec, report: ConversionReport, subject: str
                       ) -> tuple[dict[str, Any], list[str]]:
    exp = sol.expectation
    kw: dict[str, Any] = {}
    lines: list[str] = []
    if exp.score is not None:
        lines.append(f"expected_score({exp.score})")
    if exp.result == "accepted":
        if exp.score is not None:
            kw["challenge_cases"] = []
        return kw, lines
    mapped = sorted({RIME_VERDICT[v] for v in exp.verdicts}, key=("WA", "TLE", "RE").index)
    if any(RIME_VERDICT[v] != v for v in exp.verdicts):
        report.add("adapted", subject, "Rime has no PE/QLE/MLE/OLE verdicts; expected "
                   f"{list(exp.verdicts)} become {mapped}")
    restrict = mapped != ["WA", "TLE", "RE"]
    patterns = []
    for p in exp.cases:
        patterns.append(p[len(RIME_PREFIX):] if p.startswith(RIME_PREFIX) else p + ".in")
    if exp.match == "any":
        kw["challenge_cases"] = patterns
        if restrict:
            lines.append(f"expected_verdicts([{', '.join(mapped)}])")
            if patterns:
                report.add("adapted", subject, "Rime Plus treats expected_verdicts with "
                           "challenge cases as 'every selected case'; kabosu 'any' semantics "
                           "cannot be expressed exactly")
    else:
        kw["challenge_cases"] = patterns or ["*"]
        lines.append(f"expected_verdicts([{', '.join(mapped)}])")
        report.add("adapted", subject, "'all' is expressed with Rime Plus expected_verdicts; "
                   "Rime's result depends on case order when a selected case passes")
    return kw, lines


def _outer_time_limit(problem: ProblemSpec) -> float:
    wall = engine_limits(problem).effective_wall() or problem.limits.time_seconds
    stages = {"batch": 1, "interactive": 1, "multi-pass": problem.judge.max_passes,
              "multi-process": 1, "run-twice": 2}[problem.judge.mode]
    return round(stages * (wall + 2.0) + 5.0, 1)


GENERATED = "# Generated by kabosu"
RIME_TESTSET = "rime-tests"
TESTSET_MARKER = ".kabosu-generated"


def _write_generated(path: Path, text: str) -> None:
    """Write a Rime config file, never overwriting one kabosu did not generate."""
    if path.exists() and not path.read_text(encoding="utf-8", errors="replace").startswith(
            GENERATED):
        raise KabosuError(f"{path} exists and was not generated by kabosu", file=path,
                          hint="this directory already holds a Rime project; use it with "
                               "--config-mode rime")
    path.write_text(text, encoding="utf-8")


def _check_layout(project: ProjectSpec, problem: ProblemSpec) -> None:
    """Rime finds problems, solutions and testsets only as direct subdirectories."""
    pdir = problem.directory
    if pdir.parent != project.root or pdir.name != problem.id:
        raise KabosuError(f"problem {problem.id!r} must be the directory "
                          f"{project.root / problem.id} for Rime", problem=problem.id,
                          hint="Rime loads problems from direct subdirectories of PROJECT")
    for sol in problem.solutions:
        sdir = sol.config_path.parent if sol.config_path else sol.program.source.parent
        if sdir.parent != pdir or sdir.name != sol.id:
            raise KabosuError(f"solution {sol.id!r} must be the directory {pdir / sol.id} "
                              "for Rime", problem=problem.id,
                              hint="Rime loads solutions from direct subdirectories of PROBLEM")
    for ts in problem.testsets:
        if ts.directory.name == RIME_TESTSET:
            raise KabosuError(f"testset directory name {RIME_TESTSET!r} is reserved",
                              problem=problem.id)
        if (ts.directory / "TESTSET").exists():
            raise KabosuError(f"{ts.directory / 'TESTSET'} already exists", problem=problem.id,
                              hint="Rime allows one testset per problem")


def export_rime(project: ProjectSpec, layout: OutputLayout, toolchain: Toolchain, *,
                mode: str = "snapshot", problem_ids: list[str] | None = None,
                strict: bool = True) -> ConversionReport:
    """Write Rime configuration into the project directory itself.

    The native configuration stays untouched; both formats coexist, and
    ``default_config_mode`` picks the one kabosu uses by default.
    """
    if mode not in ("snapshot", "regenerable"):
        raise KabosuError(f"unknown export mode {mode!r}", hint="snapshot or regenerable")
    root = project.root
    report = ConversionReport(target="rime", output=root, mode=mode, strict=strict)
    selected = [p for p in project.problems if problem_ids is None or p.id in problem_ids]
    for p in selected:
        _check_layout(project, p)
    common = root / "common"
    common.mkdir(exist_ok=True)
    inc = bundled_include_dir()
    for header in ("testlib.h", "kabosu_random.hpp", "testlib.LICENSE"):
        if (inc / header).exists() and not (common / header).exists():
            shutil.copy2(inc / header, common / header)
    common_files = sorted(f.name for f in common.iterdir() if f.is_file())
    project_lines = [f"{GENERATED} from project {project.id!r} (Rime baseline "
                     f"{RIME_BASELINE[:7]}).", "use_plugin('rime_plus')"]
    if project.wikify is not None:
        w = project.wikify
        project_lines.insert(1, "import os")
        project_lines.append("use_plugin('wikify_full')" if w.style == "full"
                             else "use_plugin('wikify')")
        report.add("preserved", "wikify", f"wikify_config for {w.page!r}; credentials are "
                   "read from KABOSU_WIKI_USERNAME / KABOSU_WIKI_PASSWORD")
    project_lines.append("project(library_dir='common', required_rime_plus_version='1.0.0')")
    if project.wikify is not None:
        w = project.wikify
        project_lines.append(
            f"wikify_config(url={_py(w.url)}, page={_py(w.page)}, encoding={_py(w.encoding)}, "
            f"auth_realm={_py(w.auth_realm)}, "
            "auth_username=os.environ.get('KABOSU_WIKI_USERNAME'), "
            "auth_password=os.environ.get('KABOSU_WIKI_PASSWORD'))")
    _write_generated(root / "PROJECT", "\n".join(project_lines) + "\n")
    _pin_native(project)

    manifest_problems = []
    # Rime sorts problems by problem(id=...) and fails when only some have one,
    # so every exported problem gets an id that keeps the contest order.
    all_labelled = all(p.label for p in project.problems) and \
        [p.label for p in project.problems] == sorted(p.label or "" for p in project.problems)
    if not all_labelled:
        report.add("adapted", "problem order",
                   "Rime orders problems by id; ids 01, 02, ... encode the contest order")
    for index, problem in enumerate(project.problems, start=1):
        if problem not in selected:
            continue
        rime_id = str(problem.label) if all_labelled else f"{index:02d}"
        manifest_problems.append(_export_problem(project, problem, layout, toolchain,
                                                 mode, report, common_files, rime_id))
    layout.area("reports").mkdir(parents=True, exist_ok=True)
    atomic_write_json(layout.area("reports", "export-rime.json"), {
        "format": "rime", "rime_baseline": RIME_BASELINE, "mode": mode,
        "engine_version": E.ENGINE_VERSION, "project": project.id,
        "problems": manifest_problems, "report": report.to_json()})
    return report


def _pin_native(project: ProjectSpec) -> None:
    """Keep kabosu on the native config now that a PROJECT file sits next to it."""
    cfg = project.config_path
    if cfg is None or cfg.name not in ("kabosu.toml", "kabosu.json"):
        return
    if cfg.suffix == ".toml":
        import tomlkit

        doc = tomlkit.parse(cfg.read_text(encoding="utf-8"))
        if "default_config_mode" not in doc:
            doc["default_config_mode"] = "native"
            cfg.write_text(tomlkit.dumps(doc), encoding="utf-8")
    else:
        data = json.loads(cfg.read_text(encoding="utf-8"))
        if "default_config_mode" not in data:
            data["default_config_mode"] = "native"
            cfg.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")


def _export_problem(project: ProjectSpec, problem: ProblemSpec, layout: OutputLayout,
                    toolchain: Toolchain, mode: str, report: ConversionReport,
                    common_files: list[str], rime_id: str) -> dict[str, Any]:
    pb = build_problem(project, problem, layout, toolchain)
    pdir = problem.directory
    subj = problem.id
    if len(problem.testsets) > 1:
        report.add("unsupported", subj, "Rime supports one testset per problem")
    outer = _outer_time_limit(problem)
    pkw: dict[str, Any] = {"time_limit": outer, "title": problem.title, "id": rime_id}
    if problem.reference_solution:
        pkw["reference_solution"] = problem.reference_solution
    if project.wikify is not None:
        pkw["wiki_name"] = problem.wiki.page or problem.title
        pkw["assignees"] = list(problem.wiki.assignees)
        pkw["need_custom_judge"] = problem.wiki.requires_custom_judge
    _write_generated(pdir / "PROBLEM",
                     f"{GENERATED}. time_limit is the outer budget for the bridge; the real\n"
                     f"# limit ({problem.limits.time_seconds}s per run) is enforced by "
                     "kabosu_bridge.py.\n"
                     "problem(" + ", ".join(f"{k}={_py(v)}" for k, v in pkw.items()) + ")\n")
    report.add("adapted", f"{subj}: limits",
               f"time {problem.limits.time_seconds}s/memory {problem.limits.memory_mib}MiB/"
               f"output {problem.limits.output_mib}MiB enforced per run by the bridge; Rime "
               f"time_limit set to the outer budget {outer}s")
    # Solutions: SOLUTION next to the native config, same source file.
    for sol in problem.solutions:
        sdir = pdir / sol.id
        src = sol.program.source
        name = str(src.relative_to(sdir)) if src.is_relative_to(sdir) else src.name
        if not src.is_relative_to(sdir):
            raise KabosuError(f"solution {sol.id!r}: source must be inside {sdir}",
                              problem=problem.id)
        if sol.program.language == "python" and not src.read_bytes().startswith(b"#!"):
            report.add("unsupported", f"{subj}/{sol.id}",
                       "Rime runs scripts through their shebang; add '#!/usr/bin/env python3'")
        kw, lines = _expectation_lines(sol, report, f"{subj}/{sol.id}")
        call = _rime_code_call(sol.program, "solution", name, kw, report, f"{subj}/{sol.id}")
        _write_generated(sdir / "SOLUTION", f"{GENERATED}.\n" + "\n".join([call, *lines])
                         + "\n")
    # Testset
    hashes: dict[str, dict[str, str]] = {}
    if not problem.testsets:
        report.add("preserved", subj, "no testset")
        return {"id": problem.id, "testset": None}
    ts_spec = problem.testsets[0]
    ts = next(t for t in pb.testsets if t.testset_id == ts_spec.id)
    tdir = pdir / RIME_TESTSET
    if tdir.exists():
        if not (tdir / TESTSET_MARKER).exists():
            raise KabosuError(f"{tdir} exists and was not generated by kabosu", file=tdir)
        shutil.rmtree(tdir)
    tdir.mkdir()
    (tdir / TESTSET_MARKER).write_text(f"generated by kabosu export rime ({mode})\n")
    lines = [f"{GENERATED}.", "script_generator(src='kabosu_prepare.py')"]
    for v in ts_spec.validators:
        name = _copy_source(v, tdir, f"validator_{v.id}{v.source.suffix}", report,
                            f"{subj}: validator {v.id}")
        lines.append(_rime_code_call(v, "validator", name, {"_common": common_files}, report,
                                     f"{subj}: validator {v.id}"))
    lines.append("script_judge(src='kabosu_judge.py')")
    lines.append("script_reactive(src='kabosu_bridge.py')")
    for st in ts_spec.subtasks:
        pats = [p[len(RIME_PREFIX):] if p.startswith(RIME_PREFIX) else p + ".in"
                for p in st.cases]
        lines.append(f"subtask_testset(name={_py(st.id)}, score={st.score}, "
                     f"input_patterns={_py(pats)})")
    (tdir / "TESTSET").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for f in BRIDGE_FILES:
        shutil.copy2(BRIDGE_DIR / f, tdir / f)
        if not f.endswith("common.py"):
            (tdir / f).chmod(0o755)
    shutil.copy2(Path(E.__file__), tdir / "kabosu_engine.py")
    j = problem.judge
    lim = engine_limits(problem)
    programs: dict[str, Any] = {}

    def helper(name: str, prog: ProgramSpec | None) -> None:
        if prog is None:
            return
        fname = _copy_source(prog, tdir, f"{name}{prog.source.suffix}", report,
                             f"{subj}: {name}")
        programs[name] = {"language": prog.language, "source": fname,
                          "standard": prog.standard, "flags": list(prog.flags),
                          "argv": list(prog.argv)}
        if prog.language not in ("c", "cxx", "python"):
            report.add("unsupported", f"{subj}: {name}", f"helper language {prog.language}")

    helper("checker", j.checker)
    helper("interactor", j.interactor)
    helper("manager", j.manager)
    helper("transformer", j.transformer)
    cfg: dict[str, Any] = {
        "engine_version": E.ENGINE_VERSION, "mode": j.mode,
        "limits": {"time_s": lim.time_s, "wall_s": lim.wall_s,
                   "memory_bytes": lim.memory_bytes, "output_bytes": lim.output_bytes},
        "judge": {"comparison": j.comparison, "abs_eps": j.float_absolute_error,
                  "rel_eps": j.float_relative_error,
                  "checker_protocol": j.checker.protocol if j.checker else None},
        "max_passes": j.max_passes, "processes": j.processes,
        "interactive_passes": j.interactive_passes,
        "first_run": j.first_run, "second_run": j.second_run, "programs": programs,
    }
    if j.interactor is not None:
        cfg["interactor"] = {"protocol": j.interactor.protocol}
        if j.interactor.protocol == "kupc-reactive":
            report.add("unsupported", f"{subj}: interactor",
                       "re-exporting a KUPC reactive through the bridge is not implemented")
    if j.manager is not None:
        cfg["manager"] = {"protocol": j.manager.protocol}
    mode_detail = {"batch": "bridge batch run", "interactive": "live interactive run",
                   "multi-pass": f"DOMjudge multi-pass ({j.max_passes} passes)",
                   "multi-process": "yukicoder two-process communication",
                   "run-twice": f"run-twice ({j.first_run}/{j.second_run})"}[j.mode]
    report.add("preserved", f"{subj}: execution", f"{mode_detail} via kabosu_bridge.py")
    if j.comparison == "checker" and j.checker is not None:
        report.add("preserved", f"{subj}: checker", f"{j.checker.protocol} via kabosu_judge.py")
    elif j.mode in ("batch", "run-twice"):
        report.add("preserved", f"{subj}: comparison", j.comparison)
    if j.checker and j.checker.protocol == "testlib-checker":
        report.add("adapted", f"{subj}: checker verdicts",
                   "testlib PE is reported as WA by Rime; FAIL is a judge error")
    regen_cases = []
    generators_used: set[str] = set()
    for c in ts.cases:
        hashes[c.id] = {"in": c.input_sha256, "ans": c.answer_sha256}
        origin = c.origin
        if mode == "regenerable" and origin.get("kind") == "generated":
            regen_cases.append({"id": c.id, "generator": f"gen_{origin['generator']}",
                                "args": origin["args"], "seed": origin["seed"]})
            generators_used.add(origin["generator"])
            if j.mode == "batch":
                continue  # the answer comes from Rime's reference run (via the bridge)
            continue
        shutil.copyfile(c.input, tdir / f"{c.id}.in")
        shutil.copyfile(c.answer, tdir / f"{c.id}.diff")
        if c.comment:
            (tdir / f"{c.id}.comment").write_text(c.comment, encoding="utf-8")
    if mode == "regenerable":
        if any(g.mode == "files" for g in ts_spec.generators):
            report.add("unsupported", f"{subj}: generators",
                       "files-mode generators are exported as snapshot data only")
        for g in ts_spec.generators:
            if g.id in generators_used:
                helper(f"gen_{g.id}", g.program)
        cfg["regenerable"] = {"cases": regen_cases, "empty_answers": j.mode != "batch"}
        report.add("preserved", f"{subj}: generators",
                   f"{len(regen_cases)} cases regenerated by kabosu_prepare.py with recorded "
                   "seeds")
    else:
        for g in ts_spec.generators:
            name = _copy_source(g.program, tdir / "kabosu-generators", g.program.source.name,
                                report, f"{subj}: generator {g.id}")
            del name
        if ts_spec.generators:
            report.add("auxiliary-only", f"{subj}: generators",
                       "sources, arguments and seeds are kept in kabosu-generators/; "
                       "snapshot data is used for tests")
    if ts_spec.invalid_inputs:
        for pattern in ts_spec.invalid_inputs:
            for p in sorted(ts_spec.directory.glob(pattern)):
                shutil.copyfile(p, tdir / (p.stem + ".invalid"))
        report.add("preserved", f"{subj}: invalid inputs", "copied as *.invalid (Rime Plus)")
    (tdir / "kabosu_bridge.json").write_text(json.dumps(cfg, indent=2) + "\n",
                                             encoding="utf-8")
    report.hashes[problem.id] = hashes
    return {"id": problem.id, "testset": RIME_TESTSET, "time_limit": problem.limits.time_seconds,
            "rime_time_limit": outer, "mode": j.mode, "cases": hashes,
            "expectations": {s.id: s.expectation.__dict__ for s in problem.solutions},
            "case_sha256_of_export": {c: sha256_file(tdir / f"{c}.in")
                                      for c in hashes if (tdir / f"{c}.in").exists()}}
