"""Generate, validate and answer test cases.

Pipeline per testset: collect static cases, run generators, validate every
input (and require invalid inputs to be rejected), produce missing answers
with the reference solution. Existing static answers are never regenerated.
Results live in ``kabosu-out/testsets/<problem>/<testset>/`` with a
manifest; per-case fingerprints avoid redoing unaffected work.
"""

from __future__ import annotations

import fnmatch
import hashlib
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kabosu.build.output import OutputLayout
from kabosu.build.programs import BuiltProgram, build_program, path_lock
from kabosu.errors import KabosuError
from kabosu.execution import engine as E
from kabosu.judging.patterns import match_case
from kabosu.infrastructure.fs import (
    atomic_write_bytes,
    atomic_write_json,
    fingerprint,
    read_json,
    sha256_file,
)
from kabosu.model import ProblemSpec, ProjectSpec, TestsetSpec
from kabosu.toolchains.toolchain import Toolchain

SEED_DOMAIN = "kabosu-seed-v1"
PLACEHOLDERS = ("seed", "seed_dec", "case_id", "problem_id", "testset_id")


def derive_seed(master: str, problem: str, generator: str, case: str) -> str:
    """16-hex-digit case seed; fixed encoding, independent of run order."""
    payload = "\0".join((SEED_DOMAIN, master.lower(), problem, generator, case))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def expand_args(args: tuple[str, ...], values: dict[str, str]) -> list[str]:
    out = []
    for a in args:
        def sub(m: re.Match[str]) -> str:
            key = m.group(1)
            if key not in values:
                raise KabosuError(f"unknown placeholder {{{key}}} in generator arguments",
                                  hint=f"allowed: {', '.join('{' + p + '}' for p in PLACEHOLDERS)}")
            return values[key]
        out.append(re.sub(r"\{([a-z_]+)\}", sub, a))
    return out


def natural_key(name: str) -> str:
    """Rime's ordering: digit runs right-aligned to width 8 with spaces."""
    return re.sub(r"\d+", lambda m: "%8s" % m.group(0), name)


@dataclass
class BuiltCase:
    id: str
    input: Path
    answer: Path
    group: str
    input_sha256: str
    answer_sha256: str
    origin: dict[str, Any]
    comment: str = ""
    subtasks: list[str] = field(default_factory=list)


@dataclass
class BuiltTestset:
    problem_id: str
    testset_id: str
    directory: Path
    cases: list[BuiltCase]
    invalid_checked: list[str]
    fingerprint: str
    programs: dict[str, BuiltProgram]
    warnings: list[str] = field(default_factory=list)

    def case(self, case_id: str) -> BuiltCase:
        for c in self.cases:
            if c.id == case_id:
                return c
        raise KeyError(case_id)


class TestsetError(KabosuError):
    __test__ = False

    pass


def _limits_for_tools() -> E.Limits:
    return E.Limits(wall_s=600.0)


def build_testset(project: ProjectSpec, problem: ProblemSpec, testset: TestsetSpec,
                  layout: OutputLayout, toolchain: Toolchain, *, use_cache: bool = True,
                  reference: BuiltProgram | None = None) -> BuiltTestset:
    out = layout.testset_dir(problem.id, testset.id)
    with path_lock(out):
        return _build(project, problem, testset, layout, toolchain, out, use_cache, reference)


def _build(project: ProjectSpec, problem: ProblemSpec, testset: TestsetSpec,
           layout: OutputLayout, toolchain: Toolchain, out: Path, use_cache: bool,
           reference: BuiltProgram | None) -> BuiltTestset:
    def prog(spec: Any, role: str) -> BuiltProgram:
        return build_program(spec, layout.program_dir(problem.id, role, spec.id), toolchain,
                             use_cache=use_cache, problem=problem.id)

    gens = {g.id: (g, prog(g.program, "generator")) for g in testset.generators}
    vals = [prog(v, "validator") for v in testset.validators]
    warnings: list[str] = []
    if not vals:
        warnings.append(f"{problem.id}/{testset.id}: no validator")
    manifest_path = out / "manifest.json"
    old: dict[str, Any] = {}
    if use_cache and manifest_path.is_file():
        old = {c["id"]: c for c in read_json(manifest_path).get("cases", [])}
    cases_dir = out / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)
    work = layout.work_dir("testsets", problem.id, testset.id)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    # ---- 1. collect raw inputs -------------------------------------------------
    raw: dict[str, dict[str, Any]] = {}

    def add(cid: str, info: dict[str, Any]) -> None:
        if cid in raw:
            raise TestsetError(f"duplicate test case id {cid!r}", problem=problem.id,
                               file=testset.config_path,
                               hint="case ids come from file stems and 'cases' entries")
        raw[cid] = info

    files_gens = [(g, b) for g, b in gens.values() if g.mode == "files"]
    static_root = testset.directory
    if files_gens:
        # Legacy (Rime) semantics: generators run in a copy of the testset
        # directory and every *.in found afterwards is a test case.
        static_root = work / "files"
        shutil.copytree(testset.directory, static_root)
        for g, b in files_gens:
            res_v, res = E.run_batch(list(b.run_argv) + list(g.args), cwd=str(static_root),
                                     input_path=None, output_path=str(work / f"{g.id}.stdout"),
                                     stderr_path=str(work / f"{g.id}.stderr"),
                                     limits=_limits_for_tools())
            if res_v != E.AC:
                raise TestsetError(f"generator {g.id!r} failed ({res_v}, exit {res.exit_code}, "
                                   f"signal {res.signal})", problem=problem.id,
                                   action="generate", file=g.program.source,
                                   hint=f"stderr: {work / (g.id + '.stderr')}")
    for pattern in testset.static_inputs:
        for path in sorted(static_root.glob(pattern)):
            if not path.is_file():
                continue
            answer = None
            for ext in testset.answer_extensions:
                cand = path.with_suffix(ext)
                if cand.is_file():
                    answer = cand
                    break
            comment_file = path.with_suffix(".comment")
            add(path.stem, {"kind": "static", "input": path, "answer": answer, "group": "secret",
                            "comment": comment_file.read_text(encoding="utf-8").strip()
                            if comment_file.is_file() else ""})
    for c in testset.cases:
        if c.input is not None:
            add(c.id, {"kind": "static", "input": c.input, "answer": c.answer, "group": c.group,
                       "comment": c.comment})
        else:
            assert c.generator is not None
            g, b = gens[c.generator]
            seed = (c.seed or derive_seed(project.master_seed, problem.id, g.id, c.id)).lower()
            args = expand_args(c.args, {"seed": seed, "seed_dec": str(int(seed, 16)),
                                        "case_id": c.id, "problem_id": problem.id,
                                        "testset_id": testset.id})
            add(c.id, {"kind": "generated", "generator": b, "generator_id": g.id, "args": args,
                       "seed": seed, "answer": c.answer, "group": c.group, "comment": c.comment})

    # ---- 2. materialise inputs -------------------------------------------------
    ref_fp = reference.fingerprint if reference else None
    val_fps = [v.fingerprint for v in vals]
    built: list[BuiltCase] = []
    for cid in sorted(raw, key=natural_key):
        info = raw[cid]
        in_path = cases_dir / f"{cid}.in"
        ans_path = cases_dir / f"{cid}.ans"
        prev = old.get(cid, {})
        if info["kind"] == "static":
            src_sha = sha256_file(info["input"])
            in_fp = fingerprint("static", src_sha)
            origin: dict[str, Any] = {"kind": "static", "path": str(info["input"])}
        else:
            b = info["generator"]
            in_fp = fingerprint("generated", b.fingerprint, info["args"])
            origin = {"kind": "generated", "generator": info["generator_id"],
                      "args": info["args"], "seed": info["seed"],
                      "seed_algorithm": SEED_DOMAIN}
        if not (prev.get("input_fingerprint") == in_fp and in_path.is_file()
                and sha256_file(in_path) == prev.get("input_sha256")):
            if info["kind"] == "static":
                shutil.copyfile(info["input"], in_path)
            else:
                b = info["generator"]
                v, res = E.run_batch(list(b.run_argv) + info["args"], cwd=str(work),
                                     input_path=None, output_path=str(work / f"{cid}.in"),
                                     stderr_path=str(work / f"{cid}.gen.stderr"),
                                     limits=_limits_for_tools())
                if v != E.AC:
                    raise TestsetError(
                        f"generator {info['generator_id']!r} failed for case {cid!r} ({v})",
                        problem=problem.id, action="generate",
                        hint=f"stderr: {work / (cid + '.gen.stderr')}")
                shutil.move(str(work / f"{cid}.in"), in_path)
            prev = {}
        in_sha = sha256_file(in_path)

        # ---- 3. validate ------------------------------------------------------
        val_fp = fingerprint(in_sha, val_fps)
        if prev.get("validation_fingerprint") != val_fp:
            for vb in vals:
                log = work / f"{cid}.{vb.spec.id}.validation"
                v, res = E.run_batch(list(vb.run_argv), cwd=str(work), input_path=str(in_path),
                                     output_path=str(log), stderr_path=str(log) + ".err",
                                     limits=_limits_for_tools())
                if v != E.AC:
                    text = (log.read_text(errors="replace") +
                            Path(str(log) + ".err").read_text(errors="replace"))[-2000:]
                    raise TestsetError(
                        f"validation failed for case {cid!r} by {vb.spec.id!r} "
                        f"(exit {res.exit_code}, signal {res.signal}):\n{text}",
                        problem=problem.id, action="validate", file=in_path)

        # ---- 4. answer --------------------------------------------------------
        static_answer: Path | None = info.get("answer")
        if static_answer is not None:
            ans_fp = fingerprint("static-answer", sha256_file(static_answer))
        elif problem.judge.mode == "batch":
            if reference is None:
                raise TestsetError(f"case {cid!r} has no answer and there is no reference "
                                   "solution", problem=problem.id, action="answer",
                                   hint="set reference_solution or provide an answer file")
            ans_fp = fingerprint("reference-answer", in_sha, ref_fp)
        else:
            ans_fp = fingerprint("empty-answer")
        if not (prev.get("answer_fingerprint") == ans_fp and ans_path.is_file()
                and sha256_file(ans_path) == prev.get("answer_sha256")):
            if static_answer is not None:
                shutil.copyfile(static_answer, ans_path)
            elif ans_fp == fingerprint("empty-answer"):
                atomic_write_bytes(ans_path, b"")
            else:
                assert reference is not None
                _make_reference_answer(problem, reference, in_path, ans_path, work, cid)
        groups = "sample" if info["group"] == "sample" or any(
            fnmatch.fnmatchcase(cid, p) for p in testset.samples) else "secret"
        subtasks = [s.id for s in testset.subtasks if any(match_case(cid, p) for p in s.cases)]
        built.append(BuiltCase(
            id=cid, input=in_path, answer=ans_path, group=groups, input_sha256=in_sha,
            answer_sha256=sha256_file(ans_path), origin=origin, comment=info.get("comment", ""),
            subtasks=subtasks))
        old[cid] = {"input_fingerprint": in_fp, "validation_fingerprint": val_fp,
                    "answer_fingerprint": ans_fp}

    # ---- 5. invalid inputs must be rejected ----------------------------------
    invalid_checked = []
    for pattern in testset.invalid_inputs:
        for path in sorted(static_root.glob(pattern)):
            if not vals:
                raise TestsetError(f"invalid input {path.name} declared but no validator",
                                   problem=problem.id)
            for vb in vals:
                log = work / f"{path.name}.{vb.spec.id}.invalidation"
                v, _ = E.run_batch(list(vb.run_argv), cwd=str(work), input_path=str(path),
                                   output_path=str(log), stderr_path=str(log) + ".err",
                                   limits=_limits_for_tools())
                if v == E.AC:
                    raise TestsetError(f"validator {vb.spec.id!r} accepted invalid input "
                                       f"{path.name}", problem=problem.id, action="validate",
                                       file=path)
            invalid_checked.append(path.name)

    if not built:
        warnings.append(f"{problem.id}/{testset.id}: no test case found")
    # Remove stale case files.
    keep = {f"{c.id}.in" for c in built} | {f"{c.id}.ans" for c in built}
    for f in cases_dir.iterdir():
        if f.name not in keep:
            f.unlink()
    fp = fingerprint("testset-v1", [(c.id, c.input_sha256, c.answer_sha256, c.group)
                                    for c in built])
    atomic_write_json(out / "manifest.json", {
        "problem": problem.id, "testset": testset.id, "fingerprint": fp,
        "cases": [{
            "id": c.id, "group": c.group, "input_sha256": c.input_sha256,
            "answer_sha256": c.answer_sha256, "origin": c.origin, "comment": c.comment,
            "subtasks": c.subtasks, **old[c.id]} for c in built],
        "invalid_checked": invalid_checked,
        "validators": {v.spec.id: v.fingerprint for v in vals},
        "reference_solution": {"id": reference.spec.id, "fingerprint": reference.fingerprint}
        if reference else None,
    })
    programs = {f"generator:{k}": b for k, (_, b) in gens.items()}
    programs.update({f"validator:{v.spec.id}": v for v in vals})
    return BuiltTestset(problem.id, testset.id, out, built, invalid_checked, fp, programs,
                        warnings)


def _make_reference_answer(problem: ProblemSpec, reference: BuiltProgram, in_path: Path,
                           ans_path: Path, work: Path, cid: str) -> None:
    tl = problem.limits.time_seconds
    limits = E.Limits(time_s=max(tl * 10, 10.0), wall_s=max(tl * 20, 60.0),
                      memory_bytes=problem.limits.memory_mib * 1024 * 1024
                      if problem.limits.memory_mib else None)
    tmp = work / f"{cid}.ans.tmp"
    run_dir = work / f"{cid}.refrun"
    run_dir.mkdir(exist_ok=True)
    v, res = E.run_batch(list(reference.run_argv), cwd=str(run_dir), input_path=str(in_path),
                         output_path=str(tmp), stderr_path=str(work / f"{cid}.ref.stderr"),
                         limits=limits)
    if v != E.AC:
        raise TestsetError(f"reference solution {reference.spec.id!r} failed on case {cid!r} "
                           f"({v})", problem=problem.id, action="answer",
                           hint=f"stderr: {work / (cid + '.ref.stderr')}")
    shutil.move(str(tmp), ans_path)
