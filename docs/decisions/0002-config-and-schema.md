# 0002: Configuration schema and libraries

Date: 2026-12-14. Status: accepted.

- **Minimum Python is 3.12.** It provides `tomllib` and modern typing.
  Development and tests ran on Python 3.14.4.
- **TOML writing uses `tomlkit`** (MIT, actively maintained). It writes
  normalised new files, and also edits existing files without losing
  comments (used by `kabosu add`). One library covers both needs, so
  `tomli-w` is not used.
- **A small validator generates the JSON Schemas.** One declarative table
  drives validation and generates `schemas/*.json`. This avoids a
  jsonschema dependency and gives kabosu-specific error paths.
- **The checker lives in the problem's `[judge]`, not the testset.** The
  checker, interactor, manager and transformer form one judge
  specification, whose protocol depends on the execution mode.
- **Seeds are 16-hex-digit strings.** Case seeds are derived as
  SHA-256 over `kabosu-seed-v1`, master, problem, generator and case,
  joined with NUL.
