# Adding a judge adapter

An adapter is any object with:

| Member | Contract |
| --- | --- |
| `name: str` | unique name; must equal the entry-point name |
| `api_version: int` | `kabosu.judges.base.JUDGE_API_VERSION` (currently 1) |
| `capabilities() -> JudgeCapabilities` | static support table: problem kinds, formats, upload, documents, readback, target versions, notes |
| `export(project, layout, toolchain, *, problem_ids=None) -> list[ConversionReport]` | build artifacts under `layout.area("packages", name)`; never needs credentials |
| `diagnose(project, name, conf) -> list[(status, detail)]` | configuration checks for `kabosu doctor` |
| `plan_upload(ctx) -> UploadPlan` *(optional)* | read the remote state; no changes |
| `apply_upload(ctx, plan, result)` *(optional)* | apply the plan; record each operation as `done`, `failed`, `unknown` or `skipped`; set `result.verification` honestly |

Export-only adapters set `capabilities().upload = False` and leave out the
upload methods. `kabosu upload` then reports "export only" instead of
succeeding with nothing done.

## Minimal adapter

See `tests/fixtures/plugin/kabosu_example_judge/__init__.py`. It calls
`kabosu.judging.runner.build_problem` to get verified cases and writes one
JSON line per case. It reports `unsupported` for modes it cannot express.

## Registration

In your package's `pyproject.toml`:

```toml
[project.entry-points."kabosu.judges"]
example-judge = "kabosu_example_judge:ExampleJudge"
```

kabosu rejects:

- adapters with another `api_version`;
- names that clash with a built-in adapter or an alias;
- objects that do not implement the contract.

`tests/judges/test_extension.py` installs the example from a separate
distribution and checks that no core change is needed.

## Configuration

Connection settings live in `[judges.<name>]`, with `adapter = "<name>"`
plus your own keys. Per-problem settings live in `[targets.<name>]`. Both
are free-form for the core schema; validate them in `diagnose` and
`plan_upload`. Credentials are references: resolve them with
`kabosu.infrastructure.credentials.resolve`, and never log them or write
them to receipts.

## Uploads

- Use `kabosu.infrastructure.http.HttpClient`. Only idempotent requests are
  retried, and `429` responses with `Retry-After` are honoured. A write
  whose response is lost raises `HttpError(lost=True)`: record `unknown`
  and do not resend.
- Keep state in `ctx.state_dir` (`kabosu-out/uploads/<name>/state.json`).
  Key it by server, contest, problem and adapter version, so a state never
  applies to another server.
- Never delete remote data you did not create unless the user opts in
  (for example `adopt_existing`).
- `verification` must distinguish `uploaded`, `readback-verified` and
  `judge-verified`.

## Done means

- an export test with fixture problems, including `unsupported` reports for
  modes you cannot express;
- contract tests for every remote call against a fake server written from
  the target's specification;
- a `docs/judges/<name>.md` page with the configuration and behaviour.
