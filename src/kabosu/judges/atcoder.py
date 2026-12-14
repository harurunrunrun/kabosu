"""AtCoder: Rime-compatible pack (profile ``atcoder-rime``) and uploader backend.

The pack layout is the one produced by Rime 46b39bc's AtCoder plugin
(``in/``, ``out/``, ``etc/output_checker.cpp``, ``etc/reactive.cpp``,
``etc/score.txt``). It is a compatibility profile, not a claim about every
current AtCoder authoring environment. Uploading runs an external uploader
provided to authorised setters (default argv: ``php SCRIPT TASK_ID PACK``);
a successful exit means "uploaded", never "verified".
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from kabosu.build.output import OutputLayout
from kabosu.errors import KabosuError
from kabosu.judges.base import (
    JUDGE_API_VERSION,
    JudgeCapabilities,
    PlannedOperation,
    UploadContext,
    UploadPlan,
    UploadResult,
)
from kabosu.judges.common import fresh
from kabosu.judging.patterns import RIME_PREFIX
from kabosu.judging.runner import build_problem
from kabosu.model import ProblemSpec, ProjectSpec
from kabosu.model.conversion import ConversionReport
from kabosu.toolchains.toolchain import Toolchain, bundled_include_dir


class AtCoderAdapter:
    name = "atcoder"
    api_version = JUDGE_API_VERSION

    def capabilities(self) -> JudgeCapabilities:
        return JudgeCapabilities(
            problem_kinds=("batch", "checker", "interactive"),
            formats=("atcoder-rime pack",), upload=True, update_problem=True, tests_sync=True,
            programs=("checker", "interactor"), documents=(),
            verified_versions=("atcoder-rime pack profile (Rime 46b39bc); uploader contract "
                               "is the configured external backend",),
            notes=("statements, editorials, limits and communication need the official "
                   "AtCoder backend and are not uploaded by the Rime-compatible profile",))

    def diagnose(self, project: ProjectSpec, name: str, conf: dict[str, Any]
                 ) -> list[tuple[str, str]]:
        up = conf.get("uploader")
        if not up:
            return [("error", "missing uploader (path of the AtCoder upload script)")]
        path = (project.root / up).resolve()
        return [("ok" if path.is_file() else "error",
                 f"uploader {path} {'found' if path.is_file() else 'not found'}")]

    def export(self, project: ProjectSpec, layout: OutputLayout, toolchain: Toolchain, *,
               problem_ids: list[str] | None = None) -> list[ConversionReport]:
        return [self.export_problem(project, p, layout, toolchain) for p in project.problems
                if problem_ids is None or p.id in problem_ids]

    def export_problem(self, project: ProjectSpec, problem: ProblemSpec, layout: OutputLayout,
                       toolchain: Toolchain) -> ConversionReport:
        pb = build_problem(project, problem, layout, toolchain)
        pkg = fresh(layout.area("packages", self.name, problem.id))
        rep = ConversionReport(target=self.name, output=pkg, mode="atcoder-rime")
        j = problem.judge
        (pkg / "in").mkdir()
        if j.mode != "interactive":
            (pkg / "out").mkdir()
        (pkg / "etc").mkdir()
        for ts in pb.testsets:
            for c in ts.cases:
                shutil.copyfile(c.input, pkg / "in" / c.id)
                if j.mode != "interactive":
                    shutil.copyfile(c.answer, pkg / "out" / c.id)
        inc = bundled_include_dir()
        if j.mode == "batch" and j.comparison == "checker" and j.checker is not None:
            if j.checker.protocol != "testlib-checker":
                rep.add("unsupported", f"{problem.id}: checker",
                        f"the atcoder-rime profile expects a testlib checker, not "
                        f"{j.checker.protocol}")
            shutil.copy2(j.checker.source, pkg / "etc" / "output_checker.cpp")
            shutil.copy2(inc / "testlib.h", pkg / "etc" / "testlib.h")
            rep.add("preserved", f"{problem.id}: checker", "etc/output_checker.cpp (testlib)")
        elif j.mode == "batch" and j.comparison not in ("exact", "tokens"):
            rep.add("unsupported", f"{problem.id}: comparison",
                    f"{j.comparison} needs a checker in the atcoder-rime profile")
        elif j.mode == "interactive" and j.interactor is not None:
            shutil.copy2(j.interactor.source, pkg / "etc" / "reactive.cpp")
            shutil.copy2(inc / "testlib.h", pkg / "etc" / "testlib.h")
            rep.add("preserved", f"{problem.id}: reactive", "etc/reactive.cpp (no out/)")
            rep.add("adapted", f"{problem.id}: reactive ABI",
                    f"interactor protocol {j.interactor.protocol}; the AtCoder reactive ABI "
                    "is not public and must be confirmed with the official backend")
        elif j.mode != "batch":
            rep.add("unsupported", f"{problem.id}: execution",
                    f"{j.mode} is not supported by the atcoder-rime profile")
        lines = []
        subtasks = problem.testsets[0].subtasks if problem.testsets else ()
        for st in subtasks:
            pats = [p[len(RIME_PREFIX):] if p.startswith(RIME_PREFIX) else p for p in st.cases]
            lines.append(f"{st.id}({st.score}): {','.join(pats)}")
        if not lines:
            lines = ["All(100): *"]
        (pkg / "etc" / "score.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        rep.add("preserved", f"{problem.id}: score groups", "; ".join(lines))
        rep.add("auxiliary-only", f"{problem.id}: limits/statement",
                "not part of the atcoder-rime pack; set them in the AtCoder backend")
        return rep

    # ------------------------------------------------------------------ upload

    def _uploader(self, ctx: UploadContext) -> tuple[list[str], Path]:
        up = ctx.conf.get("uploader")
        if not up:
            raise KabosuError("judges.<atcoder>.uploader is not set",
                              hint="path of the uploader provided by AtCoder")
        path = (ctx.project.root / up).resolve()  # normalised once (Rime issue #94)
        if not path.is_file():
            raise KabosuError(f"uploader not found: {path}")
        command = list(ctx.conf.get("uploader_command", ["php"]))
        return command, path

    def plan_upload(self, ctx: UploadContext) -> UploadPlan:
        command, path = self._uploader(ctx)
        plan = UploadPlan(self.name, ctx.target_name, f"uploader {path}")
        for p in ctx.project.problems:
            if ctx.problem_ids is not None and p.id not in ctx.problem_ids:
                continue
            tgt = p.targets.get("atcoder", {})
            if "task_id" not in tgt and not tgt.get("spare"):
                plan.warnings.append(f"{p.id}: no targets.atcoder.task_id; skipped")
                continue
            if tgt.get("spare") or tgt.get("task_id") is None:
                plan.operations.append(PlannedOperation("skip", p.id,
                                                        "task_id = None (spare problem)"))
                continue
            pack = ctx.layout.area("packages", self.name, p.id)
            argv = [*command, str(path), str(tgt["task_id"]), str(pack)]
            plan.operations.append(PlannedOperation("upload", p.id, " ".join(argv),
                                                    {"argv": argv}))
        return plan

    def apply_upload(self, ctx: UploadContext, plan: UploadPlan, result: UploadResult) -> None:
        for op in plan.operations:
            entry = {"action": op.action, "subject": op.subject}
            if op.action == "skip":
                result.results.append({**entry, "status": "skipped", "detail": op.detail})
                continue
            log = ctx.state_dir / f"{op.subject}.log"
            with open(log, "ab") as lf:
                cp = subprocess.run(op.payload["argv"], cwd=ctx.project.root, stdout=lf,
                                    stderr=subprocess.STDOUT, timeout=3600)
            status = "done" if cp.returncode == 0 else "failed"
            result.results.append({**entry, "status": status,
                                   "detail": f"exit {cp.returncode}; log {log}"})
        if result.results and all(r["status"] in ("done", "skipped") for r in result.results):
            result.verification = "uploaded (uploader exit 0; remote content not verified)"
