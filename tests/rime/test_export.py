"""kabosu -> Rime export runs on the pinned Rime without kabosu installed."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from kabosu.build.output import OutputLayout
from kabosu.cli.main import main
from kabosu.compat.rime.exporter import export_rime
from kabosu.config.loader import load_project
from kabosu.infrastructure.fs import read_json
from kabosu.judging.runner import RunOptions, run_tests
from kabosu.toolchains.toolchain import load_toolchain
from tests.conftest import requires_gxx, requires_rime
from tests.rime.helpers import rime_summary

KINDS = ("checker", "interactive", "multi-pass", "multi-process", "run-twice")

# Extra solutions that must fail with a specific verdict in a specific stage.
BAD = {
    "aplusb": {
        "tle": ("#include <iostream>\nint main(){long long a,b;std::cin>>a>>b;"
                "if(a==1&&b==2){volatile long long s=0;for(;;)s++;}std::cout<<a+b<<'\\n';}",
                ["TLE"]),
        "re": ("#include <iostream>\n#include <cstdlib>\nint main(){long long a,b;"
               "std::cin>>a>>b;if(a==1)std::abort();std::cout<<a+b<<'\\n';}", ["RE"]),
        "mle": ("#include <iostream>\n#include <vector>\nint main(){long long a,b;std::cin>>a>>b;"
                "if(a==1){std::vector<char> v(1LL<<30,1);volatile long long t=0;"
                "for(size_t i=0;i<v.size();i+=4096)t+=v[i];std::cout<<t;}"
                "std::cout<<a+b<<'\\n';}", ["MLE"]),
    },
    "interactive": {
        "tle": ("#include <unistd.h>\nint main(){for(;;)pause();}", ["TLE"]),
        "re": ("#include <cstdlib>\nint main(){std::abort();}", ["RE"]),
    },
    "multi-pass": {
        # Fails only in pass 2 (input starts with "decode").
        "tle2": ("#include <iostream>\n#include <string>\nint main(){std::string k,v;"
                 "std::cin>>k>>v;if(k==\"decode\"){volatile long long s=0;for(;;)s++;}"
                 "std::cout<<\"abc\"<<'\\n';}", ["TLE"]),
        "re2": ("#include <iostream>\n#include <string>\n#include <cstdlib>\nint main(){"
                "std::string k,v;std::cin>>k>>v;if(k==\"decode\")std::abort();"
                "std::cout<<\"abc\"<<'\\n';}", ["RE"]),
        # Writes a file in pass 1 and expects it in pass 2: must fail (fresh dirs).
        "state": ("#include <fstream>\n#include <iostream>\n#include <string>\nint main(){"
                  "std::string k,v;std::cin>>k>>v;if(k==\"encode\"){std::ofstream(\"m\")<<v;"
                  "std::cout<<\"q\"<<'\\n';return 0;}std::ifstream f(\"m\");std::string x;"
                  "if(!(f>>x))return 7;std::cout<<x<<'\\n';}", ["RE"]),
    },
    "multi-process": {
        "hang2": ("#include <algorithm>\n#include <iostream>\n#include <string>\n"
                  "#include <unistd.h>\nint main(){int r;std::string s;std::cin>>r>>s;"
                  "if(r==2)for(;;)pause();std::reverse(s.begin(),s.end());"
                  "std::cout<<s<<std::endl;}", ["TLE"]),
    },
    "run-twice": {
        "tle2": ("#include <iostream>\n#include <string>\nint main(){std::string k,v;"
                 "std::cin>>k>>v;if(k==\"decode\"){volatile long long s=0;for(;;)s++;}"
                 "std::cout<<\"abc\"<<'\\n';}", ["TLE"]),
    },
}


def make_project(root: Path) -> Path:
    assert main(["init", str(root), "--id", "demo"]) == 0
    for k in KINDS:
        assert main(["add", str(root), "problem", k, "--kind", k]) == 0
    for pid, sols in BAD.items():
        pdir = root / pid
        cfg = pdir / "kabosu.toml"
        text = cfg.read_text().replace("time_seconds = 2.0", "time_seconds = 0.5")
        extra = "".join(f', "{sid}"' for sid in sols)
        text = text.replace('"wrong"]', f'"wrong"{extra}]')
        cfg.write_text(text)
        for sid, (src, verdicts) in sols.items():
            sdir = pdir / sid
            sdir.mkdir(parents=True)
            (sdir / "main.cpp").write_text(src + "\n")
            vs = ", ".join(f'"{v}"' for v in verdicts)
            (sdir / "kabosu.toml").write_text(
                f'schema_version = 1\nkind = "solution"\nid = "{sid}"\nsource = "main.cpp"\n'
                f'[expect]\nresult = "rejected"\nverdicts = [{vs}]\n')
    for pid in KINDS:
        if pid not in BAD:
            cfg = root / pid / "kabosu.toml"
            cfg.write_text(cfg.read_text().replace("time_seconds = 2.0", "time_seconds = 0.5"))
    return root


def kabosu_results(root: Path, config_mode: str | None = None) -> dict[tuple[str, str], bool]:
    project = load_project(root, config_mode)
    layout = OutputLayout(project.output_dir)
    layout.ensure()
    report = run_tests(project, layout, load_toolchain(project.root), RunOptions(jobs=4))
    assert not report.errors, report.errors
    return {(r.problem_id, r.solution_id): (r.expected.satisfied and r.error is None)
            for r in report.results}


def native_files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("kabosu.toml"))
            if "kabosu-out" not in p.parts}


@pytest.fixture(scope="module")
def exported(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, dict]:
    base = tmp_path_factory.mktemp("export")
    root = make_project(base / "demo")
    native = kabosu_results(root)
    before = native_files(root)
    project = load_project(root)
    layout = OutputLayout(project.output_dir)
    rep = export_rime(project, layout, load_toolchain(root))
    assert rep.ok, rep.render()
    manifest = read_json(layout.area("reports", "export-rime.json"))
    return root, native, {"before": before, "manifest": manifest}


@requires_gxx
@pytest.mark.slow
def test_export_writes_next_to_native_files(exported: tuple[Path, dict, dict]) -> None:
    root, _, info = exported
    after = native_files(root)
    assert set(after) == set(info["before"])
    for name, data in info["before"].items():
        if name != "kabosu.toml":
            assert after[name] == data, name   # problem/solution/testset configs untouched
    assert b'default_config_mode = "native"' in after["kabosu.toml"]
    assert (root / "PROJECT").is_file() and (root / "aplusb" / "PROBLEM").is_file()
    assert (root / "aplusb" / "reference" / "SOLUTION").is_file()
    assert (root / "aplusb" / "rime-tests" / "TESTSET").is_file()
    assert load_project(root).config_mode == "native"
    assert load_project(root, "rime").config_mode == "rime"
    # Re-exporting replaces only what kabosu generated.
    project = load_project(root)
    assert export_rime(project, OutputLayout(project.output_dir), load_toolchain(root)).ok


@requires_gxx
@pytest.mark.slow
def test_native_expectations_hold(exported: tuple[Path, dict, dict]) -> None:
    _, native, _ = exported
    assert all(native.values()), {k: v for k, v in native.items() if not v}
    assert len(native) == 12 + sum(len(v) for v in BAD.values())


def _env_without_kabosu() -> dict[str, str]:
    env = dict(os.environ)
    venv_bin = str(Path(__file__).resolve().parents[2] / ".venv" / "bin")
    env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if p != venv_bin)
    env.pop("VIRTUAL_ENV", None)
    env.pop("PYTHONPATH", None)
    return env


@requires_rime
@requires_gxx
@pytest.mark.rime
@pytest.mark.slow
def test_snapshot_runs_on_rime_without_kabosu(exported: tuple[Path, dict, dict]) -> None:
    out, native, _ = exported
    env = _env_without_kabosu()
    probe = subprocess.run(["python3", "-c", "import kabosu"], env=env, capture_output=True)
    assert probe.returncode != 0, "kabosu must not be importable for this test"
    old = os.environ.copy()
    os.environ.clear()
    os.environ.update(env)
    try:
        rime = rime_summary(out)
    finally:
        os.environ.clear()
        os.environ.update(old)
    assert rime == native


@requires_gxx
@pytest.mark.slow
def test_reimport_round_trip(exported: tuple[Path, dict, dict]) -> None:
    root, native, info = exported
    manifest = info["manifest"]
    again = load_project(root, "rime")
    layout = OutputLayout(again.output_dir)
    layout.ensure()
    report = run_tests(again, layout, load_toolchain(root), RunOptions(jobs=4))
    got = {(r.problem_id, r.solution_id): r.expected.satisfied and r.error is None
           for r in report.results}
    assert got == native
    # Same case list and data.
    for p in manifest["problems"]:
        ts = read_json(layout.testset_dir(p["id"], p["testset"]) / "manifest.json")
        reimported = {c["id"]: {"in": c["input_sha256"], "ans": c["answer_sha256"]}
                      for c in ts["cases"]}
        assert reimported == p["cases"], p["id"]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@requires_rime
@requires_gxx
@pytest.mark.rime
@pytest.mark.slow
def test_regenerable_hashes_match(exported: tuple[Path, dict, dict], tmp_path: Path) -> None:
    import shutil

    root, _, _ = exported
    out = tmp_path / "regen"
    shutil.copytree(root, out, ignore=shutil.ignore_patterns("kabosu-out", "rime-out"))
    project = load_project(out)
    layout = OutputLayout(project.output_dir)
    layout.ensure()
    rep = export_rime(project, layout, load_toolchain(out), mode="regenerable")
    assert rep.ok, rep.render()
    manifest = read_json(layout.area("reports", "export-rime.json"))
    # Generated inputs are not shipped: Rime must regenerate them.
    assert not (out / "aplusb" / "rime-tests" / "random-01.in").exists()
    cp = subprocess.run(["rime", "build"], cwd=out, capture_output=True, text=True,
                        env=_env_without_kabosu(), timeout=900)
    assert cp.returncode == 0, cp.stdout[-3000:]
    for p in manifest["problems"]:
        built = out / p["id"] / "rime-out" / p["testset"]
        for cid, h in p["cases"].items():
            assert _sha(built / f"{cid}.in") == h["in"], (p["id"], cid)
            assert _sha(built / f"{cid}.diff") == h["ans"], (p["id"], cid)
