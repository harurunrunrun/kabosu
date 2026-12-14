"""Judge adapter contracts.

An adapter is assembled from small parts instead of one large base class:

* ``capabilities()`` -> :class:`JudgeCapabilities` (static support table)
* ``export(...)``  -> conversion reports (no credentials needed)
* ``diagnose(...)`` -> configuration/connection findings for ``doctor``
* ``plan_upload(...)`` / ``apply_upload(...)`` -> optional uploader

Operations an adapter does not support raise :class:`UnsupportedError`;
they never return an empty success.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from kabosu.build.output import OutputLayout
    from kabosu.model import ProjectSpec
    from kabosu.model.conversion import ConversionReport
    from kabosu.toolchains.toolchain import Toolchain

#: Version of the adapter contract implemented by third-party adapters.
JUDGE_API_VERSION = 1


@dataclass(frozen=True)
class JudgeCapabilities:
    """What an adapter supports (static); remote availability is checked separately."""

    problem_kinds: tuple[str, ...]
    formats: tuple[str, ...] = ()
    upload: bool = False
    create_problem: bool = False
    update_problem: bool = False
    tests_sync: bool = False
    programs: tuple[str, ...] = ()  # checker, validator, interactor, generator, solution
    documents: tuple[str, ...] = ()  # statement, editorial, images, problem-pdf, problemset-pdf
    readback: bool = False
    remote_judge: bool = False
    rejudge: bool = False
    publish: bool = False
    resume: bool = False
    verified_versions: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PlannedOperation:
    action: str  # create | update | delete | upload | verify | skip
    subject: str
    detail: str = ""
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class UploadPlan:
    adapter: str
    target: str
    remote: str
    operations: list[PlannedOperation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def render(self) -> str:
        lines = [f"upload plan: {self.adapter} -> {self.remote} ({self.target})"]
        lines += [f"  {op.action:<7} {op.subject}  {op.detail}" for op in self.operations]
        lines += [f"  warning: {w}" for w in self.warnings]
        return "\n".join(lines)


@dataclass
class UploadResult:
    adapter: str
    target: str
    remote: str
    dry_run: bool
    plan: UploadPlan | None = None
    #: Per operation: {"subject", "action", "status": done|failed|unknown|skipped, ...}
    results: list[dict[str, Any]] = field(default_factory=list)
    #: not-verified | uploaded | readback-verified | judge-verified
    verification: str = "not-verified"
    errors: list[str] = field(default_factory=list)
    receipt: Path | None = None

    @property
    def ok(self) -> bool:
        return not self.errors and all(r["status"] in ("done", "skipped") for r in self.results)

    def to_json(self) -> dict[str, Any]:
        return {"adapter": self.adapter, "target": self.target, "remote": self.remote,
                "dry_run": self.dry_run, "ok": self.ok, "verification": self.verification,
                "results": self.results, "errors": self.errors,
                "plan": [asdict(o) for o in self.plan.operations] if self.plan else [],
                "receipt": str(self.receipt) if self.receipt else None}

    def render(self) -> str:
        lines = [self.plan.render()] if self.plan else []
        if self.dry_run:
            lines.append("dry run: nothing was changed")
        for r in self.results:
            lines.append(f"  [{r['status']}] {r['action']} {r['subject']} {r.get('detail', '')}")
        for e in self.errors:
            lines.append(f"  error: {e}")
        if not self.dry_run:
            lines.append(f"verification: {self.verification}")
        if self.receipt:
            lines.append(f"receipt: {self.receipt}")
        return "\n".join(lines)


@runtime_checkable
class JudgeAdapter(Protocol):
    name: str
    api_version: int

    def capabilities(self) -> JudgeCapabilities: ...

    def export(self, project: ProjectSpec, layout: OutputLayout, toolchain: Toolchain, *,
               problem_ids: list[str] | None = None) -> list[ConversionReport]: ...

    def diagnose(self, project: ProjectSpec, name: str, conf: dict[str, Any]
                 ) -> list[tuple[str, str]]: ...


@runtime_checkable
class JudgeUploader(Protocol):
    def plan_upload(self, ctx: UploadContext) -> UploadPlan: ...

    def apply_upload(self, ctx: UploadContext, plan: UploadPlan, result: UploadResult) -> None:
        ...


@dataclass
class UploadContext:
    project: ProjectSpec
    layout: OutputLayout
    toolchain: Toolchain
    target_name: str
    conf: dict[str, Any]
    problem_ids: list[str] | None
    state_dir: Path
    problemset: bool = False
    exports: dict[str, Any] = field(default_factory=dict)
