"""``kabosu import rime``: add native configuration to a Rime project.

Native ``kabosu.toml``/``kabosu.json`` files are written next to the Rime
``PROJECT``/``PROBLEM``/``SOLUTION``/``TESTSET`` files of the given
directory. No Rime file is changed or removed, so both formats coexist;
``default_config_mode = "native"`` makes kabosu use the native files unless
``--config-mode rime`` is given. The conversion report goes to
``kabosu-out/reports/import-rime.json``.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from kabosu.compat.rime.importer import RIME_BASELINE, import_rime
from kabosu.config.writer import write_new
from kabosu.errors import KabosuError
from kabosu.infrastructure.fs import atomic_write_json
from kabosu.judging.patterns import RIME_PREFIX
from kabosu.model import ProblemSpec, ProgramSpec

CPLUSPLUS = {"201103": "gnu++11", "201402": "gnu++14", "201703": "gnu++17",
             "202002": "gnu++20", "202302": "gnu++23"}
STDC = {"199901": "gnu99", "201112": "gnu11", "201710": "gnu17", "202311": "gnu23"}


def _compiler_default_standard(lang: str) -> str | None:
    """The implicit language standard of the installed compiler."""
    tool = os.environ.get("CXX" if lang == "cxx" else "CC", "g++" if lang == "cxx" else "gcc")
    try:
        cp = subprocess.run([tool, "-dM", "-E", "-x", "c++" if lang == "cxx" else "c",
                             "/dev/null"], capture_output=True, text=True, timeout=30)
    except OSError:
        return None
    macro = "__cplusplus" if lang == "cxx" else "__STDC_VERSION__"
    for line in cp.stdout.splitlines():
        if line.startswith(f"#define {macro} "):
            value = line.split()[-1].rstrip("L")[:6]
            return (CPLUSPLUS if lang == "cxx" else STDC).get(value)
    return None


def migrate_rime_project(root: Path, fmt: str = "toml") -> dict[str, Any]:
    src = root.resolve()
    out = src
    existing = [p for n in ("kabosu.toml", "kabosu.json") for p in src.rglob(n)
                if "kabosu-out" not in p.parts]
    if existing:
        raise KabosuError(f"{existing[0]} already exists; the project has native "
                          "configuration", file=existing[0])
    project, imp = import_rime(src)
    report: dict[str, Any] = {"project": str(src), "rime_baseline": RIME_BASELINE,
                              "adapted": [], "unsupported": list(imp.unsupported),
                              "warnings": list(imp.warnings)}
    defaults = {lang: _compiler_default_standard(lang) for lang in ("c", "cxx")}
    ext = fmt

    def rel(path: Path, base: Path) -> str:
        return os.path.relpath(path.resolve(), base)

    def program(spec: ProgramSpec, base: Path, mapped: Path) -> dict[str, Any]:
        table: dict[str, Any] = {"source": rel(mapped, base), "language": spec.language}
        flags = list(spec.flags)
        if spec.language in ("c", "cxx") and not any(f.startswith("-std=") for f in flags):
            std = defaults[spec.language]
            if std:
                table.setdefault("compile", {})["standard"] = std
                report["adapted"].append(f"{mapped.relative_to(out)}: Rime used the compiler "
                                         f"default standard; pinned to {std}")
            else:
                report["unsupported"].append(f"{mapped.relative_to(out)}: cannot determine "
                                             "the compiler default standard")
        table.setdefault("compile", {})["flags"] = flags
        if spec.argv:
            table["argv"] = list(spec.argv)
        if spec.dependencies:
            table["dependencies"] = [rel(_map(d, src, out), base) for d in spec.dependencies]
        if spec.protocol:
            table["protocol"] = spec.protocol
        return table

    problems = []
    for p in project.problems:
        problems.append({"id": p.id, "path": rel(_map(p.directory, src, out), out),
                         **({"label": p.label} if p.label else {})})
        _write_problem(p, src, out, ext, program, report)
    data: dict[str, Any] = {"schema_version": 1, "kind": "project", "id": project.id,
                            "default_config_mode": "native", "problems": problems}
    if project.judges:
        judges = {}
        for name, conf in project.judges.items():
            c = {k: v for k, v in conf.items() if v is not None}
            c["credential_ref"] = f"env:KABOSU_{name.upper()}_CREDENTIALS"
            report["adapted"].append(f"judges.{name}: credentials moved out of the config; "
                                     f"set {c['credential_ref'][4:]}=USER:PASSWORD")
            judges[name] = c
        data["judges"] = judges
    if project.wikify is not None:
        w = project.wikify
        data["reports"] = {"wikify": {"publisher": "pukiwiki", "url": w.url, "page": w.page,
                                      "style": w.style, "encoding": w.encoding,
                                      "credential_ref": "env:KABOSU_WIKI_CREDENTIALS"}}
        if w.auth_realm:
            data["reports"]["wikify"]["auth_realm"] = w.auth_realm
        report["adapted"].append("wikify credentials: set KABOSU_WIKI_CREDENTIALS=USER:PASSWORD")
    write_new(out / f"kabosu.{ext}", data)
    from kabosu.build.output import OutputLayout
    from kabosu.config.loader import load_native_project

    layout = OutputLayout(out / "kabosu-out")
    layout.ensure()
    report_path = layout.area("reports", "import-rime.json")
    atomic_write_json(report_path, report)
    load_native_project(out)  # the result must load before this counts as done
    return {"project": str(out), "problems": len(problems),
            "adapted": len(report["adapted"]), "unsupported": len(report["unsupported"]),
            "report": str(report_path)}


def _map(path: Path, src: Path, out: Path) -> Path:
    return out / path.resolve().relative_to(src)


def _write_problem(p: ProblemSpec, src: Path, out: Path, ext: str, program: Any,
                   report: dict[str, Any]) -> None:
    pdir = _map(p.directory, src, out)
    j = p.judge
    judge: dict[str, Any] = {"kind": j.kind, "comparison": j.comparison}
    for role in ("checker", "interactor"):
        spec = getattr(j, role)
        if spec is not None:
            judge[role] = program(spec, pdir, _map(spec.source, src, out))
    data: dict[str, Any] = {
        "schema_version": 1, "kind": "problem", "id": p.id, "title": p.title,
        "solutions": [rel_dir(s.program.source.parent, p.directory) for s in p.solutions],
        "testsets": [rel_dir(t.directory, p.directory) for t in p.testsets],
        "limits": {"time_seconds": p.limits.time_seconds},
        "judge": judge,
    }
    if p.reference_solution:
        data["reference_solution"] = p.reference_solution
    if p.targets:
        targets = {k: {kk: vv for kk, vv in v.items() if vv is not None}
                   for k, v in p.targets.items()}
        if "atcoder" in p.targets and p.targets["atcoder"].get("task_id") is None:
            targets["atcoder"] = {"spare": True}  # Rime task_id=None (JSON/TOML have no null)
        data["targets"] = targets
    if p.wiki.page or p.wiki.assignees:
        data["wiki"] = {"page": p.wiki.page or p.title, "assignees": list(p.wiki.assignees),
                        "requires_custom_judge": p.wiki.requires_custom_judge}
    write_new(pdir / f"kabosu.{ext}", data)
    for s in p.solutions:
        sdir = _map(s.program.source.parent, src, out)
        e = s.expectation
        sol: dict[str, Any] = {"schema_version": 1, "kind": "solution", "id": s.id,
                               **program(s.program, sdir, _map(s.program.source, src, out))}
        sol.pop("protocol", None)
        expect: dict[str, Any] = {}
        if e.result == "rejected":
            expect = {"result": "rejected", "match": e.match, "verdicts": list(e.verdicts)}
            if e.cases:
                expect["cases"] = list(e.cases)
        if e.score is not None:
            expect["score"] = e.score
        if expect:
            sol["expect"] = expect
        write_new(sdir / f"kabosu.{ext}", sol)
    for t in p.testsets:
        tdir = _map(t.directory, src, out)
        ts: dict[str, Any] = {"schema_version": 1, "kind": "testset", "id": t.id,
                              "static_inputs": list(t.static_inputs),
                              "answer_extensions": list(t.answer_extensions)}
        if t.invalid_inputs:
            ts["invalid_inputs"] = list(t.invalid_inputs)
        gens = []
        for g in t.generators:
            gt = program(g.program, tdir, _map(g.program.source, src, out))
            gt.pop("argv", None)
            gt.pop("protocol", None)
            gens.append({"id": g.id, "mode": g.mode, **gt})
        if gens:
            ts["generators"] = gens
        vals = []
        for v in t.validators:
            vt = program(v, tdir, _map(v.source, src, out))
            vt.pop("protocol", None)
            vals.append({"id": v.id, **vt})
        if vals:
            ts["validators"] = vals
        if t.subtasks:
            ts["subtasks"] = [{"id": st.id, "score": st.score, "cases": list(st.cases)}
                              for st in t.subtasks]
        write_new(tdir / f"kabosu.{ext}", ts)
    if any(c.startswith(RIME_PREFIX) for s in p.solutions for c in s.expectation.cases):
        report["adapted"].append(f"{p.id}: challenge case patterns keep Rime matching via "
                                 "the 'rime-input:' prefix")


def rel_dir(path: Path, base: Path) -> str:
    return os.path.relpath(path.resolve(), base.resolve())
