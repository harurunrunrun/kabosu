"""Read an unmodified Rime project into the kabosu model.

The Rime configuration files are executed by :mod:`kabosu.compat.rime.worker`
in a separate Python 3 process; this module maps the recorded DSL calls to
:class:`kabosu.model.ProjectSpec`. The original files are never modified and
generated files go to ``kabosu-out`` (never ``rime-out``).

Semantics follow Rime ``46b39bc``; intentional differences are listed in
``docs/rime-compatibility.md``.
"""

from __future__ import annotations

import glob as globmod
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kabosu.errors import ConfigError, UnsupportedError
from kabosu.judging.patterns import RIME_PREFIX
from kabosu.model import (
    Expectation,
    GeneratorSpec,
    JudgeSpec,
    Limits,
    MatchMode,
    ProblemSpec,
    ProgramSpec,
    ProjectSpec,
    SolutionSpec,
    SubtaskSpec,
    TestsetSpec,
    WikifySpec,
    WikiSpec,
)

RIME_BASELINE = "46b39bc451b5e3bc84d2dc83c2d16bf693ca7be4"
RIME_VERDICTS = ("WA", "TLE", "RE")
PREFIX_LANG = {"c": "c", "cxx": "cxx", "testlib": "cxx", "script": "script",
               "kotlin": "kotlin", "java": "java", "rust": "rust", "go": "go"}
UNSUPPORTED_PREFIXES = {"cs": "C# (mono)", "js": "JavaScript (node)", "hs": "Haskell (stack)"}
#: Extensions AutoCode recognises (Rime core; rime_plus adds .cpp, .js, .hs, .cs).
AUTO_EXT_BASIC = {".c": "c", ".cc": "cxx", ".cxx": "cxx", ".kt": "kotlin", ".java": "java",
                  ".rs": "rust", ".go": "go", ".sh": "script", ".pl": "script", ".py": "script",
                  ".rb": "script"}
AUTO_EXT_PLUS = {**AUTO_EXT_BASIC, ".cpp": "cxx"}


@dataclass
class RimeImport:
    raw: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)


def run_worker(root: Path) -> dict[str, Any]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    cp = subprocess.run([sys.executable, "-m", "kabosu.compat.rime.worker", str(root)],
                        capture_output=True, text=True, env=env, timeout=120)
    if cp.returncode != 0:
        raise ConfigError(f"Rime configuration worker failed:\n{cp.stderr[-3000:]}", file=root)
    data: dict[str, Any] = json.loads(cp.stdout)
    return data


def _kw(call: dict[str, Any], file: Path) -> dict[str, Any]:
    if len(call["args"]) > 1:
        raise ConfigError(f"{call['call']}(): positional arguments after the source are not "
                          "accepted by Rime either", file=file)
    return dict(call["kwargs"])


def _src(call: dict[str, Any]) -> str:
    if call["args"]:
        return str(call["args"][0])
    kw = call["kwargs"]
    return str(kw.get("src") or kw.get("src_name"))


def _effective_flags(prefix: str, kw: dict[str, Any], plus: bool) -> tuple[str, ...]:
    """Flags Rime would actually pass, including implicit plugin defaults."""
    if prefix in ("cxx", "testlib"):
        flags = list(kw.get("flags", []))
        return tuple((["-std=c++11", "-O2"] if plus else []) + flags)
    if prefix == "c":
        flags = list(kw.get("flags", ["-lm"]))
        return tuple((["-O2"] if plus else []) + flags)
    if prefix == "rust":
        return tuple((["-C", "opt-level=2"] if plus else []) + list(kw.get("flags", [])))
    if prefix == "go":
        return tuple(kw.get("flags", []))
    if prefix in ("java", "kotlin"):
        return tuple(kw.get("compile_flags", []))
    return ()


def _program(call: dict[str, Any], role: str, pid: str, base: Path, file: Path, plus: bool,
             library_dir: Path | None, imp: RimeImport) -> ProgramSpec:
    name = call["call"]
    prefix = name.rsplit("_", 1)[0]
    kw = _kw(call, file)
    src = base / _src(call)
    if prefix in UNSUPPORTED_PREFIXES:
        raise UnsupportedError(f"{UNSUPPORTED_PREFIXES[prefix]} programs are not supported",
                               file=file, setting=name)
    if prefix == "auto":
        lang = (AUTO_EXT_PLUS if plus else AUTO_EXT_BASIC).get(src.suffix)
        if lang is None:
            raise ConfigError(f"unknown code extension: {src.suffix}", file=file, setting=name)
        prefix = {"c": "c", "cxx": "cxx", "script": "script"}.get(lang, lang)
    lang = PREFIX_LANG.get(prefix)
    if lang is None:
        raise UnsupportedError(f"unknown Rime code prefix {prefix!r}", file=file, setting=name)
    if not src.is_file():
        raise ConfigError(f"source not found: {src.name}", file=file, setting=name)
    deps: list[Path] = []
    for d in kw.get("dependency", []) or []:
        if library_dir is None:
            raise ConfigError("dependency used but project(library_dir=...) is not set",
                              file=file, setting=name)
        dp = library_dir / d
        if not dp.exists():
            raise ConfigError(f"{d} is not found in {library_dir}", file=file, setting=name)
        deps.append(dp)
    run_flags = tuple(kw.get("run_flags", [])) if prefix in ("script", "java", "kotlin") else ()
    if prefix == "testlib" and kw.get("testlib"):
        deps.append(base / kw["testlib"])
    protocol = None
    if role == "checker":
        variant = kw.get("variant")
        vname = variant["name"] if isinstance(variant, dict) else None
        if prefix == "testlib" or vname == "testlib_judge_runner":
            protocol = "testlib-checker"
        elif vname == "domjudge_judge_runner":
            protocol = "domjudge-validator-v9"
        else:
            protocol = "rime-checker"
    if role == "interactor":
        variant = kw.get("variant")
        vname = variant["name"] if isinstance(variant, dict) else "kupc_reactive_runner"
        if vname == "kupc_reactive_runner":
            protocol = "kupc-reactive"
        elif vname == "domjudge_reactive_runner":
            protocol = "domjudge-validator-v9"
        else:
            raise UnsupportedError(f"reactive runner {vname!r} is not implemented by Rime "
                                   "either", file=file, setting=name)
    known = {"src", "src_name", "flags", "dependency", "variant", "challenge_cases",
             "run_flags", "compile_flags", "testlib", "encoding", "mainclass"}
    for k in kw:
        if k not in known:
            imp.warnings.append(f"{file}: {name}(): unknown argument {k!r} ignored by Rime")
    return ProgramSpec(role=role, id=pid, language=lang, source=src.resolve(), standard=None,
                       flags=_effective_flags(prefix, kw, plus), argv=run_flags,
                       dependencies=tuple(deps), protocol=protocol, origin=f"{file}:{name}")


def _expectation(sol_calls: list[dict[str, Any]], code_kw: dict[str, Any], plus: bool,
                 file: Path) -> Expectation:
    challenge = code_kw.get("challenge_cases")
    verdicts_call = [c for c in sol_calls if c["call"] == "expected_verdicts"]
    score_call = [c for c in sol_calls if c["call"] == "expected_score"]
    score = int(score_call[-1]["args"][0]) if score_call else None
    expected_verdicts = None
    if verdicts_call:
        raw = verdicts_call[-1]["args"][0] if verdicts_call[-1]["args"] else []
        expected_verdicts = tuple(v["name"] for v in raw
                                  if isinstance(v, dict) and v.get("name") != "AC")
    if challenge is None:
        return Expectation(result="accepted", score=score)
    allowed = expected_verdicts if expected_verdicts is not None else RIME_VERDICTS
    if not challenge:
        return Expectation(result="rejected", match="any", verdicts=allowed, score=score)
    if plus:
        patterns = tuple(RIME_PREFIX + p for p in challenge)
        mode: MatchMode = "all" if expected_verdicts is not None else "any"
        return Expectation(result="rejected", cases=patterns, match=mode, verdicts=allowed,
                           score=score)
    patterns = tuple(RIME_PREFIX + globmod.escape(p) for p in challenge)
    return Expectation(result="rejected", cases=patterns, match="all", verdicts=RIME_VERDICTS,
                       score=score)


def load_rime_project(root: Path) -> ProjectSpec:
    return import_rime(root)[0]


def import_rime(root: Path) -> tuple[ProjectSpec, RimeImport]:
    raw = run_worker(root)
    imp = RimeImport(raw=raw)
    if raw["errors"]:
        e = raw["errors"][0]
        raise ConfigError(e["error"], file=e.get("file"), line=e.get("line"),
                          hint=f"{len(raw['errors'])} error(s) in Rime configuration"
                          if len(raw["errors"]) > 1 else None)
    plugins = raw["plugins"]
    plus = "rime_plus" in plugins
    library_dir = None
    judges: dict[str, dict[str, Any]] = {}
    wikify = None
    for c in raw["project_calls"]:
        if c["call"] == "project":
            ld = c["kwargs"].get("library_dir") or (c["args"][0] if c["args"] else None)
            if ld:
                library_dir = (root / ld).resolve()
        elif c["call"] == "wikify_config":
            kw = dict(zip(("url", "page", "encoding", "auth_realm", "auth_username",
                           "auth_password"), c["args"], strict=False))
            kw.update(c["kwargs"])
            wikify = WikifySpec(publisher="pukiwiki", url=kw["url"], page=kw["page"],
                                style="full" if "wikify_full" in plugins else "summary",
                                encoding=kw.get("encoding", "utf-8"),
                                credential_ref="rime-config:wikify",
                                auth_realm=kw.get("auth_realm"))
        elif c["call"] == "domjudge_config":
            kw = dict(zip(("url", "contest_id", "username", "password"), c["args"],
                          strict=False))
            kw.update(c["kwargs"])
            url = str(kw["url"])
            judges["domjudge"] = {"adapter": "domjudge",
                                  "api_base_url": url.rstrip("/") + "/api/v4",
                                  "contest_id": str(kw["contest_id"]),
                                  "credential_ref": "rime-config:domjudge"}
        elif c["call"] == "atcoder_config":
            kw = dict(zip(("upload_script", "contest_url", "username", "password", "lang_ids"),
                          c["args"], strict=False))
            kw.update(c["kwargs"])
            judges["atcoder"] = {"adapter": "atcoder",
                                 "uploader": str(kw.get("upload_script")),
                                 "contest_url": kw.get("contest_url"),
                                 "lang_ids": kw.get("lang_ids"),
                                 "credential_ref": "rime-config:atcoder"}
        elif c["call"] in ("aoj_config", "hacker_rank_config"):
            imp.unsupported.append(f"{c['call']}: judge not supported by kabosu")
    problems = []
    for p in raw["problems"]:
        problems.append(_problem(p, root, plus, plugins, library_dir, imp))
    problems.sort(key=lambda pr: (pr.label or "", pr.id))
    secrets = {"project_calls": raw["project_calls"]}
    return ProjectSpec(
        id=root.resolve().name, root=root.resolve(), problems=tuple(problems),
        output_dir=(root / "kabosu-out").resolve(), judges=judges, wikify=wikify,
        config_mode="rime", config_path=root / "PROJECT",
        rime={"baseline": RIME_BASELINE, "plugins": plugins, "plus": plus,
              "library_dir": str(library_dir) if library_dir else None,
              "warnings": imp.warnings, "unsupported": imp.unsupported, "_secrets": secrets},
    ), imp


def _problem(p: dict[str, Any], root: Path, plus: bool, plugins: list[str],
             library_dir: Path | None, imp: RimeImport) -> ProblemSpec:
    pdir = Path(p["dir"])
    pfile = pdir / "PROBLEM"
    calls = [c for c in p["calls"] if c["call"] == "problem"]
    if len(calls) != 1:
        raise ConfigError("Multiple problem definitions" if calls else
                          "No problem definition found", file=pfile)
    kw = dict(zip(("time_limit", "reference_solution", "title", "id"), calls[0]["args"],
                  strict=False))
    kw.update(calls[0]["kwargs"])
    if kw.get("time_limit") is None:
        raise ConfigError("Time limit is not specified", file=pfile)
    wikify = "wikify" in plugins or "wikify_full" in plugins
    if wikify:
        for req in ("wiki_name", "assignees", "need_custom_judge"):
            if req not in kw:
                raise ConfigError(f"problem() needs {req!r} when wikify is loaded", file=pfile)
    known = {"time_limit", "reference_solution", "title", "id", "wiki_name", "assignees",
             "need_custom_judge"}
    for k in kw:
        if k not in known:
            imp.warnings.append(f"{pfile}: Unknown parameter for problem(): {k}")
    targets: dict[str, dict[str, Any]] = {}
    for c in p["calls"]:
        if c["call"] == "domjudge_config":
            d = dict(zip(("problem_file", "color"), c["args"], strict=False))
            d.update(c["kwargs"])
            targets["domjudge"] = {k: v for k, v in d.items() if v is not None}
        elif c["call"] == "atcoder_config":
            d = dict(zip(("task_id",), c["args"], strict=False))
            d.update(c["kwargs"])
            targets["atcoder"] = {"task_id": d.get("task_id")}
    # Solutions
    solutions = []
    for s in p["solutions"]:
        sdir = Path(s["dir"])
        sfile = sdir / "SOLUTION"
        code_calls = [c for c in s["calls"] if c["call"].endswith("_solution")]
        if not code_calls:
            exts = AUTO_EXT_PLUS if plus else AUTO_EXT_BASIC
            code_calls = [{"call": "auto_solution", "args": [f], "kwargs": {}}
                          for f in s["files"] if Path(f).suffix in exts]
        if len(code_calls) >= 2:
            raise ConfigError("multiple solutions", file=sfile)
        if not code_calls:
            raise ConfigError("no solution definition found", file=sfile)
        prog = _program(code_calls[0], "solution", s["name"], sdir, sfile, plus, library_dir, imp)
        exp = _expectation(s["calls"], code_calls[0]["kwargs"], plus, sfile)
        solutions.append(SolutionSpec(id=s["name"], program=prog, expectation=exp,
                                      config_path=sfile))
    # Testset
    if len(p["testsets"]) >= 2:
        raise ConfigError("Multiple testsets found", file=pdir)
    testsets = []
    judge = JudgeSpec(kind="batch", mode="batch", comparison="exact")
    for t in p["testsets"]:
        ts, judge = _testset(t, plus, library_dir, imp)
        testsets.append(ts)
    ref = kw.get("reference_solution")
    if ref is not None:
        if ref not in {s.id for s in solutions}:
            raise ConfigError(f'Reference solution "{ref}" does not exist', file=pfile)
    else:
        ref = next((s.id for s in solutions if s.expectation.result == "accepted"
                    and s.expectation.score is None), None)
    assignees = kw.get("assignees")
    if isinstance(assignees, str):
        assignees = [assignees]
    return ProblemSpec(
        id=p["name"], title=kw.get("title") or p["name"], directory=pdir.resolve(),
        limits=Limits(time_seconds=float(kw["time_limit"])), judge=judge,
        solutions=tuple(solutions), testsets=tuple(testsets), reference_solution=ref,
        label=kw.get("id"), targets=targets,
        wiki=WikiSpec(page=kw.get("wiki_name"), assignees=tuple(assignees or ()),
                      requires_custom_judge=bool(kw.get("need_custom_judge", False))),
        config_path=pfile)


def _testset(t: dict[str, Any], plus: bool, library_dir: Path | None, imp: RimeImport
             ) -> tuple[TestsetSpec, JudgeSpec]:
    tdir = Path(t["dir"])
    tfile = tdir / "TESTSET"
    gens: list[GeneratorSpec] = []
    vals: list[ProgramSpec] = []
    judges: list[ProgramSpec] = []
    reactives: list[ProgramSpec] = []
    subtasks: list[SubtaskSpec] = []
    for c in t["calls"]:
        name = c["call"]
        if name.endswith("_generator"):
            prog = _program(c, "generator", Path(_src(c)).stem, tdir, tfile, plus, library_dir,
                            imp)
            gens.append(GeneratorSpec(id=f"g{len(gens)}-{prog.id}", program=prog, mode="files"))
        elif name.endswith("_validator"):
            vals.append(_program(c, "validator", f"v{len(vals)}-{Path(_src(c)).stem}", tdir,
                                 tfile, plus, library_dir, imp))
        elif name.endswith("_judge"):
            judges.append(_program(c, "checker", "checker", tdir, tfile, plus, library_dir, imp))
        elif name.endswith("_reactive"):
            if not plus:
                raise ConfigError(f"{name} needs the rime_plus plugin", file=tfile)
            reactives.append(_program(c, "interactor", "interactor", tdir, tfile, plus,
                                      library_dir, imp))
        elif name == "subtask_testset":
            kw = dict(zip(("name", "score", "input_patterns"), c["args"], strict=False))
            kw.update(c["kwargs"])
            subtasks.append(SubtaskSpec(id=str(kw["name"]), score=int(kw.get("score", 100)),
                                        cases=tuple(RIME_PREFIX + x for x in
                                                    kw.get("input_patterns", ["*"]))))
        elif name in ("scoring_judge", "merged_testset", "icpc_merger", "gcj_merger",
                      "merged_test", "casenum_replace"):
            raise UnsupportedError(f"{name}() is recognised but not supported by kabosu yet",
                                   file=tfile, setting=name,
                                   hint="see docs/rime-compatibility.md (unsupported features)")
    if len(judges) > 1:
        raise UnsupportedError("more than one judge per testset is not supported", file=tfile)
    if len(reactives) > 1:
        raise ConfigError("Multiple reactive checkers registered.", file=tfile)
    if reactives:
        judge = JudgeSpec(kind="interactive", mode="interactive",
                          comparison="checker" if judges else "exact",
                          checker=judges[0] if judges else None, interactor=reactives[0])
    elif judges:
        judge = JudgeSpec(kind="batch", mode="batch", comparison="checker", checker=judges[0])
    else:
        judge = JudgeSpec(kind="batch", mode="batch", comparison="exact")
    ts = TestsetSpec(id=t["name"], directory=tdir.resolve(), static_inputs=("*.in",),
                     answer_extensions=(".diff",),
                     invalid_inputs=("*.invalid",) if plus else (),
                     samples=(), generators=tuple(gens), validators=tuple(vals),
                     subtasks=tuple(subtasks), config_path=tfile)
    return ts, judge
