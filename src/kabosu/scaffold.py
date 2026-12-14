"""``kabosu init`` and ``kabosu add``: create projects, problems, solutions, testsets."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from kabosu import scaffold_sources as S
from kabosu.config.loader import find_config_file, parse_file
from kabosu.config.writer import append_to_array, write_new
from kabosu.errors import KabosuError

PROBLEM_KINDS = ("batch", "checker", "interactive", "multi-pass", "multi-process", "run-twice")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]*$")


def _check_name(name: str) -> None:
    if not NAME_RE.match(name):
        raise KabosuError(f"invalid name {name!r}", hint="use letters, digits, _ . + -")


def _write(path: Path, text: str) -> None:
    if path.exists():
        raise KabosuError(f"refusing to overwrite existing file {path}", file=path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _cfg(directory: Path, fmt: str, data: dict[str, Any]) -> Path:
    path = directory / f"kabosu.{fmt}"
    if find_config_file(directory) is not None:
        raise KabosuError(f"{directory} already has a kabosu config", file=directory)
    directory.mkdir(parents=True, exist_ok=True)
    write_new(path, data)
    return path


def init_project(path: Path, fmt: str, project_id: str | None = None,
                 with_example: bool = True) -> Path:
    if fmt == "rime":
        return init_rime_project(path, project_id)
    if fmt not in ("toml", "json"):
        raise KabosuError(f"unknown format {fmt!r}", hint="toml, json or rime")
    path.mkdir(parents=True, exist_ok=True)
    pid = project_id or path.resolve().name
    _check_name(pid)
    data: dict[str, Any] = {
        "schema_version": 1,
        "kind": "project",
        "id": pid,
        "output_dir": "kabosu-out",
        "master_seed": "0123456789abcdef",
        "problems": [],
        "defaults": {"cxx": {"standard": "c++23", "flags": ["-O2", "-Wall", "-Wextra"]}},
    }
    cfg = _cfg(path, fmt, data)
    (path / "common").mkdir(exist_ok=True)
    _write(path / ".gitignore", "kabosu-out/\nrime-out/\n")
    if with_example:
        add_problem(path, "aplusb", "batch", label="A")
    return cfg


def _project_format(root: Path) -> tuple[Path, str]:
    cfg = find_config_file(root)
    if cfg is None or parse_file(cfg).get("kind") != "project":
        raise KabosuError(f"{root} is not a kabosu project root", file=root)
    return cfg, cfg.suffix[1:]


def add_problem(root: Path, name: str, kind: str = "batch", label: str | None = None) -> Path:
    _check_name(name)
    if kind not in PROBLEM_KINDS:
        raise KabosuError(f"unknown problem kind {kind!r}", hint=", ".join(PROBLEM_KINDS))
    proj_cfg, fmt = _project_format(root)
    pdir = root / "problems" / name
    if pdir.exists():
        raise KabosuError(f"{pdir} already exists", file=pdir)
    t = _TEMPLATES[kind]
    judge: dict[str, Any] = dict(t["judge"])
    problem: dict[str, Any] = {
        "schema_version": 1, "kind": "problem", "id": name, "title": t["title"],
        "solutions": ["solutions/reference", "solutions/wrong"], "testsets": ["tests"],
        "reference_solution": "reference",
        "limits": {"time_seconds": 2.0, "memory_mib": 256},
        "judge": judge,
    }
    if "execution" in t:
        problem["execution"] = t["execution"]
    _cfg(pdir, fmt, problem)
    for rel, text in t["judge_files"].items():
        _write(pdir / rel, text)
    _solution(pdir / "solutions" / "reference", fmt, "reference", t["reference"], None)
    _solution(pdir / "solutions" / "wrong", fmt, "wrong", t["wrong"],
              {"result": "rejected", "verdicts": t["wrong_verdicts"]})
    tdir = pdir / "tests"
    _write(tdir / "generator.cpp", t["generator"])
    _write(tdir / "validator.cpp", t["validator"])
    for rel, text in t["static"].items():
        _write(tdir / rel, text)
    cases = [{"id": f"random-{i:02d}", "generator": "random", "args": t["gen_args"]}
             for i in range(1, 6)]
    _cfg(tdir, fmt, {
        "schema_version": 1, "kind": "testset", "id": "tests",
        "static_inputs": ["*.in"], "samples": ["00-sample*"],
        "generators": [{"id": "random", "source": "generator.cpp"}],
        "validators": [{"id": "validator", "source": "validator.cpp"}],
        "cases": cases,
    })
    _register_problem(proj_cfg, name, label)
    return pdir


def _register_problem(proj_cfg: Path, name: str, label: str | None) -> None:
    if proj_cfg.suffix == ".toml":
        import tomlkit

        doc = tomlkit.parse(proj_cfg.read_text(encoding="utf-8"))
        problems = doc.get("problems")
        entry = tomlkit.inline_table()
        entry.update({"id": name, "path": f"problems/{name}"})
        if label:
            entry["label"] = label
        if problems is None or len(problems) == 0:
            aot = tomlkit.aot()
            tbl = tomlkit.table()
            tbl.update(dict(entry))
            aot.append(tbl)
            if "problems" in doc:
                del doc["problems"]
            doc.append("problems", aot)
        else:
            tbl = tomlkit.table()
            tbl.update(dict(entry))
            problems.append(tbl)
        proj_cfg.write_text(tomlkit.dumps(doc), encoding="utf-8")
    else:
        import json

        data = json.loads(proj_cfg.read_text(encoding="utf-8"))
        e: dict[str, Any] = {"id": name, "path": f"problems/{name}"}
        if label:
            e["label"] = label
        data["problems"].append(e)
        write_new(proj_cfg, data)


def _solution(sdir: Path, fmt: str, sid: str, source: str, expect: dict[str, Any] | None
              ) -> None:
    _write(sdir / "main.cpp", source)
    data: dict[str, Any] = {"schema_version": 1, "kind": "solution", "id": sid,
                            "source": "main.cpp"}
    if expect:
        data["expect"] = expect
    _cfg(sdir, fmt, data)


def add_solution(problem_dir: Path, name: str, language: str = "cxx",
                 rejected: bool = False) -> Path:
    _check_name(name)
    cfg = find_config_file(problem_dir)
    if cfg is None or parse_file(cfg).get("kind") != "problem":
        raise KabosuError(f"{problem_dir} is not a problem directory", file=problem_dir)
    fmt = cfg.suffix[1:]
    sdir = problem_dir / "solutions" / name
    ext = {"cxx": "cpp", "c": "c", "python": "py"}[language]
    body = {"cxx": "#include <iostream>\n\nint main() {\n}\n",
            "c": "int main(void) { return 0; }\n",
            "python": "import sys\n"}[language]
    _write(sdir / f"main.{ext}", body)
    data: dict[str, Any] = {"schema_version": 1, "kind": "solution", "id": name,
                            "source": f"main.{ext}"}
    if rejected:
        data["expect"] = {"result": "rejected"}
    _cfg(sdir, fmt, data)
    append_to_array(cfg, "solutions", f"solutions/{name}")
    return sdir


def add_testset(problem_dir: Path, name: str) -> Path:
    _check_name(name)
    cfg = find_config_file(problem_dir)
    if cfg is None or parse_file(cfg).get("kind") != "problem":
        raise KabosuError(f"{problem_dir} is not a problem directory", file=problem_dir)
    fmt = cfg.suffix[1:]
    tdir = problem_dir / name
    _cfg(tdir, fmt, {"schema_version": 1, "kind": "testset", "id": name,
                     "static_inputs": ["*.in"]})
    append_to_array(cfg, "testsets", name)
    return tdir


# ---------------------------------------------------------------------------
# Rime-format skeleton
# ---------------------------------------------------------------------------


def init_rime_project(path: Path, project_id: str | None = None) -> Path:
    """Create a Rime (Plus) project skeleton with one A+B problem."""
    path.mkdir(parents=True, exist_ok=True)
    if (path / "PROJECT").exists():
        raise KabosuError(f"{path} already has a PROJECT file", file=path)
    _write(path / "PROJECT", "# -*- coding: utf-8; mode: python -*-\n"
           "use_plugin('rime_plus')\n\nproject(library_dir='common', "
           "required_rime_plus_version='1.0.0')\n")
    (path / "common").mkdir(exist_ok=True)
    from kabosu.toolchains.toolchain import bundled_include_dir

    for header in ("testlib.h", "kabosu_random.hpp"):
        _write(path / "common" / header, (bundled_include_dir() / header).read_text())
    p = path / "aplusb"
    _write(p / "PROBLEM", "# -*- coding: utf-8; mode: python -*-\n"
           "problem(time_limit=2.0, id='A', title='A + B', reference_solution='reference')\n")
    _write(p / "reference" / "main.cpp", S.BATCH_REFERENCE)
    _write(p / "reference" / "SOLUTION", "cxx_solution(src='main.cpp', flags=['-std=c++17'])\n")
    _write(p / "wrong" / "main.cpp", S.BATCH_WRONG)
    _write(p / "wrong" / "SOLUTION",
           "cxx_solution(src='main.cpp', flags=['-std=c++17'], challenge_cases=[])\n"
           "expected_verdicts([WA])\n")
    _write(p / "tests" / "validator.cpp", S.BATCH_VALIDATOR)
    _write(p / "tests" / "00-sample1.in", "1 2\n")
    _write(p / "tests" / "00-sample1.diff", "3\n")
    _write(p / "tests" / "10-large.in", "1000000000 1000000000\n")
    _write(p / "tests" / "11-negative.in", "-5 3\n")
    _write(p / "tests" / "TESTSET",
           "cxx_validator(src='validator.cpp', dependency=['testlib.h'])\n")
    return path / "PROJECT"


# ---------------------------------------------------------------------------
# Template table
# ---------------------------------------------------------------------------

_TEMPLATES: dict[str, dict[str, Any]] = {
    "batch": {
        "title": "A + B",
        "judge": {"kind": "batch", "comparison": "tokens"},
        "judge_files": {},
        "reference": S.BATCH_REFERENCE, "wrong": S.BATCH_WRONG, "wrong_verdicts": ["WA"],
        "generator": S.BATCH_GENERATOR, "validator": S.BATCH_VALIDATOR,
        "gen_args": ["{seed}", "1000000000"],
        "static": {"00-sample1.in": "1 2\n", "00-sample1.ans": "3\n",
                   "10-large.in": "1000000000 1000000000\n", "11-negative.in": "-5 3\n"},
    },
    "checker": {
        "title": "Split N",
        "judge": {"kind": "batch", "comparison": "checker",
                  "checker": {"source": "judge/checker.cpp", "protocol": "testlib-checker"}},
        "judge_files": {"judge/checker.cpp": S.CHECKER_CHECKER},
        "reference": S.CHECKER_REFERENCE, "wrong": S.CHECKER_WRONG, "wrong_verdicts": ["WA"],
        "generator": S.CHECKER_GENERATOR, "validator": S.CHECKER_VALIDATOR,
        "gen_args": ["{seed}"],
        "static": {"00-sample1.in": "5\n", "10-zero.in": "0\n"},
    },
    "interactive": {
        "title": "Guess the Number",
        "judge": {"kind": "interactive",
                  "interactor": {"source": "judge/interactor.cpp",
                                 "protocol": "testlib-interactor"}},
        "judge_files": {"judge/interactor.cpp": S.INTERACTIVE_INTERACTOR},
        "reference": S.INTERACTIVE_REFERENCE, "wrong": S.INTERACTIVE_WRONG,
        "wrong_verdicts": ["WA", "TLE"],
        "generator": S.INTERACTIVE_GENERATOR, "validator": S.INTERACTIVE_VALIDATOR,
        "gen_args": ["{seed}"],
        "static": {"00-sample1.in": "3\n", "10-max.in": "1000000000\n"},
    },
    "multi-pass": {
        "title": "Encode and Decode",
        "judge": {"kind": "communication", "protocol": "domjudge-validator-v9",
                  "manager": "judge/manager.cpp"},
        "execution": {"mode": "multi-pass", "max_passes": 2},
        "judge_files": {"judge/manager.cpp": S.MULTIPASS_MANAGER},
        "reference": S.MULTIPASS_REFERENCE, "wrong": S.MULTIPASS_WRONG, "wrong_verdicts": ["WA"],
        "generator": S.MULTIPASS_GENERATOR, "validator": S.MULTIPASS_VALIDATOR,
        "gen_args": ["{seed}"],
        "static": {"00-sample1.in": "encode 42\n", "10-zero.in": "encode 0\n"},
    },
    "multi-process": {
        "title": "Relay",
        "judge": {"kind": "communication", "protocol": "yukicoder-communication",
                  "manager": "judge/manager.cpp"},
        "execution": {"mode": "multi-process", "processes": 2},
        "judge_files": {"judge/manager.cpp": S.MULTIPROCESS_MANAGER},
        "reference": S.MULTIPROCESS_REFERENCE, "wrong": S.MULTIPROCESS_WRONG,
        "wrong_verdicts": ["WA"],
        "generator": S.MULTIPROCESS_GENERATOR, "validator": S.MULTIPROCESS_VALIDATOR,
        "gen_args": ["{seed}"],
        "static": {"00-sample1.in": "kabosu\n"},
    },
    "run-twice": {
        "title": "Encode Twice",
        "judge": {"kind": "communication", "comparison": "checker",
                  "checker": {"source": "judge/checker.cpp", "protocol": "testlib-checker"},
                  "transformer": "judge/transformer.cpp"},
        "execution": {"mode": "run-twice", "first_run": "batch", "second_run": "batch"},
        "judge_files": {"judge/transformer.cpp": S.RUNTWICE_TRANSFORMER,
                        "judge/checker.cpp": S.RUNTWICE_CHECKER},
        "reference": S.RUNTWICE_REFERENCE, "wrong": S.RUNTWICE_WRONG, "wrong_verdicts": ["WA"],
        "generator": S.RUNTWICE_GENERATOR, "validator": S.RUNTWICE_VALIDATOR,
        "gen_args": ["{seed}"],
        "static": {"00-sample1.in": "encode 42\n"},
    },
}
