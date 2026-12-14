"""Common upload flow: local checks -> export -> plan -> (dry run | apply) -> receipt."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from kabosu.build.output import OutputLayout
from kabosu.errors import KabosuError, UnsupportedError
from kabosu.infrastructure.fs import atomic_write_json
from kabosu.judges.base import JudgeUploader, UploadContext, UploadResult
from kabosu.judging.runner import RunOptions, run_tests
from kabosu.model import ProjectSpec
from kabosu.toolchains.toolchain import Toolchain


def resolve_target(project: ProjectSpec, adapter_name: str, target_name: str | None
                   ) -> tuple[str, dict[str, Any]]:
    if target_name:
        if target_name not in project.judges:
            raise KabosuError(f"no [judges.{target_name}] connection configured",
                              file=project.config_path, setting=f"judges.{target_name}")
        conf = project.judges[target_name]
        if conf.get("adapter", target_name) != adapter_name:
            raise KabosuError(f"judges.{target_name} uses adapter {conf.get('adapter')!r}, "
                              f"not {adapter_name!r}", file=project.config_path)
        return target_name, conf
    matches = [(n, c) for n, c in project.judges.items() if c.get("adapter", n) == adapter_name]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise KabosuError(f"no judge connection with adapter {adapter_name!r} configured",
                          file=project.config_path,
                          hint=f"add [judges.NAME] with adapter = \"{adapter_name}\"")
    raise KabosuError(f"several {adapter_name} connections; pass --target-name",
                      hint=", ".join(n for n, _ in matches))


def run_upload(adapter: Any, project: ProjectSpec, layout: OutputLayout, toolchain: Toolchain,
               *, problem_ids: list[str] | None, dry_run: bool, non_interactive: bool,
               target_name: str | None, problemset: bool = False,
               skip_tests: bool = False) -> UploadResult:
    """kabosu never prompts; ``non_interactive`` only documents that intent."""
    del non_interactive
    can_upload = isinstance(adapter, JudgeUploader)
    if not adapter.capabilities().upload or not can_upload:
        raise UnsupportedError(f"the {adapter.name} adapter supports export only, not upload")
    name, conf = resolve_target(project, adapter.name, target_name)
    if not skip_tests:
        report = run_tests(project, layout, toolchain, RunOptions(jobs=1, cache_tests=True),
                           problem_ids)
        if not report.ok:
            failed = [f"{r.problem_id}/{r.solution_id}: {r.error or r.expected.detail}"
                      for r in report.results if not r.expected.satisfied or r.error]
            raise KabosuError("local tests failed; refusing to upload",
                              hint="; ".join((report.errors + failed)[:5]))
    exports = adapter.export(project, layout, toolchain, problem_ids=problem_ids)
    bad = [r for r in exports if not r.ok]
    if bad:
        raise KabosuError("export has unsupported items; refusing to upload",
                          hint="\n".join(r.render() for r in bad))
    state_dir = layout.area("uploads", name)
    state_dir.mkdir(parents=True, exist_ok=True)
    ctx = UploadContext(project=project, layout=layout, toolchain=toolchain, target_name=name,
                        conf=conf, problem_ids=problem_ids, state_dir=state_dir,
                        problemset=problemset, exports={r.output.name: r for r in exports})
    plan = adapter.plan_upload(ctx)
    result = UploadResult(adapter=adapter.name, target=name, remote=plan.remote,
                          dry_run=dry_run, plan=plan)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    if dry_run:
        atomic_write_json(state_dir / "plans" / f"{stamp}.json", result.to_json())
        return result
    try:
        adapter.apply_upload(ctx, plan, result)
    except KabosuError as exc:
        result.errors.append(str(exc))
    receipt = state_dir / "receipts" / f"{stamp}.json"
    result.receipt = receipt
    atomic_write_json(receipt, result.to_json())
    return result


def load_state(state_dir: Path) -> dict[str, Any]:
    from kabosu.infrastructure.fs import read_json

    p = state_dir / "state.json"
    return read_json(p) if p.is_file() else {}


def save_state(state_dir: Path, state: dict[str, Any]) -> None:
    atomic_write_json(state_dir / "state.json", state)
