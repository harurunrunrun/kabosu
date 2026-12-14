"""Command-line interface. Parsing, display and exit codes only."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kabosu import __version__
from kabosu.errors import KabosuError

EXIT_OK = 0
EXIT_FAILED = 1  # the requested check ran and failed (e.g. a test expectation)
EXIT_ERROR = 2  # kabosu could not do what was asked (config, environment, ...)


@dataclass
class Target:
    project: Any
    problem_ids: list[str] | None
    solution_id: str | None


def resolve_target(args: argparse.Namespace) -> Target:
    from kabosu.config.loader import load_project

    start = Path(getattr(args, "target", None) or ".").resolve()
    project = load_project(start, getattr(args, "config_mode", None))
    problem_ids = None
    solution_id = None
    for p in project.problems:
        if start == p.directory or p.directory in start.parents:
            problem_ids = [p.id]
            for s in p.solutions:
                src_dir = s.config_path.parent if s.config_path else s.program.source.parent
                if start == src_dir or src_dir in start.parents:
                    solution_id = s.id
            break
    return Target(project, problem_ids, solution_id)


def _layout(project: Any) -> Any:
    from kabosu.build.output import OutputLayout

    layout = OutputLayout(project.output_dir)
    layout.ensure()
    return layout


def _emit(args: argparse.Namespace, data: Any, text: str) -> None:
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(text)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_init(args: argparse.Namespace) -> int:
    from kabosu.scaffold import init_project

    cfg = init_project(Path(args.path), args.format, args.id, with_example=not args.empty)
    print(f"created {cfg}")
    return EXIT_OK


def cmd_add(args: argparse.Namespace) -> int:
    from kabosu import scaffold

    parent = Path(args.parent).resolve()
    if args.what == "problem":
        path = scaffold.add_problem(parent, args.name, args.kind, label=args.label)
    elif args.what == "solution":
        path = scaffold.add_solution(parent, args.name, args.language, rejected=args.rejected)
    else:
        path = scaffold.add_testset(parent, args.name)
    print(f"created {path}")
    return EXIT_OK


def cmd_doctor(args: argparse.Namespace) -> int:
    from kabosu.doctor import run_doctor

    report = run_doctor(Path(args.target or "."), getattr(args, "config_mode", None))
    lines = []
    for item in report:
        lines.append(f"[{item['status']:>7}] {item['check']}: {item['detail']}")
    _emit(args, report, "\n".join(lines))
    return EXIT_OK if all(i["status"] != "error" for i in report) else EXIT_FAILED


def _toolchain(args: argparse.Namespace, project: Any) -> Any:
    from kabosu.toolchains.toolchain import load_toolchain

    return load_toolchain(project.root, allow_drift=getattr(args, "allow_drift", False))


def cmd_build(args: argparse.Namespace) -> int:
    from kabosu.judging.runner import build_problem

    t = resolve_target(args)
    layout = _layout(t.project)
    tc = _toolchain(args, t.project)
    for w in tc.warnings:
        print(f"warning: {w}", file=sys.stderr)
    summary = []
    for p in t.project.problems:
        if t.problem_ids is not None and p.id not in t.problem_ids:
            continue
        pb = build_problem(t.project, p, layout, tc, use_cache=not args.no_cache)
        for w in pb.warnings:
            print(f"warning: {w}", file=sys.stderr)
        for ts in pb.testsets:
            summary.append({"problem": p.id, "testset": ts.testset_id, "cases": len(ts.cases),
                            "fingerprint": ts.fingerprint})
            print(f"BUILD {p.id}/{ts.testset_id}: {len(ts.cases)} cases")
        for sid, b in pb.solutions.items():
            print(f"BUILD {p.id}/{sid}: {'up-to-date' if b.cached else 'compiled'}")
    if args.json:
        print(json.dumps(summary, indent=2))
    return EXIT_OK


def cmd_test(args: argparse.Namespace) -> int:
    from kabosu.judging.runner import RunOptions, run_tests

    t = resolve_target(args)
    layout = _layout(t.project)
    tc = _toolchain(args, t.project)
    opts = RunOptions(jobs=args.jobs, use_cache=not args.no_cache, cache_tests=args.cache_tests,
                      keep_going=args.keep_going, precise=args.precise)
    report = run_tests(t.project, layout, tc, opts, t.problem_ids, t.solution_id)
    if args.json:
        print(json.dumps(report.to_json(), indent=2, ensure_ascii=False))
    else:
        for w in report.warnings:
            print(f"warning: {w}")
        for e in report.errors:
            print(f"error: {e}")
        for r in report.results:
            status = "OK  " if r.expected.satisfied and r.error is None else "FAIL"
            detail = r.error or r.expected.detail
            times = [c.time_s for c in r.cases if c.time_s is not None]
            tinfo = f" max {max(times):.2f}s" if times else ""
            cached = " (cached)" if r.cases and all(c.cached for c in r.cases) else ""
            print(f"{status} {r.problem_id}/{r.testset_id} {r.solution_id}: {detail}"
                  f"{tinfo}{cached}")
        print(f"results: {layout.area('reports', 'test-results.json')}")
    return EXIT_OK if report.ok else EXIT_FAILED


def cmd_clean(args: argparse.Namespace) -> int:
    t = resolve_target(args)
    from kabosu.build.output import OutputLayout

    removed = OutputLayout(t.project.output_dir).clean(t.problem_ids, everything=args.all)
    for r in removed:
        print(f"removed {r}")
    return EXIT_OK


def cmd_config_validate(args: argparse.Namespace) -> int:
    t = resolve_target(args)
    print(f"OK {t.project.config_path or t.project.root} ({t.project.config_mode}, "
          f"{len(t.project.problems)} problems)")
    return EXIT_OK


def cmd_config_convert(args: argparse.Namespace) -> int:
    from kabosu.config.convert import convert_tree

    changed = convert_tree(Path(args.target or "."), args.to, keep=args.keep)
    for src, dst in changed:
        print(f"{src} -> {dst}")
    return EXIT_OK


def cmd_toolchain_update(args: argparse.Namespace) -> int:
    from kabosu.config.loader import find_project_root
    from kabosu.toolchains.toolchain import write_lock

    root, _ = find_project_root(Path(args.target or "."), getattr(args, "config_mode", None))
    data = write_lock(root, args.profile, ["c", "cxx", "python"])
    for lang, t in data["tools"].items():
        print(f"{lang}: {t['version']} ({t['path']})")
    print(f"wrote {root / 'toolchain.lock.json'}")
    print("note: kabosu records and verifies installed tools; it does not download compilers.")
    return EXIT_OK


def cmd_import_rime(args: argparse.Namespace) -> int:
    from kabosu.compat.rime.migrate import migrate_rime_project

    report = migrate_rime_project(Path(args.path), Path(args.output), fmt=args.format)
    _emit(args, report, "\n".join(f"{k}: {v}" for k, v in report.items()))
    return EXIT_OK


def cmd_export(args: argparse.Namespace) -> int:
    t = resolve_target(args)
    layout = _layout(t.project)
    tc = _toolchain(args, t.project)
    if args.judge == "rime":
        from kabosu.compat.rime.exporter import export_rime

        out = Path(args.output) if args.output else layout.area("exports", "rime")
        rep = export_rime(t.project, out, layout, tc, mode=args.mode, problem_ids=t.problem_ids,
                          strict=not args.no_strict)
        _emit(args, rep.to_json(), rep.render())
        return EXIT_OK if rep.ok else EXIT_FAILED
    from kabosu.judges.registry import get_adapter

    adapter = get_adapter(args.judge)
    reports = adapter.export(t.project, layout, tc, problem_ids=t.problem_ids)
    ok = True
    for rep in reports:
        print(rep.render())
        ok = ok and rep.ok
    return EXIT_OK if ok else EXIT_FAILED


def cmd_upload(args: argparse.Namespace) -> int:
    from kabosu.judges.registry import get_adapter
    from kabosu.judges.upload import run_upload

    t = resolve_target(args)
    layout = _layout(t.project)
    tc = _toolchain(args, t.project)
    adapter = get_adapter(args.judge)
    result = run_upload(adapter, t.project, layout, tc, problem_ids=t.problem_ids,
                        dry_run=args.dry_run, non_interactive=args.non_interactive,
                        target_name=args.target_name, problemset=args.problemset)
    _emit(args, result.to_json(), result.render())
    return EXIT_OK if result.ok else EXIT_FAILED


def cmd_judges_list(args: argparse.Namespace) -> int:
    from kabosu.judges.registry import all_adapters

    rows = []
    for name, adapter in sorted(all_adapters().items()):
        caps = adapter.capabilities()
        rows.append({"name": name, **caps.to_json()})
    text = "\n".join(
        f"{r['name']:<14} export={','.join(r['problem_kinds'])} upload={r['upload']}"
        for r in rows)
    _emit(args, rows, text)
    return EXIT_OK


def cmd_documents(args: argparse.Namespace) -> int:
    from kabosu.documents import build as docs

    t = resolve_target(args)
    layout = _layout(t.project)
    tc = _toolchain(args, t.project)
    fns: dict[str, Callable[..., Any]] = {
        "statements": docs.build_statements, "editorials": docs.build_editorials,
        "problemset": docs.build_problemset, "editorialset": docs.build_editorialset,
    }
    fn = fns[args.doc]
    kwargs: dict[str, Any] = {"problem_ids": t.problem_ids}
    if args.doc in ("problemset", "editorialset"):
        kwargs = {"language": args.language}
    result = fn(t.project, layout, tc, **kwargs)
    _emit(args, result, "\n".join(f"{k}: {v}" for k, v in result.items()))
    return EXIT_OK


def cmd_wikify(args: argparse.Namespace) -> int:
    from kabosu.reports import wikify

    t = resolve_target(args)
    layout = _layout(t.project)
    tc = _toolchain(args, t.project)
    if args.action == "build":
        out = wikify.build(t.project, layout, style=args.style)
        _emit(args, {k: str(v) for k, v in out.items()},
              "\n".join(f"wrote {v}" for v in out.values()))
        return EXIT_OK
    if args.action == "publish":
        res = wikify.publish(t.project, layout, style=args.style, force=args.force)
        _emit(args, res, f"{res['status']}: {res['page']}")
        return EXIT_OK if res["status"] in ("updated", "unchanged") else EXIT_FAILED
    res = wikify.run(t.project, layout, tc, style=args.style, skip_clean=args.skip_clean,
                     jobs=args.jobs)
    _emit(args, res, f"{res['status']}: {res['page']}")
    return EXIT_OK if res["status"] in ("updated", "unchanged") else EXIT_FAILED


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def _common(p: argparse.ArgumentParser, target: bool = True) -> None:
    if target:
        p.add_argument("target", nargs="?", help="project, problem or solution directory")
    p.add_argument("--config-mode", choices=("native", "rime"),
                   help="select native or Rime configuration explicitly")
    p.add_argument("--json", action="store_true", help="print machine-readable JSON")
    p.add_argument("--allow-drift", action="store_true",
                   help="continue when installed tools differ from toolchain.lock.json")


def _run_opts(p: argparse.ArgumentParser) -> None:
    p.add_argument("-j", "--jobs", type=int, default=1, help="parallel test runs")
    p.add_argument("-k", "--keep-going", action="store_true", default=True)
    p.add_argument("--no-cache", action="store_true", help="ignore build caches")
    p.add_argument("--cache-tests", action="store_true",
                   help="reuse unchanged test results (like Rime -C)")
    p.add_argument("-p", "--precise", action="store_true", help="no concurrent runs")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kabosu", description="kabosu problem toolkit")
    parser.add_argument("--version", action="version", version=f"kabosu {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="create a project")
    p.add_argument("path")
    p.add_argument("--format", choices=("toml", "json", "rime"), default="toml")
    p.add_argument("--id")
    p.add_argument("--empty", action="store_true", help="no example problem")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("add", help="add a problem, solution or testset")
    p.add_argument("parent", help="project root (problem) or problem directory")
    p.add_argument("what", choices=("problem", "solution", "testset"))
    p.add_argument("name")
    p.add_argument("--kind", default="batch",
                   choices=("batch", "checker", "interactive", "multi-pass", "multi-process",
                            "run-twice"))
    p.add_argument("--label")
    p.add_argument("--language", default="cxx", choices=("cxx", "c", "python"))
    p.add_argument("--rejected", action="store_true", help="solution is expected to fail")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("doctor", help="diagnose configuration and environment")
    _common(p)
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("build", help="build programs and test data")
    _common(p)
    _run_opts(p)
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("test", help="test solutions against expectations")
    _common(p)
    _run_opts(p)
    p.set_defaults(func=cmd_test)

    p = sub.add_parser("clean", help="remove generated files")
    _common(p)
    p.add_argument("--all", action="store_true", help="also remove upload state")
    p.set_defaults(func=cmd_clean)

    p = sub.add_parser("config", help="configuration tools")
    csub = p.add_subparsers(dest="config_command", required=True)
    c = csub.add_parser("validate")
    _common(c)
    c.set_defaults(func=cmd_config_validate)
    c = csub.add_parser("convert")
    c.add_argument("target", nargs="?")
    c.add_argument("--to", choices=("json", "toml"), required=True)
    c.add_argument("--keep", action="store_true", help="keep the original files")
    c.set_defaults(func=cmd_config_convert)

    p = sub.add_parser("toolchain", help="toolchain lock")
    tsub = p.add_subparsers(dest="toolchain_command", required=True)
    c = tsub.add_parser("update", help="verify installed tools and write toolchain.lock.json")
    _common(c)
    c.add_argument("--stable", action="store_true", default=True)
    c.add_argument("--profile", default="development")
    c.set_defaults(func=cmd_toolchain_update)

    p = sub.add_parser("import", help="import other formats")
    isub = p.add_subparsers(dest="import_command", required=True)
    c = isub.add_parser("rime", help="migrate a Rime project to native configuration")
    c.add_argument("path")
    c.add_argument("--output", required=True)
    c.add_argument("--format", choices=("toml", "json"), default="toml")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=cmd_import_rime)

    p = sub.add_parser("export", help="export for a judge or for Rime")
    p.add_argument("judge")
    _common(p)
    p.add_argument("--output")
    p.add_argument("--mode", choices=("snapshot", "regenerable"), default="snapshot")
    p.add_argument("--no-strict", action="store_true")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("upload", help="upload to a judge")
    p.add_argument("judge")
    _common(p)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--non-interactive", action="store_true")
    p.add_argument("--target-name", help="name of the [judges.NAME] connection")
    p.add_argument("--problemset", action="store_true",
                   help="also upload the contest problem set PDF (DOMjudge)")
    p.set_defaults(func=cmd_upload)

    p = sub.add_parser("judges", help="judge adapters")
    jsub = p.add_subparsers(dest="judges_command", required=True)
    c = jsub.add_parser("list")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=cmd_judges_list)

    for doc in ("statements", "editorials", "problemset", "editorialset"):
        p = sub.add_parser(doc, help=f"{doc} documents")
        dsub = p.add_subparsers(dest=f"{doc}_command", required=True)
        c = dsub.add_parser("build")
        _common(c)
        if doc in ("problemset", "editorialset"):
            c.add_argument("--language")
        c.set_defaults(func=cmd_documents, doc=doc)

    p = sub.add_parser("wikify", help="test status report for PukiWiki")
    wsub = p.add_subparsers(dest="action", required=True)
    for action in ("build", "publish", "run"):
        c = wsub.add_parser(action)
        _common(c)
        c.add_argument("--style", choices=("summary", "full"))
        if action == "publish":
            c.add_argument("--force", action="store_true",
                           help="overwrite a page edited by someone else")
        if action == "run":
            c.add_argument("--skip-clean", action="store_true")
            c.add_argument("-j", "--jobs", type=int, default=1)
        c.set_defaults(func=cmd_wikify)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KabosuError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"error": exc.to_json()}, indent=2, ensure_ascii=False))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
