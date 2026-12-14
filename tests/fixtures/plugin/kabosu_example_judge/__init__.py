"""A minimal third-party judge adapter used to test the extension contract.

It lives outside the kabosu package and is registered only through the
``kabosu.judges`` entry-point group.
"""

from __future__ import annotations

import json

from kabosu.judges.base import JUDGE_API_VERSION, JudgeCapabilities
from kabosu.judging.runner import build_problem
from kabosu.model.conversion import ConversionReport


class ExampleJudge:
    name = "example-judge"
    api_version = JUDGE_API_VERSION

    def capabilities(self):
        return JudgeCapabilities(problem_kinds=("batch",), formats=("json-lines",))

    def diagnose(self, project, name, conf):
        return [("ok", "nothing to check")]

    def export(self, project, layout, toolchain, *, problem_ids=None):
        out = []
        for p in project.problems:
            if problem_ids is not None and p.id not in problem_ids:
                continue
            pb = build_problem(project, p, layout, toolchain)
            path = layout.area("packages", self.name, f"{p.id}.jsonl")
            path.parent.mkdir(parents=True, exist_ok=True)
            rep = ConversionReport(target=self.name, output=path, mode="jsonl")
            with open(path, "w") as f:
                for ts in pb.testsets:
                    for c in ts.cases:
                        f.write(json.dumps({"id": c.id, "in": c.input.read_text()}) + "\n")
            if p.judge.mode != "batch":
                rep.add("unsupported", p.id, f"{p.judge.mode} is not supported")
            out.append(rep)
        return out


class OldJudge(ExampleJudge):
    name = "old-judge"
    api_version = 0
