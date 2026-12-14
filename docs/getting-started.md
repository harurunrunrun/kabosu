# Getting started

## 1. Create a project

```
kabosu init contest                # TOML (default)
kabosu init contest --format json  # JSON
kabosu init contest --format rime  # a Rime (rime_plus) project skeleton
```

A native project contains:

```
contest/
  kabosu.toml              project: id, master seed, problem order, defaults
  common/                  shared headers (on the include path of every program)
  problems/aplusb/
    kabosu.toml            problem: limits, judge, solutions, testsets
    solutions/reference/   kabosu.toml + main.cpp (expected: accepted)
    solutions/wrong/       kabosu.toml + main.cpp (expected: rejected with WA)
    tests/                 kabosu.toml, static cases, generator, validator
```

## 2. Add problems, solutions and testsets

```
kabosu add . problem split --kind checker --label B
kabosu add problems/split solution greedy --rejected
kabosu add problems/split testset extra
```

`--kind` is one of `batch`, `checker`, `interactive`, `multi-pass`,
`multi-process` and `run-twice`. Each template is a complete problem that
passes `kabosu test`.

## 3. Pin the toolchain

```
kabosu toolchain update
```

This writes `toolchain.lock.json` with the compiler paths, versions and
targets. Later builds fail if the installed tools differ; pass
`--allow-drift` to continue with a warning.

## 4. Build and test

```
kabosu build              # compile programs, generate, validate, make answers
kabosu test -j 4          # run every solution and check its expectation
kabosu test problems/split/solutions/greedy   # one solution
```

The exit status is 0 when every expectation holds, 1 when a check fails and
2 when kabosu could not run (configuration or environment errors). Results
are written to `kabosu-out/reports/test-results.json`; `--json` prints them.

## 5. Export and upload

```
kabosu export domjudge
kabosu upload domjudge --dry-run
kabosu upload domjudge --non-interactive --problemset
kabosu export rime --output ../contest-rime --mode regenerable
```

Uploads first run the local tests and exports again, and refuse to continue
when anything fails. See [judges](judges/) for the configuration of each
target.

## Output layout

| Path | Content |
| --- | --- |
| `kabosu-out/build/<problem>/<role>/<id>/` | compiled programs and their manifests |
| `kabosu-out/testsets/<problem>/<testset>/` | verified `cases/*.in`, `*.ans` and `manifest.json` |
| `kabosu-out/runs/<problem>/<testset>/<solution>/` | per-case outputs, stderr, transcripts, pass logs |
| `kabosu-out/statements/<lang>/`, `editorials/<lang>/` | rendered documents |
| `kabosu-out/problemset/<lang>/problemset.pdf` | problem set booklet |
| `kabosu-out/packages/<target>/` | judge packages |
| `kabosu-out/exports/rime/` | default Rime export location |
| `kabosu-out/reports/` | test results, export reports, wikify output |
| `kabosu-out/uploads/<target>/` | upload state, plans and receipts |
| `kabosu-out/work/` | staging and scratch directories |

`kabosu clean` removes everything except `uploads/`; `kabosu clean --all`
removes that too. kabosu refuses to clean a directory without its marker
file.
