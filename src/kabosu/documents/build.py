"""Statements, editorials and booklets through statements-manager.

statements-manager writes to fixed directories (``ss-out`` next to each
``problem.toml``, ``problemset/`` next to ``problemset.toml``) and orders a
problem set by sorted problem ID. kabosu therefore never runs it on the
original tree: each problem and language is projected into its own staging
directory under ``kabosu-out/work`` (samples from the verified testset,
absolute asset/template paths, constraint headers redirected), rendered
there, and the results are collected. Booklets are assembled by kabosu in
contest order from the per-problem PDFs.
"""

from __future__ import annotations

import dataclasses
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import tomlkit

from kabosu.build.output import OutputLayout
from kabosu.errors import KabosuError
from kabosu.infrastructure.fs import atomic_write_json, sha256_file
from kabosu.model import ProblemSpec, ProgramSpec, ProjectSpec
from kabosu.toolchains.toolchain import Toolchain

SS_MANAGER = "ss-manager"


class DocumentError(KabosuError):
    pass


def _ss_manager() -> str:
    path = shutil.which(SS_MANAGER)
    if path is None:
        raise DocumentError("ss-manager (statements-manager) is not installed",
                            hint="pip install statements-manager")
    return path


def pdf_engine_available() -> bool:
    return shutil.which("wkhtmltopdf") is not None


def _read_problem_toml(problem: ProblemSpec) -> dict[str, Any]:
    if problem.statements is None:
        raise DocumentError("no [statements] configured", problem=problem.id)
    cfg = problem.statements.config
    if not cfg.is_file():
        raise DocumentError(f"statements-manager config not found: {cfg}", problem=problem.id)
    return tomllib.loads(cfg.read_text(encoding="utf-8"))


def _absolute(base: Path, value: str) -> str:
    if value.startswith(("http://", "https://")) or "docs.google.com" in value:
        return value
    p = Path(value)
    return str(p if p.is_absolute() else (base / p).resolve())


def _write_problemset_toml(project: ProjectSpec, dest: Path) -> None:
    data: dict[str, Any] = {}
    src = project.documents.statements_manager_project
    if src is not None and src.is_file():
        data = tomllib.loads(src.read_text(encoding="utf-8"))
        tpl = data.get("template", {})
        for k in ("template_path", "sample_template_path", "preprocess_path",
                  "postprocess_path"):
            if k in tpl:
                tpl[k] = _absolute(src.parent, tpl[k])
    dest.write_text(tomlkit.dumps(data), encoding="utf-8")


def _stage(project: ProjectSpec, layout: OutputLayout, problem: ProblemSpec, lang: str,
           kind: str, sources: list[dict[str, Any]]) -> Path:
    """Create ``work/<kind>/<lang>/<problem>/`` with problemset.toml and problem/."""
    raw = _read_problem_toml(problem)
    orig = problem.statements.config.parent  # type: ignore[union-attr]
    root = layout.work_dir(kind, lang, problem.id)
    if root.exists():
        shutil.rmtree(root)
    pdir = root / "problem"
    (pdir / "samples").mkdir(parents=True)
    _write_problemset_toml(project, root / "problemset.toml")
    cfg: dict[str, Any] = {"id": raw["id"], "statements": sources,
                           "sample_path": str(pdir / "samples")}
    if raw.get("assets_path"):
        cfg["assets_path"] = _absolute(orig, raw["assets_path"])
    if raw.get("constraints") is not None:
        cfg["constraints"] = raw["constraints"]
    if raw.get("params_path"):
        cfg["params_path"] = str(root / "params" / Path(raw["params_path"]).name)
        (root / "params").mkdir()
    if raw.get("ignore_samples"):
        cfg["ignore_samples"] = raw["ignore_samples"]
    (pdir / "problem.toml").write_text(tomlkit.dumps(cfg), encoding="utf-8")
    if kind == "statements":
        _stage_samples(layout, problem, raw, orig, pdir / "samples", lang)
    return root


def _stage_samples(layout: OutputLayout, problem: ProblemSpec, raw: dict[str, Any],
                   orig: Path, dest: Path, lang: str) -> None:
    from kabosu.infrastructure.fs import read_json

    for ts in problem.testsets:
        mpath = layout.testset_dir(problem.id, ts.id) / "manifest.json"
        if not mpath.is_file():
            raise DocumentError("testsets are not built; samples come from verified data",
                                problem=problem.id, hint="run 'kabosu build' first")
        cases_dir = mpath.parent / "cases"
        for c in read_json(mpath)["cases"]:
            if c["group"] != "sample":
                continue
            name = c["id"] if "sample" in c["id"].lower() else f"sample-{c['id']}"
            shutil.copyfile(cases_dir / f"{c['id']}.in", dest / f"{name}.in")
            if problem.judge.mode == "batch":
                shutil.copyfile(cases_dir / f"{c['id']}.ans", dest / f"{name}.out")
    # Sample explanations (and communication examples) written by the author.
    sample_src = Path(_absolute(orig, raw.get("sample_path", "tests")))
    for md in list(sample_src.glob("*.md")) + list((sample_src / lang).glob("*.md")):
        target = dest / (lang if md.parent.name == lang else "") / md.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(md, target)


def _render(root: Path, fmt: str) -> Path:
    if fmt == "pdf" and not pdf_engine_available():
        raise DocumentError("PDF output needs wkhtmltopdf (used by statements-manager via "
                            "pdfkit), which is not installed", hint="install wkhtmltopdf, or "
                            "build HTML only")
    cp = subprocess.run([_ss_manager(), "run", str(root / "problem"), "-o", fmt, "-f"],
                        cwd=root, capture_output=True, text=True, timeout=600)
    out_dir = root / "problem" / "ss-out"
    if cp.returncode != 0 or not out_dir.is_dir():
        raise DocumentError(f"ss-manager failed:\n{(cp.stdout + cp.stderr)[-3000:]}",
                            file=root)
    files = [f for f in out_dir.iterdir() if f.suffix == f".{fmt}"]
    if len(files) != 1:
        raise DocumentError(f"expected one .{fmt} from ss-manager, got {files}", file=out_dir)
    return files[0]


def _languages(project: ProjectSpec, problem: ProblemSpec, raw: dict[str, Any]) -> list[str]:
    langs = [s.get("lang", "en") for s in raw.get("statements", [])]
    if project.documents.languages:
        langs = [lang for lang in langs if lang in project.documents.languages]
    return list(dict.fromkeys(langs))


def build_statements(project: ProjectSpec, layout: OutputLayout, toolchain: Toolchain, *,
                     problem_ids: list[str] | None = None, formats: tuple[str, ...] = ("html",)
                     ) -> dict[str, Any]:
    from kabosu.judging.runner import build_problem

    result: dict[str, Any] = {}
    for p in project.problems:
        if problem_ids is not None and p.id not in problem_ids or p.statements is None:
            continue
        build_problem(project, p, layout, toolchain)  # samples must be verified first
        raw = _read_problem_toml(p)
        orig = p.statements.config.parent
        for lang in _languages(project, p, raw):
            stmts = [dict(s, path=_absolute(orig, s["path"])) for s in raw["statements"]
                     if s.get("lang", "en") == lang]
            for fmt in formats:
                root = _stage(project, layout, p, lang, "statements", stmts[:1])
                out = _render(root, fmt)
                dest = layout.area("statements", lang, f"{p.id}.{fmt}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(out, dest)
                assets = out.parent / "assets"
                if assets.is_dir():
                    shutil.copytree(assets, dest.parent / f"{p.id}-assets", dirs_exist_ok=True)
                result[f"{p.id}/{lang}/{fmt}"] = str(dest)
    if not result:
        result["note"] = "no problem has [statements] configured"
    return result


def build_editorials(project: ProjectSpec, layout: OutputLayout, toolchain: Toolchain, *,
                     problem_ids: list[str] | None = None, formats: tuple[str, ...] = ("html",)
                     ) -> dict[str, Any]:
    """Editorials use their own staging; they never enter statement outputs."""
    result: dict[str, Any] = {}
    for p in project.problems:
        if problem_ids is not None and p.id not in problem_ids:
            continue
        for e in p.editorials:
            if p.statements is None:
                # Without statements-manager settings, publish the source as-is.
                dest = layout.area("editorials", e.language, f"{p.id}{e.source.suffix}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(e.source, dest)
                result[f"{p.id}/{e.language}/source"] = str(dest)
                continue
            for fmt in formats:
                root = _stage(project, layout, p, e.language, "editorials",
                              [{"path": str(e.source), "lang": e.language}])
                out = _render(root, fmt)
                dest = layout.area("editorials", e.language, f"{p.id}.{fmt}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(out, dest)
                result[f"{p.id}/{e.language}/{fmt}"] = str(dest)
    return result


def _booklet(project: ProjectSpec, layout: OutputLayout, kind: str, language: str,
             parts: list[tuple[str, Path]]) -> dict[str, Any]:
    if not parts:
        raise DocumentError(f"no {kind} PDFs to assemble for language {language}")
    out = layout.area("problemset" if kind == "statements" else "editorialset", language,
                      "problemset.pdf" if kind == "statements" else "editorialset.pdf")
    out.parent.mkdir(parents=True, exist_ok=True)
    tool = shutil.which("pdfunite")
    if tool is None:
        raise DocumentError("pdfunite (poppler-utils) is needed to assemble booklets")
    cp = subprocess.run([tool, *[str(p) for _, p in parts], str(out)], capture_output=True,
                        text=True)
    if cp.returncode != 0:
        raise DocumentError(f"pdfunite failed: {cp.stderr}")
    manifest = {"language": language, "order": [pid for pid, _ in parts],
                "parts": {pid: sha256_file(p) for pid, p in parts},
                "sha256": sha256_file(out),
                "note": "pages are concatenated in contest order; no cover or table of "
                        "contents is generated"}
    atomic_write_json(out.with_suffix(".json"), manifest)
    return {"path": str(out), **manifest}


def build_problemset(project: ProjectSpec, layout: OutputLayout, toolchain: Toolchain, *,
                     language: str | None = None) -> dict[str, Any]:
    lang = language or project.documents.problemset_language or \
        (project.documents.languages[0] if project.documents.languages else "en")
    build_statements(project, layout, toolchain, formats=("pdf",))
    parts = [(p.id, layout.area("statements", lang, f"{p.id}.pdf")) for p in project.problems
             if layout.area("statements", lang, f"{p.id}.pdf").is_file()]
    missing = [p.id for p in project.problems if (p.id, layout.area(
        "statements", lang, f"{p.id}.pdf")) not in parts]
    if missing:
        raise DocumentError(f"no {lang} statement PDF for: {', '.join(missing)}")
    return _booklet(project, layout, "statements", lang, parts)


def build_editorialset(project: ProjectSpec, layout: OutputLayout, toolchain: Toolchain, *,
                       language: str | None = None) -> dict[str, Any]:
    lang = language or project.documents.problemset_language or "en"
    build_editorials(project, layout, toolchain, formats=("pdf",))
    parts = [(p.id, layout.area("editorials", lang, f"{p.id}.pdf")) for p in project.problems
             if layout.area("editorials", lang, f"{p.id}.pdf").is_file()]
    return _booklet(project, layout, "editorials", lang, parts)


# ---------------------------------------------------------------------------
# Constraint headers
# ---------------------------------------------------------------------------


def constraint_header(project: ProjectSpec, layout: OutputLayout, problem: ProblemSpec
                      ) -> Path | None:
    """Generate the problem's constraint header into its own directory.

    Returns the directory to put first on the include path, or None when the
    problem has no ``params_path``/``constraints``.
    """
    if problem.statements is None:
        return None
    raw = _read_problem_toml(problem)
    if not raw.get("params_path") or raw.get("constraints") is None:
        return None
    stmts = [dict(s, path=_absolute(problem.statements.config.parent, s["path"]))
             for s in raw["statements"][:1]]
    root = _stage(project, layout, problem, "params", "params", stmts)
    cp = subprocess.run([_ss_manager(), "run", str(root / "problem"), "-c"], cwd=root,
                        capture_output=True, text=True, timeout=300)
    header = root / "params" / Path(raw["params_path"]).name
    if cp.returncode != 0 or not header.is_file():
        raise DocumentError(f"constraint header generation failed:\n"
                            f"{(cp.stdout + cp.stderr)[-2000:]}", problem=problem.id)
    return header.parent


def with_constraints(problem: ProblemSpec, spec: ProgramSpec, params_dir: Path | None
                     ) -> ProgramSpec:
    """Put the generated header first and refuse stale same-named copies."""
    if params_dir is None:
        return spec
    for header in params_dir.iterdir():
        stale = spec.source.parent / header.name
        if stale.is_file() and stale.read_bytes() != header.read_bytes():
            raise DocumentError(
                f"{stale} shadows the generated constraint header: a quoted include would "
                "read this stale copy first", problem=problem.id, file=stale,
                hint="delete it (kabosu generates the header) or regenerate it")
    return dataclasses.replace(spec, include_dirs=(params_dir, *spec.include_dirs))
