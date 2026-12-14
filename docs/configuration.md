# Configuration

Every scope (project, problem, solution, testset) has one `kabosu.toml` or
`kabosu.json` with `schema_version = 1` and `kind`. The JSON Schemas in
[`schemas/`](../schemas) are generated from the same table that validates
files (`scripts/generate_schemas.py`; a test keeps them current).

## Rules

- TOML and JSON have identical meaning. Values are limited to what both
  formats share: TOML dates, `nan`, `inf` and JSON `null` are rejected.
  Omit a key instead of setting it to null.
- Having both `kabosu.toml` and `kabosu.json` in the same directory is an
  error.
- A native config and a Rime `PROJECT` in the same directory are never
  mixed. kabosu reads the one named by `default_config_mode`, or the one
  given with `--config-mode native|rime`.
- Relative paths are resolved against the directory of the file that
  contains them.
- Unknown keys, wrong types, duplicate IDs, missing files and bad
  references are errors. Error messages name the file and the setting
  path, plus the line and column for syntax errors.
- 64-bit seeds and external service IDs are strings.
- Precedence: CLI options, then the target config, then problem
  `[defaults.<lang>]`, then project `[defaults.<lang>]`, then built-in
  defaults. `flags` replaces the inherited list; `extra_flags` appends to
  it.

## Project (`kind = "project"`)

| Key | Type | Meaning |
| --- | --- | --- |
| `id` | string | stable project ID |
| `output_dir` | string | default `kabosu-out` |
| `default_config_mode` | `"native"` or `"rime"` | which config to read when a Rime `PROJECT` is in the same directory |
| `master_seed` | string | 16 hex digits; case seeds derive from it |
| `toolchain_profile` | string | label recorded in the lock |
| `[[problems]]` | `id`, `path`, `label` | problems in contest order |
| `[defaults.<lang>]` | `standard`, `flags`, `extra_flags` | compiler defaults |
| `[documents]` | `statements_manager_project`, `languages`, `problemset_language` | |
| `[judges.<name>]` | `adapter` plus adapter keys | connections, see [judges](judges/) |
| `[reports.wikify]` | `publisher`, `url`, `page`, `style`, `encoding`, `credential_ref`, `auth_realm` | |

Credentials are references only: `env:NAME` or `file:PATH`.

## Problem (`kind = "problem"`)

```toml
schema_version = 1
kind = "problem"
id = "aplusb"
title = "A + B"
solutions = ["reference", "wrong"]
testsets = ["tests"]
reference_solution = "reference"   # default: first accepted solution

[limits]
time_seconds = 2.0      # CPU time per run
memory_mib = 256
output_mib = 64         # optional

[judge]
kind = "batch"          # batch | interactive | communication
comparison = "tokens"   # exact | lines | tokens | float | checker
# float_absolute_error = 1e-9, float_relative_error = 1e-9
# checker = { source = "judge/checker.cpp", protocol = "testlib-checker" }
# interactor = { source = "judge/interactor.cpp", protocol = "testlib-interactor" }
# manager = "judge/manager.cpp"; protocol = "domjudge-validator-v9"
# transformer = "judge/transformer.cpp"     # run-twice only, optional

[execution]             # communication problems
# mode = "multi-pass" | "multi-process" | "run-twice"
# max_passes = 2; processes = 2; interactive_passes = false
# first_run = "batch"; second_run = "batch"

[statements]
provider = "statements-manager"
config = "problem.toml"

[[editorials]]
language = "ja"
source = "editorials/ja.md"

[targets.yukicoder]
problem_id = "123456"

[wiki]
page = "Contest/A"
assignees = ["author"]
requires_custom_judge = false
```

A program is either a source path string, or a table with `source`,
`language`, `protocol`, `argv`, `dependencies` and `compile`
(`standard`, `flags`, `extra_flags`). The language is inferred from the
file extension: `c`, `cxx`, `python`, `script` (run through its shebang),
`rust`, `go`, `java` and `kotlin`.

Protocols are listed in [judging](judging.md).

## Solution (`kind = "solution"`)

```toml
schema_version = 1
kind = "solution"
id = "greedy"
source = "main.cpp"
[compile]
extra_flags = ["-DLOCAL"]
[expect]
result = "rejected"          # accepted (default) | rejected
cases = ["large-*"]          # glob patterns on case IDs (default: all)
match = "any"                # any: some selected case fails; all: every one fails
verdicts = ["WA", "TLE"]     # allowed failure verdicts
# score = 30                 # expected total with subtasks; decides alone
```

Every failing selected case must have one of `verdicts`. A judge error
never satisfies an expectation.

## Testset (`kind = "testset"`)

```toml
schema_version = 1
kind = "testset"
id = "tests"
static_inputs = ["*.in"]          # answers: same stem + .ans or .diff
samples = ["00-sample*"]          # published sample case IDs
invalid_inputs = ["*.invalid"]    # validators must reject these

[[generators]]
id = "random"
source = "generator.cpp"
mode = "stdout"                   # stdout: one case per run; files: writes *.in into its cwd

[[validators]]
id = "validator"
source = "validator.cpp"

[[cases]]
id = "random-01"
generator = "random"
args = ["{seed}", "1000000000"]   # {seed} {seed_dec} {case_id} {problem_id} {testset_id}

[[subtasks]]
id = "small"
score = 30
cases = ["00-*", "small-*"]
```

Commands are argv lists, not shell strings. Placeholders are replaced
inside each argument. Cases are ordered by Rime's natural order (digit runs
compared numerically). A pattern starting with `rime-input:` matches
`<case id>.in`; the Rime importer uses it to keep Rime's matching exact.

## Converting

```
kabosu config validate
kabosu config convert --to json [--keep]
```

Conversion writes normalised files and does not keep TOML comments.
`kabosu add` edits existing TOML files with tomlkit, which keeps comments.
