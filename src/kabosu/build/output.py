"""Layout of ``kabosu-out`` and safe cleaning."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from kabosu.errors import KabosuError
from kabosu.infrastructure.fs import atomic_write_json, read_json

MARKER = ".kabosu-output.json"
LAYOUT_VERSION = 1
#: Directories removed by a normal ``kabosu clean``.
BUILD_AREAS = ("build", "testsets", "runs", "statements", "editorials", "problemset",
               "editorialset", "packages", "exports", "reports", "work")
#: Kept unless ``clean --all``: upload state is needed to resume and match remote IDs.
PRESERVED_AREAS = ("uploads",)


@dataclass(frozen=True)
class OutputLayout:
    root: Path

    def ensure(self) -> None:
        marker = self.root / MARKER
        if self.root.exists() and not marker.exists() and any(self.root.iterdir()):
            raise KabosuError(f"{self.root} exists but is not managed by kabosu", file=self.root,
                              hint="choose another output_dir or remove the directory")
        self.root.mkdir(parents=True, exist_ok=True)
        if not marker.exists():
            atomic_write_json(marker, {"tool": "kabosu", "layout": LAYOUT_VERSION})

    def area(self, name: str, *parts: str) -> Path:
        return self.root.joinpath(name, *parts)

    def program_dir(self, problem: str, role: str, program_id: str) -> Path:
        return self.area("build", problem, role, program_id)

    def testset_dir(self, problem: str, testset: str) -> Path:
        return self.area("testsets", problem, testset)

    def run_dir(self, problem: str, testset: str, solution: str) -> Path:
        return self.area("runs", problem, testset, solution)

    def work_dir(self, *parts: str) -> Path:
        return self.area("work", *parts)

    def clean(self, problems: list[str] | None = None, everything: bool = False) -> list[Path]:
        """Remove generated files; returns what was removed."""
        marker = self.root / MARKER
        if not self.root.exists():
            return []
        if not marker.exists():
            raise KabosuError(f"refusing to clean {self.root}: no {MARKER} marker",
                              file=self.root)
        data = read_json(marker)
        if data.get("tool") != "kabosu":
            raise KabosuError(f"refusing to clean {self.root}: unknown marker", file=self.root)
        areas = list(BUILD_AREAS) + (list(PRESERVED_AREAS) if everything else [])
        removed = []
        for area in areas:
            base = self.root / area
            if not base.exists():
                continue
            targets = [base] if problems is None else [base / p for p in problems]
            for t in targets:
                if t.exists():
                    shutil.rmtree(t)
                    removed.append(t)
        return removed
