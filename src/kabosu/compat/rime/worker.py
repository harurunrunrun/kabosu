"""Collect the known Rime DSL calls from a Rime project.

Run as a separate Python 3 process:

    python -m kabosu.compat.rime.worker PROJECT_ROOT

It prints one JSON document on stdout. Rime configuration files are
Python programs, so this worker *executes* them with stub functions that
only record calls. A separate process keeps the configuration code away
from kabosu's own state; it is not a security sandbox.

Unknown names are reported as errors (never silently ignored).
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from typing import Any

#: Code prefixes known from Rime core, rime_plus and testlib_checker.
CODE_PREFIXES = ("c", "cxx", "kotlin", "java", "rust", "go", "script", "cs", "js", "hs",
                 "testlib", "auto")
CODE_ROLES_SOLUTION = ("solution",)
CODE_ROLES_TESTSET = ("generator", "validator", "judge", "reactive")
KNOWN_PLUGINS = ("rime_plus", "testlib_checker", "wikify", "wikify_full", "htmlify_full",
                 "markdownify_full", "merged_test", "summary", "judge_system.domjudge",
                 "judge_system.atcoder", "judge_system.aoj", "judge_system.hacker_rank",
                 "example")


class Marker:
    def __init__(self, kind: str, name: str) -> None:
        self.kind = kind
        self.name = name


def jsonable(v: Any) -> Any:
    if isinstance(v, Marker):
        return {"__rime__": v.kind, "name": v.name}
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [jsonable(x) for x in v]
    if v is None or isinstance(v, bool | int | float | str):
        return v
    if callable(v):
        return {"__rime__": "callable", "name": getattr(v, "__name__", repr(v))}
    return {"__rime__": "object", "repr": repr(v)}


class Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def fn(self, name: str) -> Any:
        def record(*args: Any, **kwargs: Any) -> Any:
            self.calls.append({"call": name, "args": jsonable(list(args)),
                               "kwargs": jsonable(kwargs)})
            if name == "casenum_replace":
                return Marker("casenum_replace", json.dumps(jsonable([args, kwargs])))
            return None

        record.__name__ = name
        return record


def run_file(path: str, namespace: dict[str, Any]) -> dict[str, Any] | None:
    """Execute one Rime config file; return an error dict on failure."""
    try:
        with open(path, encoding="utf-8") as f:
            script = f.read()
    except UnicodeDecodeError as exc:
        return {"file": path, "error": f"not UTF-8: {exc}"}
    try:
        code = compile(script, path, "exec")
    except SyntaxError as exc:
        hint = ""
        if "print " in script or "Missing parentheses" in str(exc):
            hint = " (Python 2 syntax?)"
        return {"file": path, "line": exc.lineno, "error": f"syntax error{hint}: {exc.msg}"}
    configs: dict[str, Any] = {}
    try:
        exec(code, namespace, configs)
    except NameError as exc:
        return {"file": path, "error": f"unknown Rime DSL name: {exc}"}
    except Exception as exc:  # report everything; never pretend success
        tb = traceback.extract_tb(exc.__traceback__)
        line = next((fr.lineno for fr in reversed(tb) if fr.filename == path), None)
        return {"file": path, "line": line, "error": f"{type(exc).__name__}: {exc}"}
    return None


def base_namespace(rec: Recorder) -> dict[str, Any]:
    ns: dict[str, Any] = {"__builtins__": __builtins__}
    return ns


def collect(root: str) -> dict[str, Any]:
    root = os.path.abspath(root)
    out: dict[str, Any] = {"root": root, "errors": [], "problems": []}
    rec = Recorder()
    ns = base_namespace(rec)
    for name in ("use_plugin", "project", "wikify_config", "domjudge_config",
                 "atcoder_config", "aoj_config", "hacker_rank_config"):
        ns[name] = rec.fn(name)
    err = run_file(os.path.join(root, "PROJECT"), ns)
    if err:
        out["errors"].append(err)
    out["project_calls"] = rec.calls
    plugins = [c["args"][0] for c in rec.calls if c["call"] == "use_plugin" and c["args"]]
    out["plugins"] = plugins
    for p in plugins:
        if p not in KNOWN_PLUGINS:
            out["errors"].append({"file": os.path.join(root, "PROJECT"),
                                  "error": f"unknown plugin {p!r}"})
    for entry in sorted(os.listdir(root)):
        pdir = os.path.join(root, entry)
        if not os.path.isfile(os.path.join(pdir, "PROBLEM")):
            continue
        out["problems"].append(collect_problem(pdir, entry, out["errors"]))
    return out


def collect_problem(pdir: str, name: str, errors: list[dict[str, Any]]) -> dict[str, Any]:
    rec = Recorder()
    ns = base_namespace(rec)
    for n in ("problem", "domjudge_config", "atcoder_config", "aoj_config",
              "hacker_rank_config"):
        ns[n] = rec.fn(n)
    err = run_file(os.path.join(pdir, "PROBLEM"), ns)
    if err:
        errors.append(err)
    problem: dict[str, Any] = {"name": name, "dir": pdir, "calls": rec.calls, "solutions": [],
                               "testsets": []}
    for entry in sorted(os.listdir(pdir)):
        sub = os.path.join(pdir, entry)
        if os.path.isfile(os.path.join(sub, "SOLUTION")):
            srec = Recorder()
            sns = base_namespace(srec)
            for prefix in CODE_PREFIXES:
                sns[f"{prefix}_solution"] = srec.fn(f"{prefix}_solution")
            sns["expected_verdicts"] = srec.fn("expected_verdicts")
            sns["expected_score"] = srec.fn("expected_score")
            for v in ("AC", "WA", "TLE", "RE"):
                sns[v] = Marker("verdict", v)
            err = run_file(os.path.join(sub, "SOLUTION"), sns)
            if err:
                errors.append(err)
            problem["solutions"].append({"name": entry, "dir": sub, "calls": srec.calls,
                                         "files": sorted(os.listdir(sub))})
        if os.path.isfile(os.path.join(sub, "TESTSET")):
            trec = Recorder()
            tns = base_namespace(trec)
            for prefix in CODE_PREFIXES:
                for role in CODE_ROLES_TESTSET:
                    tns[f"{prefix}_{role}"] = trec.fn(f"{prefix}_{role}")
            for n in ("subtask_testset", "scoring_judge", "merged_testset", "casenum_replace",
                      "icpc_merger", "gcj_merger", "merged_test"):
                tns[n] = trec.fn(n)
            for runner in ("rime_judge_runner", "testlib_judge_runner",
                           "domjudge_judge_runner"):
                tns[runner] = Marker("judge_runner", runner)
            for runner in ("kupc_reactive_runner", "domjudge_reactive_runner",
                           "testlib_reactive_runner", "neerc_reactive_runner"):
                tns[runner] = Marker("reactive_runner", runner)
            err = run_file(os.path.join(sub, "TESTSET"), tns)
            if err:
                errors.append(err)
            problem["testsets"].append({"name": entry, "dir": sub, "calls": trec.calls,
                                        "files": sorted(os.listdir(sub))})
    return problem


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: worker PROJECT_ROOT", file=sys.stderr)
        return 2
    print(json.dumps(collect(sys.argv[1]), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
