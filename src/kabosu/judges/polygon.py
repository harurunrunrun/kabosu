"""Codeforces Polygon: problem data sync through the official Polygon API.

``codeforces`` resolves to this adapter. Uploading to Polygon is never
reported as publishing a Codeforces contest or blog post.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import time
from pathlib import Path
from typing import Any

from kabosu.build.output import OutputLayout
from kabosu.errors import KabosuError
from kabosu.infrastructure import credentials
from kabosu.infrastructure.http import HttpClient, HttpError
from kabosu.judges.base import (
    JUDGE_API_VERSION,
    JudgeCapabilities,
    PlannedOperation,
    UploadContext,
    UploadPlan,
    UploadResult,
)
from kabosu.judges.common import fresh
from kabosu.judges.upload import load_state, save_state
from kabosu.judging.runner import build_problem
from kabosu.model import ProblemSpec, ProjectSpec, SolutionSpec
from kabosu.model.conversion import ConversionReport
from kabosu.toolchains.toolchain import Toolchain, bundled_include_dir

API_BASE = "https://polygon.codeforces.com/api"


def sign(method: str, params: dict[str, str], key: str, secret: str, now: int | None = None,
         rand: str | None = None) -> dict[str, str]:
    """Polygon request signature (API.md @31d3509)."""
    full = dict(params)
    full["apiKey"] = key
    full["time"] = str(now if now is not None else int(time.time()))
    rand = rand or secrets.token_hex(3)[:6]
    items = sorted(full.items())
    query = "&".join(f"{k}={v}" for k, v in items)
    digest = hashlib.sha512(f"{rand}/{method}?{query}#{secret}".encode()).hexdigest()
    full["apiSig"] = rand + digest
    return full


def solution_tag(sol: SolutionSpec, reference: bool) -> str:
    if reference:
        return "MA"
    e = sol.expectation
    if e.result == "accepted":
        return "OK"
    vs = set(e.verdicts)
    for tag, v in (("WA", {"WA"}), ("TL", {"TLE"}), ("ML", {"MLE"}), ("RE", {"RE"}),
                   ("PE", {"PE"})):
        if vs == v:
            return tag
    if vs <= {"TLE", "OK"}:
        return "TO"
    return "RJ"


class PolygonClient:
    def __init__(self, base: str, key: str, secret: str, http: HttpClient | None = None
                 ) -> None:
        self.key = key
        self.secret = secret
        self.http = http or HttpClient(base_url=base)

    def call(self, method: str, params: dict[str, str] | None = None, *, write: bool = False
             ) -> Any:
        body = sign(method, {k: v for k, v in (params or {}).items() if v is not None},
                    self.key, self.secret)
        import urllib.parse

        data = urllib.parse.urlencode(body).encode()
        r = self.http.request("POST", method, body=data,
                              content_type="application/x-www-form-urlencoded",
                              idempotent=not write)
        try:
            resp = r.json()
        except ValueError:
            return r.body  # problem.package returns the archive
        if not isinstance(resp, dict) or resp.get("status") != "OK":
            comment = resp.get("comment") if isinstance(resp, dict) else resp
            raise KabosuError(f"Polygon {method} failed: {comment}")
        return resp.get("result")


class PolygonAdapter:
    name = "polygon"
    api_version = JUDGE_API_VERSION

    def capabilities(self) -> JudgeCapabilities:
        return JudgeCapabilities(
            problem_kinds=("batch", "checker", "interactive", "run-twice"),
            formats=("Polygon working copy",), upload=True, create_problem=True,
            update_problem=True, tests_sync=True,
            programs=("checker", "validator", "interactor", "solution"),
            documents=("statement", "editorial"), readback=True, remote_judge=True,
            resume=True,
            verified_versions=("Polygon API.md @31d3509 (mock contract tests; not "
                               "remote-verified)",),
            notes=("run-twice maps to runTwice only with the identity transfer (no "
                   "kabosu transformer)",
                   "statement sections are taken from statements/<lang>/polygon/*.tex"))

    def diagnose(self, project: ProjectSpec, name: str, conf: dict[str, Any]
                 ) -> list[tuple[str, str]]:
        out = []
        for k in ("key_ref", "secret_ref"):
            if k not in conf:
                out.append(("error", f"missing {k}"))
        return out or [("ok", "configured (connection not tested by doctor)")]

    # ------------------------------------------------------------------ export

    def export(self, project: ProjectSpec, layout: OutputLayout, toolchain: Toolchain, *,
               problem_ids: list[str] | None = None) -> list[ConversionReport]:
        return [self.export_problem(project, p, layout, toolchain) for p in project.problems
                if problem_ids is None or p.id in problem_ids]

    def export_problem(self, project: ProjectSpec, problem: ProblemSpec, layout: OutputLayout,
                       toolchain: Toolchain) -> ConversionReport:
        pb = build_problem(project, problem, layout, toolchain)
        pkg = fresh(layout.area("packages", self.name, problem.id))
        rep = ConversionReport(target=self.name, output=pkg, mode="working-copy")
        j = problem.judge
        tl = int(round(problem.limits.time_seconds * 1000 / 50)) * 50
        tl = min(max(tl, 250), 15000)
        if tl != int(problem.limits.time_seconds * 1000):
            rep.add("adapted", f"{problem.id}: time limit", f"{tl} ms (Polygon: 250-15000, "
                    "multiple of 50)")
        info: dict[str, Any] = {"timeLimit": tl,
                                "memoryLimit": min(problem.limits.memory_mib or 256, 1024),
                                "interactive": j.mode == "interactive" or
                                (j.mode == "run-twice" and "interactive" in
                                 (j.first_run, j.second_run)),
                                "runTwice": j.mode == "run-twice",
                                "interactiveSecondRun": j.mode == "run-twice" and
                                j.second_run == "interactive"}
        files: list[dict[str, Any]] = []
        (pkg / "files").mkdir()
        inc = bundled_include_dir()
        for h in ("testlib.h", "kabosu_random.hpp"):
            shutil.copy2(inc / h, pkg / "files" / h)
            files.append({"type": "resource", "name": h})
        selections: dict[str, str] = {}

        def add_source(prog: Any, name: str) -> str:
            fname = f"{name}{prog.source.suffix}"
            shutil.copy2(prog.source, pkg / "files" / fname)
            files.append({"type": "source", "name": fname})
            return fname

        if j.mode in ("batch", "run-twice"):
            if j.comparison == "checker" and j.checker is not None:
                if j.checker.protocol != "testlib-checker":
                    rep.add("unsupported", f"{problem.id}: checker",
                            f"Polygon checkers use testlib; {j.checker.protocol} is not wrapped")
                selections["checker"] = add_source(j.checker, "checker")
            else:
                std = {"exact": "std::fcmp.cpp", "lines": "std::lcmp.cpp",
                       "tokens": "std::wcmp.cpp", "float": "std::rcmp9.cpp"}[j.comparison]
                selections["checker"] = std
                rep.add("adapted" if j.comparison in ("exact", "float") else "preserved",
                        f"{problem.id}: comparison", f"Polygon standard checker {std}")
        if j.interactor is not None:
            if j.interactor.protocol != "testlib-interactor":
                rep.add("unsupported", f"{problem.id}: interactor",
                        f"protocol {j.interactor.protocol}")
            selections["interactor"] = add_source(j.interactor, "interactor")
        if j.mode == "run-twice" and j.transformer is not None:
            rep.add("unsupported", f"{problem.id}: run-twice",
                    "Polygon runTwice passes the first output unchanged; a kabosu "
                    "transformer program has no Polygon equivalent")
        if j.mode in ("multi-pass", "multi-process"):
            rep.add("unsupported", f"{problem.id}: execution", f"{j.mode} is not a Polygon "
                    "problem type")
        vals = problem.testsets[0].validators if problem.testsets else ()
        if vals:
            selections["validator"] = add_source(vals[0], "validator")
        sols = []
        for s in problem.solutions:
            fname = f"{s.id}{s.program.source.suffix}"
            shutil.copy2(s.program.source, pkg / "files" / fname)
            sols.append({"name": fname,
                         "tag": solution_tag(s, s.id == problem.reference_solution)})
        tests = []
        idx = 0
        for ts in pb.testsets:
            for c in ts.cases:
                idx += 1
                name = f"{idx:03d}.in"
                (pkg / "tests").mkdir(exist_ok=True)
                shutil.copyfile(c.input, pkg / "tests" / name)
                tests.append({"index": idx, "file": name, "case": c.id,
                              "sample": c.group == "sample",
                              "group": c.subtasks[0] if c.subtasks else None,
                              "answer_sha256": c.answer_sha256})
        rep.add("preserved", f"{problem.id}: tests", f"{len(tests)} static tests; answers "
                "are generated by the main solution on Polygon and compared after build")
        statements = []
        st_root = problem.statements.config.parent if problem.statements else None
        for lang in project.documents.languages or ("en",):
            if st_root is None:
                break
            sec_dir = st_root / "statements" / lang / "polygon"
            if sec_dir.is_dir():
                sections = {f.stem: f.read_text(encoding="utf-8") for f in sec_dir.glob("*.tex")}
                statements.append({"lang": lang, **sections})
        if not statements:
            rep.add("auxiliary-only", f"{problem.id}: statements",
                    "no statements/<lang>/polygon/*.tex sections; statements not synced")
        tutorials = [{"lang": e.language, "text": e.source.read_text(encoding="utf-8")}
                     for e in problem.editorials]
        manifest = {"problem": problem.id, "name": problem.targets.get("polygon", {}).get(
            "name", problem.id), "info": info, "files": files, "selections": selections,
            "solutions": sols, "tests": tests, "statements": statements,
            "tutorials": tutorials}
        (pkg / "kabosu-polygon.json").write_text(json.dumps(manifest, indent=2,
                                                            ensure_ascii=False) + "\n")
        return rep

    # ------------------------------------------------------------------ upload

    def _client(self, ctx: UploadContext) -> PolygonClient:
        key = credentials.resolve(ctx.conf.get("key_ref"), root=ctx.project.root,
                                  what="Polygon API key")
        sec = credentials.resolve(ctx.conf.get("secret_ref"), root=ctx.project.root,
                                  what="Polygon API secret")
        return PolygonClient(ctx.conf.get("api_base_url", API_BASE), key, sec)

    def plan_upload(self, ctx: UploadContext) -> UploadPlan:
        client = self._client(ctx)
        plan = UploadPlan(self.name, ctx.target_name, ctx.conf.get("api_base_url", API_BASE))
        state = load_state(ctx.state_dir)
        for p in ctx.project.problems:
            if ctx.problem_ids is not None and p.id not in ctx.problem_ids:
                continue
            pkg = ctx.layout.area("packages", self.name, p.id)
            manifest = json.loads((pkg / "kabosu-polygon.json").read_text(encoding="utf-8"))
            pid = p.targets.get("polygon", {}).get("problem_id") or \
                state.get(f"{p.id}:problem_id")
            if pid is None:
                if not ctx.conf.get("allow_create", False):
                    raise KabosuError(f"{p.id}: no targets.polygon.problem_id",
                                      hint="set it, or allow_create = true to create one")
                plan.operations.append(PlannedOperation("create", f"{p.id}: problem",
                                                        manifest["name"],
                                                        {"problem": p.id, "pkg": str(pkg)}))
            else:
                info = client.call("problem.info", {"problemId": str(pid)})
                plan.warnings.append(f"{p.id}: remote problem {pid} info {info}")
            plan.operations.append(PlannedOperation(
                "update", f"{p.id}: working copy",
                f"{len(manifest['files'])} files, {len(manifest['solutions'])} solutions, "
                f"{len(manifest['tests'])} tests", {"problem": p.id, "pkg": str(pkg),
                                                    "problem_id": pid}))
            plan.operations.append(PlannedOperation("verify", f"{p.id}: commit + package",
                                                    "commitChanges, buildPackage(verify)",
                                                    {"problem": p.id}))
        return plan

    def apply_upload(self, ctx: UploadContext, plan: UploadPlan, result: UploadResult) -> None:
        client = self._client(ctx)
        state = load_state(ctx.state_dir)
        failed: set[str] = set()
        for op in plan.operations:
            pl = op.payload
            prob = pl.get("problem", "")
            entry = {"action": op.action, "subject": op.subject}
            if prob in failed:
                result.results.append({**entry, "status": "skipped",
                                       "detail": "earlier step failed"})
                continue
            try:
                if op.action == "create":
                    if state.get(f"{prob}:create_pending"):
                        raise KabosuError("a previous create may have succeeded; check "
                                          "Polygon and set targets.polygon.problem_id")
                    state[f"{prob}:create_pending"] = True
                    save_state(ctx.state_dir, state)
                    res = client.call("problem.create", {"name": op.detail}, write=True)
                    state[f"{prob}:problem_id"] = res["id"]
                    state.pop(f"{prob}:create_pending")
                    result.results.append({**entry, "status": "done",
                                           "detail": f"id {res['id']}"})
                elif op.action == "update":
                    pid = str(pl["problem_id"] or state[f"{prob}:problem_id"])
                    self._sync(client, pid, Path(pl["pkg"]))
                    result.results.append({**entry, "status": "done"})
                elif op.action == "verify":
                    pid = str(p_id(ctx, prob, state))
                    detail = self._commit_and_build(client, pid, ctx, prob)
                    state[f"{prob}:last"] = detail
                    result.results.append({**entry, "status": "done",
                                           "detail": json.dumps(detail)})
            except (KabosuError, HttpError) as exc:
                lost = isinstance(exc, HttpError) and exc.lost
                result.results.append({**entry, "status": "unknown" if lost else "failed",
                                       "detail": str(exc)})
                failed.add(prob)
            save_state(ctx.state_dir, state)
        if result.results and all(r["status"] in ("done", "skipped") for r in result.results):
            result.verification = "judge-verified (Polygon package built with verify=true)"

    def _sync(self, client: PolygonClient, pid: str, pkg: Path) -> None:
        m = json.loads((pkg / "kabosu-polygon.json").read_text(encoding="utf-8"))
        base = {"problemId": pid}
        info = {k: str(v).lower() if isinstance(v, bool) else str(v)
                for k, v in m["info"].items()}
        client.call("problem.updateInfo", {**base, **info}, write=True)
        for f in m["files"]:
            text = (pkg / "files" / f["name"]).read_text(encoding="utf-8", errors="replace")
            client.call("problem.saveFile", {**base, "type": f["type"], "name": f["name"],
                                             "file": text}, write=True)
        sel = m["selections"]
        if "checker" in sel:
            client.call("problem.setChecker", {**base, "checker": sel["checker"]}, write=True)
        if "validator" in sel:
            client.call("problem.setValidator", {**base, "validator": sel["validator"]},
                        write=True)
        if "interactor" in sel:
            client.call("problem.setInteractor", {**base, "interactor": sel["interactor"]},
                        write=True)
        for s in m["solutions"]:
            client.call("problem.saveSolution", {
                **base, "name": s["name"], "tag": s["tag"],
                "file": (pkg / "files" / s["name"]).read_text(encoding="utf-8")}, write=True)
        for t in m["tests"]:
            client.call("problem.saveTest", {
                **base, "testset": "tests", "testIndex": str(t["index"]),
                "testInput": (pkg / "tests" / t["file"]).read_text(encoding="utf-8"),
                "testUseInStatements": "true" if t["sample"] else "false",
                "checkExisting": "false"}, write=True)
        for st in m["statements"]:
            client.call("problem.saveStatement", {**base, **{k: v for k, v in st.items()}},
                        write=True)
        for tut in m["tutorials"]:
            client.call("problem.saveStatement", {**base, "lang": tut["lang"],
                                                  "tutorial": tut["text"]}, write=True)

    def _commit_and_build(self, client: PolygonClient, pid: str, ctx: UploadContext,
                          prob: str) -> dict[str, Any]:
        base = {"problemId": pid}
        commit = client.call("problem.commitChanges",
                             {**base, "message": "kabosu sync", "minorChanges": "true"},
                             write=True)
        if isinstance(commit, dict) and commit.get("conflictOccurred"):
            raise KabosuError(f"Polygon reported a conflict on commit: {commit.get('message')}")
        client.call("problem.buildPackage", {**base, "full": "true", "verify": "true"},
                    write=True)
        deadline = time.monotonic() + float(ctx.conf.get("package_timeout_seconds", 1800))
        interval = float(ctx.conf.get("poll_seconds", 10))
        while True:
            packages = client.call("problem.packages", base) or []
            newest = max(packages, key=lambda x: x.get("revision", 0)) if packages else None
            if newest and newest.get("state") in ("READY", "FAILED"):
                break
            if time.monotonic() > deadline:
                raise KabosuError("timed out waiting for the Polygon package build")
            time.sleep(interval)
        if newest["state"] != "READY":
            raise KabosuError(f"Polygon package {newest.get('id')} failed: "
                              f"{newest.get('comment')}")
        return {"problem_id": pid, "commit": commit, "package_id": newest.get("id"),
                "revision": newest.get("revision"), "state": newest.get("state")}


def p_id(ctx: UploadContext, prob: str, state: dict[str, Any]) -> Any:
    p = ctx.project.problem(prob)
    return p.targets.get("polygon", {}).get("problem_id") or state[f"{prob}:problem_id"]
