"""Helpers shared by judge exporters."""

from __future__ import annotations

import shutil
import stat
import zipfile
from pathlib import Path

from kabosu.build.output import OutputLayout
from kabosu.model import ProblemSpec, ProjectSpec, SolutionSpec

ZIP_EPOCH = (2000, 1, 1, 0, 0, 0)


def deterministic_zip(src_dir: Path, zip_path: Path) -> None:
    """Zip ``src_dir`` with sorted entries and fixed timestamps (stable hashes)."""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = zip_path.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(src_dir.rglob("*")):
            if p.is_dir():
                continue
            info = zipfile.ZipInfo(str(p.relative_to(src_dir)), ZIP_EPOCH)
            mode = 0o755 if p.stat().st_mode & stat.S_IXUSR else 0o644
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, p.read_bytes())
    tmp.replace(zip_path)


def fresh(path: Path) -> Path:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def write_exec(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def expected_category(sol: SolutionSpec) -> str:
    """ICPC/DOMjudge submissions/ directory for a solution."""
    exp = sol.expectation
    if exp.result == "accepted":
        return "accepted"
    vs = set(exp.verdicts)
    if vs == {"WA"} or vs == {"WA", "PE"}:
        return "wrong_answer"
    if vs == {"TLE"}:
        return "time_limit_exceeded"
    if vs <= {"RE", "MLE"}:
        return "run_time_error"
    return "rejected"


def statement_pdf(project: ProjectSpec, layout: OutputLayout, problem: ProblemSpec,
                  language: str | None = None) -> Path | None:
    langs = [language] if language else []
    if project.documents.problemset_language:
        langs.append(project.documents.problemset_language)
    langs += list(project.documents.languages)
    for lang in langs:
        p = layout.area("statements", lang, f"{problem.id}.pdf")
        if p.is_file():
            return p
    return None


def std_flag(standard: str | None) -> str:
    return f"-std={standard}" if standard else ""
