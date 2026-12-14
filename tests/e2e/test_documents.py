"""statements-manager integration (requires ss-manager; PDFs need wkhtmltopdf)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from kabosu.build.output import OutputLayout
from kabosu.cli.main import main
from kabosu.config.loader import load_project
from kabosu.documents import build as docs
from kabosu.errors import KabosuError
from kabosu.toolchains.toolchain import load_toolchain
from tests.conftest import requires_gxx

requires_ss = pytest.mark.skipif(shutil.which("ss-manager") is None,
                                 reason="statements-manager not installed")

PROBLEM_TOML = """id = "aplusb"
params_path = "tests/constraints.hpp"

[[statements]]
path = "statements/ja.md"
lang = "ja"

[[statements]]
path = "statements/en.md"
lang = "en"

[constraints]
MAX_A = 1000000000
"""

GENERATOR = """// Usage: generator SEED
#include <iostream>
#include "constraints.hpp"
#include "kabosu_random.hpp"
int main(int argc, char** argv) {
    kabosu::random::Rng rng(kabosu::random::parse_seed(argv[1]));
    std::cout << rng.uniform_i64(-MAX_A, MAX_A) << ' ' << rng.uniform_i64(-MAX_A, MAX_A) << '\\n';
}
"""


@pytest.fixture
def project_with_docs(tmp_path: Path):
    root = tmp_path / "contest"
    assert main(["init", str(root), "--id", "contest"]) == 0
    p = root / "problems" / "aplusb"
    (p / "problem.toml").write_text(PROBLEM_TOML)
    (p / "statements").mkdir()
    (p / "statements" / "ja.md").write_text(
        "# A + B\n\n$|A|, |B| \\le$ {@constraints.MAX_A}\n\n秘密: 問題文\n\n{@samples.all}\n")
    (p / "statements" / "en.md").write_text(
        "# A + B\n\n$|A|, |B| \\le$ {@constraints.MAX_A}\n\n{@samples.all}\n")
    (p / "editorials").mkdir()
    (p / "editorials" / "ja.md").write_text("# 解説\n\nEDITORIAL-ONLY-TEXT\n")
    (p / "tests" / "generator.cpp").write_text(GENERATOR)
    cfg = p / "kabosu.toml"
    cfg.write_text(cfg.read_text() + '\n[statements]\nprovider = "statements-manager"\n'
                   'config = "problem.toml"\n\n[[editorials]]\nlanguage = "ja"\n'
                   'source = "editorials/ja.md"\n')
    project = load_project(root)
    layout = OutputLayout(project.output_dir)
    layout.ensure()
    return project, layout, load_toolchain(root)


@requires_ss
@requires_gxx
def test_statements_editorials_and_constraints(project_with_docs) -> None:
    project, layout, tc = project_with_docs
    out = docs.build_statements(project, layout, tc)
    ja = Path(out["aplusb/ja/html"]).read_text()
    en = Path(out["aplusb/en/html"]).read_text()
    assert "1,000,000,000" in ja or "10^{9}" in ja or "1000000000" in ja
    assert "1 2" in ja and "3" in en  # verified sample from the testset
    assert "EDITORIAL-ONLY-TEXT" not in ja + en
    # The original tree is untouched: no ss-out, no generated header next to sources.
    p = project.problem("aplusb").directory
    assert not (p / "ss-out").exists()
    assert not (p / "tests" / "constraints.hpp").exists()
    ed = docs.build_editorials(project, layout, tc)
    assert "EDITORIAL-ONLY-TEXT" in Path(ed["aplusb/ja/html"]).read_text()
    # The generator compiled against the generated header.
    hdr = layout.work_dir("params", "params", "aplusb", "params", "constraints.hpp")
    assert "MAX_A" in hdr.read_text()


@requires_ss
@requires_gxx
def test_stale_header_is_rejected(project_with_docs) -> None:
    project, layout, tc = project_with_docs
    p = project.problem("aplusb").directory
    (p / "tests" / "constraints.hpp").write_text("#define MAX_A 5\n")
    from kabosu.judging.runner import build_problem

    with pytest.raises(KabosuError, match="shadows the generated constraint header"):
        build_problem(project, project.problem("aplusb"), layout, tc)


@requires_ss
def test_pdf_needs_engine(project_with_docs, monkeypatch) -> None:
    project, layout, tc = project_with_docs
    monkeypatch.setattr(docs, "pdf_engine_available", lambda: False)
    with pytest.raises(KabosuError, match="wkhtmltopdf"):
        docs.build_problemset(project, layout, tc, language="ja")


def _tiny_pdf(text: str) -> bytes:
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R >>"]
    stream = f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET".encode()
    objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1,
                                                                              xref)
    return bytes(out)


@pytest.mark.skipif(shutil.which("pdfunite") is None, reason="pdfunite missing")
def test_booklet_keeps_contest_order(project_with_docs) -> None:
    project, layout, tc = project_with_docs
    parts = []
    for pid in ("zeta", "alpha"):  # contest order differs from alphabetical order
        f = layout.area("statements", "ja", f"{pid}.pdf")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(_tiny_pdf(pid))
        parts.append((pid, f))
    res = docs._booklet(project, layout, "statements", "ja", parts)
    assert res["order"] == ["zeta", "alpha"]
    data = Path(res["path"]).read_bytes()
    assert data.index(b"zeta") < data.index(b"alpha")
