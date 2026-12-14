# Rime compatibility

Baseline: Rime `46b39bc451b5e3bc84d2dc83c2d16bf693ca7be4`. The local
reference install was rime 2.2.1, which differs from the baseline only in
`plugins/judge_system/domjudge.py`.

## Running Rime projects

kabosu finds a Rime project through `PROJECT` and runs it without
modifying any file. Generated files go to `kabosu-out/`, never `rime-out/`.

`PROJECT`, `PROBLEM`, `SOLUTION` and `TESTSET` are Python programs.
`kabosu.compat.rime.worker` executes them in a separate Python 3 process,
with recording stubs for the known DSL. A separate process is not a
security sandbox: only open projects you trust. Unknown DSL names, unknown
plugins, Python 2 syntax and recognised-but-unsupported features are
errors, never silently ignored.

Recognised plugins: `rime_plus`, `testlib_checker`, `wikify`, `wikify_full`,
`htmlify_full`, `markdownify_full`, `merged_test`, `summary` and
`judge_system.{domjudge,atcoder,aoj,hacker_rank}`.

| Rime feature | kabosu |
| --- | --- |
| `*_solution`, `*_generator`, `*_validator`, `*_judge`, `*_reactive` (c, cxx, script, testlib, java, kotlin, rust, go) | supported (Java, Kotlin, Rust and Go are not covered by tests) |
| C#, JavaScript, Haskell (rime_plus) | reported as unsupported |
| Implicit rime_plus flags (`-std=c++11 -O2`, C `-O2 -lm`, Rust `-C opt-level=2`) | kept as effective flags; never replaced by kabosu defaults |
| Shebang interpreters (split on spaces like rime_plus) | supported; Python 2 shebangs are reported |
| Generators writing several `*.in` files in their working directory | supported (files mode, run in a copy of the testset directory) |
| Static `.in`/`.diff`; existing `.diff` never regenerated; missing ones from the reference solution | supported |
| Validators (stdin, exit 0) and `.invalid` inputs (rime_plus) | supported |
| Default judge `diff -u` | `exact` comparison |
| `rime_judge_runner`, `testlib_judge_runner`, `testlib_judge`, `domjudge_judge_runner` | protocols `rime-checker`, `testlib-checker`, `domjudge-validator-v9` |
| `kupc_reactive_runner` (default reactive) | protocol `kupc-reactive` |
| `domjudge_reactive_runner` | protocol `domjudge-validator-v9` |
| `challenge_cases` (basic): exact names, every listed case must fail | `match = "all"` |
| `challenge_cases` (rime_plus): globs, one failing case suffices | `match = "any"` |
| `challenge_cases=[]` | rejected, any case |
| `expected_verdicts`, `expected_score`, `subtask_testset` | supported |
| `project(library_dir=...)`, `dependency=[...]` | supported |
| `wikify_config`, `wiki_name`, `assignees`, `need_custom_judge` | kept; credentials stay in the Rime file and are only read in memory |
| `domjudge_config`, `atcoder_config` (project and problem) | mapped to `judges` and `targets` |
| `merged_testset`, `*_merger`, `casenum_replace`, `scoring_judge` | recognised, reported as unsupported |
| `aoj_config`, `hacker_rank_config` | recognised, reported as unsupported |

## Intentional differences

- **Time limits**: kabosu measures CPU time, with a wall cap of
  `max(2T, T + 1s)`. Rime kills at `T` seconds of wall time. The exception
  is KUPC reactives, which keep Rime's wall-time limit.
- **Deterministic `expected_verdicts`**: rime_plus decides
  `expected_verdicts` with `challenge_cases` by whichever case finishes
  first. kabosu requires every selected case to fail with an allowed
  verdict.
- **testlib FAIL**: rime_plus's testlib runner reports a testlib `FAIL`
  (exit 3) as WA. kabosu reports it as a judge error.
- **DOMjudge reactive runner**: Rime's runner passes the truncated `.out`
  file as the second argument. kabosu passes the answer file, as a real
  DOMjudge judgehost does.
- **Problem order**: Rime sorts problems by `(id, name)` and fails when only
  some problems have an `id`. kabosu sorts by `(id or "", name)`.
- **Shebangs without rime_plus**: basic Rime cannot run
  `#!/usr/bin/env python3` scripts ("Interpreter not found"). kabosu
  always splits the shebang.
- **Result cache bug**: rime_plus's `-C` cache crashes on the second read
  (`IndexError`: cached verdict as `bytes`, compared with `str`). This is
  reproduced in `tests/rime/test_rime_cache_bug.py`. kabosu's
  `--cache-tests` reloads correctly.

## Both formats in one directory

Conversion works on the directory you name and never deletes the other
format. After a conversion a directory holds both `kabosu.toml` files and
Rime `PROJECT`/`PROBLEM`/`SOLUTION`/`TESTSET` files. The project's
`default_config_mode` (written by both conversions as `"native"`) decides
what kabosu reads; `--config-mode rime` selects the Rime files, and Rime
itself always reads its own files.

## Adding native configuration to a Rime project

```
kabosu import rime RIME_PROJECT [--format toml|json]
```

This writes a `kabosu.toml` (or `kabosu.json`) next to every Rime
configuration file. The Rime files are not changed. Where Rime relied on the
compiler's implicit language standard, the standard is written explicitly.
Credentials in `PROJECT` are not copied: the native config refers to
environment variables instead. The conversion report is written to
`kabosu-out/reports/import-rime.json`.

## Adding Rime configuration to a kabosu project

```
kabosu export rime [PROJECT] [--mode snapshot|regenerable] [--no-strict]
```

This writes `PROJECT`, `PROBLEM` and `SOLUTION` next to the native configs,
copies `testlib.h` and `kabosu_random.hpp` into `common/` when they are
missing, and creates one generated testset directory per problem,
`<problem>/rime-tests/`. The result runs on Rime without kabosu installed.
Existing Rime files that kabosu did not generate are never overwritten.

Rime finds problems, solutions and testsets only as direct subdirectories,
so the project must use the layout `kabosu init` creates:
`<project>/<problem>/<solution>/` and `<project>/<problem>/<testset>/`, with
directory names equal to the IDs.

`<problem>/rime-tests/` contains:

- `kabosu_bridge.py`: registered as the Rime reactive program. It runs the
  solution with the real per-run time, memory and output limits and the
  real execution mode (batch, interactive, multi-pass, multi-process or
  run-twice), using `kabosu_engine.py`, a verbatim copy of kabosu's engine
  (standard library only).
- `kabosu_judge.py`: the Rime judge. It applies the comparison or checker
  for batch problems, and reads the bridge's verdict record otherwise.
- `kabosu_prepare.py`: registered as a Rime generator. It compiles helper
  programs once per build. In `regenerable` mode it also regenerates the
  generated inputs, using the recorded arguments and seeds.
- the real validators, registered as Rime validators.

How results reach Rime:

- **TLE**: the bridge ends itself with `SIGXCPU`, which Rime reports as TLE.
- **RE, MLE, OLE**: the bridge exits non-zero, which Rime reports as RE.
- **Judge errors**: they appear as Rime validator errors.
- **Time limit**: `PROBLEM`'s `time_limit` is only an outer budget, large
  enough for every stage. The real limit is enforced per stage by the
  bridge.

The conversion report (`kabosu-out/reports/export-rime.json`) sorts every
item into one of four categories:

- `preserved`: kept as is.
- `adapted`: kept with a documented change, for example "Rime has no MLE
  verdict".
- `auxiliary-only`: copied for reference only, for example generator
  sources in snapshot mode.
- `unsupported`: cannot be exported.

Strict mode, the default, fails when any item is `unsupported`.

Requirements of the export: Python 3.12+ as `python3`, and a compiler
supporting the recorded language standard. Shipping the lock file does not
pin Rime's environment.
