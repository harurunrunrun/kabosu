"""Result types for test runs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class CaseResult:
    case_id: str
    verdict: str
    time_s: float | None = None
    memory_bytes: int | None = None
    message: str = ""
    score: str | None = None
    cached: bool = False
    #: Per-process raw facts (exit code, signal, cpu, rss...).
    raw: dict[str, Any] = field(default_factory=dict)
    passes: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ExpectationResult:
    satisfied: bool
    detail: str
    score: int | None = None


@dataclass
class SolutionResult:
    problem_id: str
    testset_id: str
    solution_id: str
    expected: ExpectationResult
    cases: list[CaseResult] = field(default_factory=list)
    error: str | None = None

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TestRunReport:
    __test__ = False

    run_id: str
    fingerprint: str
    results: list[SolutionResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and all(r.expected.satisfied and r.error is None
                                       for r in self.results)

    def to_json(self) -> dict[str, Any]:
        return {"run_id": self.run_id, "fingerprint": self.fingerprint, "ok": self.ok,
                "results": [r.to_json() for r in self.results], "errors": self.errors,
                "warnings": self.warnings}
