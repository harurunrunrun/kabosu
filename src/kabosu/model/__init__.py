"""Typed, format-independent model of a kabosu project.

The model does not depend on the CLI, HTTP or any judge SDK. Both the native
JSON/TOML loader and the Rime importer produce these objects.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

ConfigMode = Literal["native", "rime"]
ExpectedResult = Literal["accepted", "rejected"]
MatchMode = Literal["any", "all"]
JudgeKind = Literal["batch", "interactive", "communication"]
ExecutionMode = Literal["batch", "interactive", "multi-pass", "multi-process", "run-twice"]
GeneratorMode = Literal["stdout", "files"]
CaseGroup = Literal["sample", "secret"]

FAILURE_VERDICTS: tuple[str, ...] = ("WA", "PE", "TLE", "MLE", "RE", "OLE", "QLE")

CHECKER_PROTOCOLS = ("rime-checker", "testlib-checker", "domjudge-validator-v9", "yukicoder-judge")
INTERACTOR_PROTOCOLS = ("testlib-interactor", "domjudge-validator-v9", "yukicoder-reactive",
                        "kupc-reactive")
MANAGER_PROTOCOLS = ("domjudge-validator-v9", "yukicoder-communication")
TRANSFORMER_PROTOCOLS = ("kabosu-run-twice-v1",)


@dataclass(frozen=True)
class ProgramSpec:
    """A program used in any role (solution, generator, checker, ...)."""

    role: str
    id: str
    language: str
    source: Path
    standard: str | None = None
    flags: tuple[str, ...] = ()
    argv: tuple[str, ...] = ()
    dependencies: tuple[Path, ...] = ()
    include_dirs: tuple[Path, ...] = ()
    env: tuple[tuple[str, str], ...] = ()
    protocol: str | None = None
    #: Where the setting came from, for error messages.
    origin: str = ""


@dataclass(frozen=True)
class Expectation:
    """What a solution is expected to do.

    ``accepted``: every case is AC.
    ``rejected`` with ``match == "any"``: at least one selected case fails
    and every failing selected case has a verdict in ``verdicts``.
    ``rejected`` with ``match == "all"``: every selected case fails with a
    verdict in ``verdicts``.
    ``cases`` are glob patterns on case IDs; empty means all cases.
    ``score`` (with subtasks) must equal the computed score.
    """

    result: ExpectedResult = "accepted"
    cases: tuple[str, ...] = ()
    match: MatchMode = "any"
    verdicts: tuple[str, ...] = FAILURE_VERDICTS
    score: int | None = None


@dataclass(frozen=True)
class SolutionSpec:
    id: str
    program: ProgramSpec
    expectation: Expectation = Expectation()
    config_path: Path | None = None


@dataclass(frozen=True)
class GeneratorSpec:
    id: str
    program: ProgramSpec
    mode: GeneratorMode = "stdout"
    #: Arguments for ``files`` mode generators (run once).
    args: tuple[str, ...] = ()


@dataclass(frozen=True)
class CaseSpec:
    """An explicitly declared test case (static or generated)."""

    id: str
    input: Path | None = None
    answer: Path | None = None
    generator: str | None = None
    args: tuple[str, ...] = ()
    seed: str | None = None
    group: CaseGroup = "secret"
    comment: str = ""


@dataclass(frozen=True)
class SubtaskSpec:
    id: str
    score: int
    cases: tuple[str, ...]


@dataclass(frozen=True)
class TestsetSpec:
    __test__ = False

    id: str
    directory: Path
    cases: tuple[CaseSpec, ...] = ()
    static_inputs: tuple[str, ...] = ()
    answer_extensions: tuple[str, ...] = (".ans", ".diff")
    invalid_inputs: tuple[str, ...] = ()
    samples: tuple[str, ...] = ()
    generators: tuple[GeneratorSpec, ...] = ()
    validators: tuple[ProgramSpec, ...] = ()
    subtasks: tuple[SubtaskSpec, ...] = ()
    config_path: Path | None = None


@dataclass(frozen=True)
class Limits:
    time_seconds: float
    memory_mib: int | None = None
    output_mib: int | None = None


@dataclass(frozen=True)
class JudgeSpec:
    kind: JudgeKind = "batch"
    mode: ExecutionMode = "batch"
    comparison: str = "exact"
    float_absolute_error: float = 1e-9
    float_relative_error: float = 1e-9
    checker: ProgramSpec | None = None
    interactor: ProgramSpec | None = None
    manager: ProgramSpec | None = None
    transformer: ProgramSpec | None = None
    max_passes: int = 2
    processes: int = 2
    interactive_passes: bool = False
    first_run: Literal["batch", "interactive"] = "batch"
    second_run: Literal["batch", "interactive"] = "batch"


@dataclass(frozen=True)
class EditorialSpec:
    language: str
    source: Path


@dataclass(frozen=True)
class StatementsSpec:
    provider: str
    config: Path


@dataclass(frozen=True)
class WikiSpec:
    page: str | None = None
    assignees: tuple[str, ...] = ()
    requires_custom_judge: bool = False


@dataclass(frozen=True)
class ProblemSpec:
    id: str
    title: str
    directory: Path
    limits: Limits
    judge: JudgeSpec
    solutions: tuple[SolutionSpec, ...]
    testsets: tuple[TestsetSpec, ...]
    reference_solution: str | None
    label: str | None = None
    statements: StatementsSpec | None = None
    editorials: tuple[EditorialSpec, ...] = ()
    targets: dict[str, dict[str, Any]] = field(default_factory=dict)
    wiki: WikiSpec = WikiSpec()
    config_path: Path | None = None

    def solution(self, solution_id: str) -> SolutionSpec:
        for s in self.solutions:
            if s.id == solution_id:
                return s
        raise KeyError(solution_id)

    @property
    def reference(self) -> SolutionSpec | None:
        if self.reference_solution is None:
            return None
        return self.solution(self.reference_solution)


@dataclass(frozen=True)
class CompileDefaults:
    standard: str | None = None
    flags: tuple[str, ...] | None = None
    extra_flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class DocumentsSpec:
    statements_manager_project: Path | None = None
    languages: tuple[str, ...] = ()
    problemset_language: str | None = None


@dataclass(frozen=True)
class WikifySpec:
    publisher: str
    url: str
    page: str
    style: str = "summary"
    encoding: str = "utf-8"
    credential_ref: str | None = None
    auth_realm: str | None = None


@dataclass(frozen=True)
class ProjectSpec:
    id: str
    root: Path
    problems: tuple[ProblemSpec, ...]
    output_dir: Path
    master_seed: str = "0000000000000000"
    toolchain_profile: str = "development"
    defaults: dict[str, CompileDefaults] = field(default_factory=dict)
    documents: DocumentsSpec = DocumentsSpec()
    judges: dict[str, dict[str, Any]] = field(default_factory=dict)
    wikify: WikifySpec | None = None
    config_mode: ConfigMode = "native"
    config_path: Path | None = None
    #: Rime-only facts kept for round trips (plugins, raw DSL settings).
    rime: dict[str, Any] = field(default_factory=dict)

    def problem(self, problem_id: str) -> ProblemSpec:
        for p in self.problems:
            if p.id == problem_id:
                return p
        raise KeyError(problem_id)
