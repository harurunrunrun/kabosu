"""Load native JSON/TOML configuration into the typed model.

JSON and TOML are parsed into the same plain values, validated against
:mod:`kabosu.config.schema` and normalised by one code path.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kabosu.config.schema import validate_document
from kabosu.errors import ConfigError
from kabosu.model import (
    CHECKER_PROTOCOLS,
    FAILURE_VERDICTS,
    INTERACTOR_PROTOCOLS,
    MANAGER_PROTOCOLS,
    CaseSpec,
    CompileDefaults,
    DocumentsSpec,
    EditorialSpec,
    Expectation,
    GeneratorSpec,
    JudgeSpec,
    Limits,
    ProblemSpec,
    ProgramSpec,
    ProjectSpec,
    SolutionSpec,
    StatementsSpec,
    SubtaskSpec,
    TestsetSpec,
    WikifySpec,
    WikiSpec,
)
from kabosu.toolchains.languages import LANGUAGES, infer_language

CONFIG_NAMES = ("kabosu.toml", "kabosu.json")
RIME_NAMES = {"project": "PROJECT", "problem": "PROBLEM", "solution": "SOLUTION",
              "testset": "TESTSET"}


@dataclass(frozen=True)
class ConfigDocument:
    path: Path
    kind: str
    data: dict[str, Any]


def find_config_file(directory: Path) -> Path | None:
    """Return the native config file of ``directory``; error on TOML+JSON."""
    found = [directory / n for n in CONFIG_NAMES if (directory / n).is_file()]
    if len(found) > 1:
        raise ConfigError("both kabosu.toml and kabosu.json exist in the same directory",
                          file=directory,
                          hint="keep exactly one; convert with 'kabosu config convert'")
    return found[0] if found else None


def parse_file(path: Path) -> dict[str, Any]:
    text = path.read_bytes()
    if path.suffix == ".toml":
        try:
            data = tomllib.loads(text.decode("utf-8"))
        except tomllib.TOMLDecodeError as exc:
            line, col = _toml_position(str(exc))
            raise ConfigError(f"invalid TOML: {exc}", file=path, line=line, column=col) from exc
        except UnicodeDecodeError as exc:
            raise ConfigError("configuration must be UTF-8", file=path) from exc
        return data
    try:
        data = json.loads(text.decode("utf-8"), object_pairs_hook=_no_duplicates(path),
                          parse_constant=_reject_constant(path))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"invalid JSON: {exc.msg}", file=path, line=exc.lineno,
                          column=exc.colno) from exc
    if not isinstance(data, dict):
        raise ConfigError("top level must be an object", file=path)
    return data


def _toml_position(msg: str) -> tuple[int | None, int | None]:
    m = re.search(r"line (\d+), column (\d+)", msg)
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def _no_duplicates(path: Path) -> Any:
    def hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise ConfigError(f"duplicate key {k!r}", file=path, setting=k)
            out[k] = v
        return out

    return hook


def _reject_constant(path: Path) -> Any:
    def hook(name: str) -> Any:
        raise ConfigError(f"{name} is not allowed", file=path)

    return hook


def load_document(path: Path, expected_kind: str | None = None) -> ConfigDocument:
    data = parse_file(path)
    kind = validate_document(data, str(path))
    if expected_kind is not None and kind != expected_kind:
        raise ConfigError(f"expected kind {expected_kind!r}, found {kind!r}", file=path,
                          setting="kind")
    return ConfigDocument(path=path, kind=kind, data=data)


def load_dir(directory: Path, expected_kind: str) -> ConfigDocument:
    cfg = find_config_file(directory)
    if cfg is None:
        raise ConfigError(f"no kabosu.toml or kabosu.json found for {expected_kind}",
                          file=directory)
    return load_document(cfg, expected_kind)


def find_project_root(start: Path, config_mode: str | None = None) -> tuple[Path, str]:
    """Walk up from ``start``; return (root, mode) where mode is native|rime."""
    current = start.resolve()
    if current.is_file():
        current = current.parent
    for d in [current, *current.parents]:
        native = find_config_file(d)
        native_project = False
        pinned = None
        if native is not None:
            try:
                data = parse_file(native)
                native_project = data.get("kind") == "project"
                pinned = data.get("default_config_mode")
            except ConfigError:
                native_project = True  # let the real load report the problem
        rime = (d / "PROJECT").is_file()
        if native_project and rime and config_mode is None:
            if pinned not in ("native", "rime"):
                raise ConfigError(
                    "both a native project config and a Rime PROJECT exist", file=d,
                    hint="pass --config-mode native|rime, or set default_config_mode in "
                         f"{native.name if native else 'kabosu.toml'}")
            config_mode = pinned
        if native_project and config_mode in (None, "native"):
            return d, "native"
        if rime and config_mode in (None, "rime"):
            return d, "rime"
    raise ConfigError("no kabosu project found (kabosu.toml, kabosu.json or Rime PROJECT)",
                      file=start, hint="run 'kabosu init PATH' to create one")


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------


def _compile_defaults(raw: dict[str, Any]) -> dict[str, CompileDefaults]:
    out = {}
    for lang, c in raw.items():
        out[lang] = CompileDefaults(
            standard=c.get("standard"),
            flags=tuple(c["flags"]) if "flags" in c else None,
            extra_flags=tuple(c.get("extra_flags", ())),
        )
    return out


class _Context:
    def __init__(self, root: Path, project_defaults: dict[str, CompileDefaults]) -> None:
        self.root = root
        self.project_defaults = project_defaults
        common = root / "common"
        self.include_dirs: tuple[Path, ...] = (common,) if common.is_dir() else ()

    def program(self, value: Any, *, role: str, pid: str, base: Path, file: Path,
                setting: str, problem_defaults: dict[str, CompileDefaults],
                protocol: str | None = None) -> ProgramSpec:
        table: dict[str, Any] = {"source": value} if isinstance(value, str) else dict(value)
        source = (base / table["source"]).resolve()
        if not source.is_file():
            raise ConfigError(f"source file not found: {table['source']}", file=file,
                              setting=f"{setting}.source" if not isinstance(value, str)
                              else setting)
        lang = table.get("language") or infer_language(source)
        if lang is None or lang not in LANGUAGES:
            raise ConfigError(f"cannot determine language of {source.name}", file=file,
                              setting=setting, hint="set 'language' explicitly")
        info = LANGUAGES[lang]
        comp = table.get("compile", {})
        layers = [self.project_defaults.get(lang), problem_defaults.get(lang)]
        standard = comp.get("standard")
        if standard is None:
            for layer in reversed(layers):
                if layer is not None and layer.standard is not None:
                    standard = layer.standard
                    break
        if standard is None:
            standard = info.default_standard
        flags: tuple[str, ...] | None = tuple(comp["flags"]) if "flags" in comp else None
        if flags is None:
            for layer in reversed(layers):
                if layer is not None and layer.flags is not None:
                    flags = layer.flags
                    break
        if flags is None:
            flags = info.default_flags
        extra: list[str] = []
        for layer in layers:
            if layer is not None:
                extra += layer.extra_flags
        extra += comp.get("extra_flags", [])
        deps = []
        for d in table.get("dependencies", []):
            p = (base / d).resolve()
            if not p.exists():
                raise ConfigError(f"dependency not found: {d}", file=file,
                                  setting=f"{setting}.dependencies")
            deps.append(p)
        return ProgramSpec(
            role=role, id=pid, language=lang, source=source, standard=standard,
            flags=tuple(flags) + tuple(extra), argv=tuple(table.get("argv", ())),
            dependencies=tuple(deps), include_dirs=self.include_dirs,
            protocol=table.get("protocol", protocol), origin=f"{file}:{setting}")


def load_native_project(root: Path) -> ProjectSpec:
    doc = load_dir(root, "project")
    d = doc.data
    ctx = _Context(root, _compile_defaults(d.get("defaults", {})))
    problems = []
    seen: set[str] = set()
    for i, entry in enumerate(d["problems"]):
        if entry["id"] in seen:
            raise ConfigError(f"duplicate problem id {entry['id']!r}", file=doc.path,
                              setting=f"problems[{i}].id")
        seen.add(entry["id"])
        pdir = (root / entry["path"]).resolve()
        if not pdir.is_dir():
            raise ConfigError(f"problem directory not found: {entry['path']}", file=doc.path,
                              setting=f"problems[{i}].path")
        problem = _load_problem(pdir, ctx, label=entry.get("label"))
        if problem.id != entry["id"]:
            raise ConfigError(
                f"problem id mismatch: project says {entry['id']!r}, problem says "
                f"{problem.id!r}", file=problem.config_path, setting="id")
        problems.append(problem)
    docs = d.get("documents", {})
    smp = docs.get("statements_manager_project")
    wik = d.get("reports", {}).get("wikify")
    return ProjectSpec(
        id=d["id"], root=root, problems=tuple(problems),
        output_dir=(root / d.get("output_dir", "kabosu-out")).resolve(),
        master_seed=d.get("master_seed", "0000000000000000").lower(),
        toolchain_profile=d.get("toolchain_profile", "development"),
        defaults=ctx.project_defaults,
        documents=DocumentsSpec(
            statements_manager_project=(root / smp).resolve() if smp else None,
            languages=tuple(docs.get("languages", ())),
            problemset_language=docs.get("problemset_language")),
        judges={k: dict(v) for k, v in d.get("judges", {}).items()},
        wikify=WikifySpec(publisher=wik["publisher"], url=wik["url"], page=wik["page"],
                          style=wik.get("style", "summary"),
                          encoding=wik.get("encoding", "utf-8"),
                          credential_ref=wik.get("credential_ref"),
                          auth_realm=wik.get("auth_realm")) if wik else None,
        config_mode="native", config_path=doc.path)


def _load_problem(pdir: Path, ctx: _Context, label: str | None) -> ProblemSpec:
    doc = load_dir(pdir, "problem")
    d = doc.data
    f = doc.path
    pdefaults = _compile_defaults(d.get("defaults", {}))
    judge = _judge(d, ctx, pdir, f, pdefaults)
    solutions = []
    for i, rel in enumerate(d.get("solutions", [])):
        sdir = (pdir / rel).resolve()
        if not sdir.is_dir():
            raise ConfigError(f"solution directory not found: {rel}", file=f,
                              setting=f"solutions[{i}]")
        solutions.append(_load_solution(sdir, ctx, pdefaults))
    _unique([s.id for s in solutions], "solution", f)
    testsets = []
    for i, rel in enumerate(d.get("testsets", [])):
        tdir = (pdir / rel).resolve()
        if not tdir.is_dir():
            raise ConfigError(f"testset directory not found: {rel}", file=f,
                              setting=f"testsets[{i}]")
        testsets.append(_load_testset(tdir, ctx, pdefaults))
    _unique([t.id for t in testsets], "testset", f)
    ref = d.get("reference_solution")
    if ref is not None and ref not in {s.id for s in solutions}:
        raise ConfigError(f"reference solution {ref!r} is not a listed solution", file=f,
                          setting="reference_solution")
    if ref is None:
        for s in solutions:
            if s.expectation.result == "accepted":
                ref = s.id
                break
    lim = d["limits"]
    st = d.get("statements")
    wiki = d.get("wiki", {})
    return ProblemSpec(
        id=d["id"], title=d.get("title", d["id"]), directory=pdir,
        limits=Limits(time_seconds=float(lim["time_seconds"]), memory_mib=lim.get("memory_mib"),
                      output_mib=lim.get("output_mib")),
        judge=judge, solutions=tuple(solutions), testsets=tuple(testsets),
        reference_solution=ref, label=label,
        statements=StatementsSpec(provider=st["provider"], config=(pdir / st["config"]).resolve())
        if st else None,
        editorials=tuple(EditorialSpec(language=e["language"],
                                       source=(pdir / e["source"]).resolve())
                         for e in d.get("editorials", [])),
        targets={k: dict(v) for k, v in d.get("targets", {}).items()},
        wiki=WikiSpec(page=wiki.get("page"), assignees=tuple(wiki.get("assignees", ())),
                      requires_custom_judge=bool(wiki.get("requires_custom_judge", False))),
        config_path=f)


def _unique(ids: list[str], what: str, file: Path) -> None:
    seen: set[str] = set()
    for i in ids:
        if i in seen:
            raise ConfigError(f"duplicate {what} id {i!r}", file=file)
        seen.add(i)


def _judge(d: dict[str, Any], ctx: _Context, pdir: Path, f: Path,
           pdefaults: dict[str, CompileDefaults]) -> JudgeSpec:
    j = d.get("judge", {})
    e = d.get("execution", {})
    kind = j.get("kind", "batch")
    default_mode = {"batch": "batch", "interactive": "interactive"}.get(kind)
    mode = e.get("mode", default_mode)
    if mode is None:
        raise ConfigError("communication problems need execution.mode", file=f,
                          setting="execution.mode",
                          hint="one of multi-pass, multi-process, run-twice")
    allowed = {"batch": {"batch"}, "interactive": {"interactive"},
               "communication": {"multi-pass", "multi-process", "run-twice"}}[kind]
    if mode not in allowed:
        raise ConfigError(f"execution.mode {mode!r} does not fit judge.kind {kind!r}", file=f,
                          setting="execution.mode")
    comparison = j.get("comparison", "checker" if "checker" in j else "exact")
    protocol = j.get("protocol")

    def prog(key: str, role: str, proto: str | None, allowed_protocols: tuple[str, ...]
             ) -> ProgramSpec | None:
        if key not in j:
            return None
        p = ctx.program(j[key], role=role, pid=role, base=pdir, file=f, setting=f"judge.{key}",
                        problem_defaults=pdefaults, protocol=proto)
        if p.protocol is None:
            raise ConfigError(f"judge.{key} needs a protocol", file=f, setting=f"judge.{key}",
                              hint=f"one of {', '.join(allowed_protocols)}")
        if p.protocol not in allowed_protocols:
            raise ConfigError(f"unknown {role} protocol {p.protocol!r}", file=f,
                              setting=f"judge.{key}",
                              hint=f"one of {', '.join(allowed_protocols)}")
        return p

    primary = {"batch": "checker", "interactive": "interactor"}.get(kind, "manager")
    checker = prog("checker", "checker",
                   j.get("checker_protocol") or (protocol if primary == "checker" else None)
                   or "testlib-checker", CHECKER_PROTOCOLS)
    interactor = prog("interactor", "interactor",
                      j.get("interactor_protocol") or
                      (protocol if primary == "interactor" else None), INTERACTOR_PROTOCOLS)
    manager = prog("manager", "manager", protocol if primary == "manager" else None,
                   MANAGER_PROTOCOLS)
    transformer = prog("transformer", "transformer", "kabosu-run-twice-v1",
                       ("kabosu-run-twice-v1",))
    if comparison == "checker" and checker is None:
        raise ConfigError("comparison 'checker' needs judge.checker", file=f,
                          setting="judge.checker")
    if mode == "interactive" and interactor is None:
        raise ConfigError("interactive problems need judge.interactor", file=f,
                          setting="judge.interactor")
    if mode in ("multi-pass", "multi-process") and manager is None:
        raise ConfigError(f"{mode} problems need judge.manager", file=f, setting="judge.manager")
    if mode == "multi-pass" and manager is not None and \
            manager.protocol != "domjudge-validator-v9":
        raise ConfigError("multi-pass requires the domjudge-validator-v9 protocol", file=f,
                          setting="judge.protocol")
    if mode == "multi-process" and manager is not None and \
            manager.protocol != "yukicoder-communication":
        raise ConfigError("multi-process requires the yukicoder-communication protocol",
                          file=f, setting="judge.protocol")
    first = e.get("first_run", "batch")
    second = e.get("second_run", "batch")
    if mode == "run-twice":
        if "interactive" in (first, second) and interactor is None:
            raise ConfigError("an interactive run needs judge.interactor", file=f,
                              setting="judge.interactor")
    if "max_passes" in e and mode != "multi-pass":
        raise ConfigError("max_passes only applies to multi-pass", file=f,
                          setting="execution.max_passes")
    return JudgeSpec(
        kind=kind, mode=mode, comparison=comparison,
        float_absolute_error=float(j.get("float_absolute_error", 1e-9)),
        float_relative_error=float(j.get("float_relative_error", 1e-9)),
        checker=checker, interactor=interactor, manager=manager, transformer=transformer,
        max_passes=int(e.get("max_passes", 2)), processes=int(e.get("processes", 2)),
        interactive_passes=bool(e.get("interactive_passes", False)),
        first_run=first, second_run=second)


def _load_solution(sdir: Path, ctx: _Context, pdefaults: dict[str, CompileDefaults]
                   ) -> SolutionSpec:
    doc = load_dir(sdir, "solution")
    d = doc.data
    table = {k: d[k] for k in ("source", "language", "argv", "dependencies", "compile") if k in d}
    program = ctx.program(table, role="solution", pid=d["id"], base=sdir, file=doc.path,
                          setting="", problem_defaults=pdefaults)
    ex = d.get("expect", {})
    verdicts = tuple(ex.get("verdicts", FAILURE_VERDICTS))
    for v in verdicts:
        if v not in FAILURE_VERDICTS:
            raise ConfigError(f"unknown verdict {v!r}", file=doc.path, setting="expect.verdicts",
                              hint=f"one of {', '.join(FAILURE_VERDICTS)}")
    result = ex.get("result", "accepted")
    if result == "accepted" and any(k in ex for k in ("cases", "match", "verdicts")):
        raise ConfigError("cases/match/verdicts only apply to expect.result = 'rejected'",
                          file=doc.path, setting="expect")
    return SolutionSpec(
        id=d["id"], program=program,
        expectation=Expectation(result=result, cases=tuple(ex.get("cases", ())),
                                match=ex.get("match", "any"), verdicts=verdicts,
                                score=ex.get("score")),
        config_path=doc.path)


def _load_testset(tdir: Path, ctx: _Context, pdefaults: dict[str, CompileDefaults]
                  ) -> TestsetSpec:
    doc = load_dir(tdir, "testset")
    d = doc.data
    f = doc.path
    gens = []
    for i, g in enumerate(d.get("generators", [])):
        table = {k: g[k] for k in ("source", "language", "dependencies", "compile") if k in g}
        gens.append(GeneratorSpec(
            id=g["id"], mode=g.get("mode", "stdout"), args=tuple(g.get("args", ())),
            program=ctx.program(table, role="generator", pid=g["id"], base=tdir, file=f,
                                setting=f"generators[{i}]", problem_defaults=pdefaults)))
    _unique([g.id for g in gens], "generator", f)
    vals = []
    for i, v in enumerate(d.get("validators", [])):
        table = {k: v[k] for k in ("source", "language", "argv", "dependencies", "compile")
                 if k in v}
        vals.append(ctx.program(table, role="validator", pid=v["id"], base=tdir, file=f,
                                setting=f"validators[{i}]", problem_defaults=pdefaults))
    cases = []
    gen_ids = {g.id: g for g in gens}
    for i, c in enumerate(d.get("cases", [])):
        setting = f"cases[{i}]"
        has_input = "input" in c
        has_gen = "generator" in c
        if has_input == has_gen:
            raise ConfigError("a case needs exactly one of 'input' or 'generator'", file=f,
                              setting=setting)
        if has_gen:
            g = gen_ids.get(c["generator"])
            if g is None:
                raise ConfigError(f"unknown generator {c['generator']!r}", file=f,
                                  setting=f"{setting}.generator")
            if g.mode != "stdout":
                raise ConfigError("cases can only reference stdout-mode generators", file=f,
                                  setting=f"{setting}.generator")
        inp = (tdir / c["input"]).resolve() if has_input else None
        if inp is not None and not inp.is_file():
            raise ConfigError(f"input file not found: {c['input']}", file=f,
                              setting=f"{setting}.input")
        ans = (tdir / c["answer"]).resolve() if "answer" in c else None
        if ans is not None and not ans.is_file():
            raise ConfigError(f"answer file not found: {c['answer']}", file=f,
                              setting=f"{setting}.answer")
        cases.append(CaseSpec(id=c["id"], input=inp, answer=ans, generator=c.get("generator"),
                              args=tuple(c.get("args", ())), seed=c.get("seed"),
                              group=c.get("group", "secret"), comment=c.get("comment", "")))
    _unique([c.id for c in cases], "case", f)
    return TestsetSpec(
        id=d["id"], directory=tdir, cases=tuple(cases),
        static_inputs=tuple(d.get("static_inputs", ())),
        answer_extensions=tuple(d.get("answer_extensions", (".ans", ".diff"))),
        invalid_inputs=tuple(d.get("invalid_inputs", ())),
        samples=tuple(d.get("samples", ())), generators=tuple(gens), validators=tuple(vals),
        subtasks=tuple(SubtaskSpec(id=s["id"], score=int(s["score"]),
                                   cases=tuple(s.get("cases", ("*",))))
                       for s in d.get("subtasks", [])),
        config_path=f)


def load_project(start: Path, config_mode: str | None = None) -> ProjectSpec:
    """Load the project containing ``start`` (native or Rime)."""
    root, mode = find_project_root(start, config_mode)
    if mode == "native":
        return load_native_project(root)
    from kabosu.compat.rime.importer import load_rime_project

    return load_rime_project(root)
