# Architecture

```
cli/            argument parsing, output, exit codes (no business logic)
model/          frozen dataclasses: ProjectSpec, ProblemSpec, ProgramSpec, JudgeSpec,
                Expectation, results, ConversionReport
config/         JSON/TOML parsing, schema validation, normalisation, writing, conversion
toolchains/     language table, tool detection, toolchain.lock.json, compile/run plans
build/          kabosu-out layout, cached program builds, testset pipeline
execution/      engine.py: standalone (stdlib-only) execution of all modes
judging/        expectations, case patterns, test runner
compat/rime/    worker (executes Rime configs), importer, migration, exporter, bridge/
judges/         adapter contracts, registry, upload flow, built-in adapters
documents/      statements-manager staging, editorials, booklets, constraint headers
reports/        wikify model, PukiWiki renderer and publisher
infrastructure/ files (atomic writes, hashing), HTTP client, credentials
include/        kabosu_random.hpp, testlib.h (vendored)
schemas/        generated JSON Schemas
```

## Dependency direction

`cli` → everything. `judges`, `compat`, `documents` and `reports` → `judging`,
`build`, `model`, `infrastructure`. `model` depends on nothing in kabosu.
`execution/engine.py` imports only the standard library: the Rime exporter
copies it verbatim into exported projects (`kabosu_engine.py`), so local
runs and exported runs use the same code.

## Main flows

- **Load**: `config.loader.load_project` finds the root (native, or Rime
  through `compat.rime.importer`) and returns a `ProjectSpec`. Every path
  in it is absolute.
- **Build**: `judging.runner.build_problem` does the following, in order:
  1. applies the generated constraint headers;
  2. compiles the judge programs and the solutions
     (`build.programs.build_program`, cached by fingerprint);
  3. builds each testset (`build.testsets.build_testset`): collect cases,
     generate, validate, check that invalid inputs are rejected, and
     produce missing answers with the reference solution.
- **Test**: `judging.runner.run_tests` runs each solution against each case
  through `run_case`, which dispatches on the execution mode to the engine.
  It then evaluates expectations with `judging.expectations.evaluate` and
  writes `reports/test-results.json`.
- **Export and upload**: `judges.upload.run_upload` runs the tests, then
  `adapter.export`, `adapter.plan_upload`, and `adapter.apply_upload`
  (skipped on a dry run), and finally writes a receipt.

## Design rules followed

- No `exec`/`eval` for native configs. Rime configs run only inside the
  worker subprocess.
- No global registries filled at import time, no monkey patching, no DI
  container. Dependencies are passed as arguments.
- Generated output is completed in a staging location before it is moved
  into place (programs, exports, package zips).
- Failures carry file, setting, problem, action and hint (`errors.KabosuError`).
- External service values are mapped inside adapters; raw responses go into
  receipts.
