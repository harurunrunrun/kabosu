# Testing

```
.venv/bin/pytest -q                 # everything (about 11 minutes)
.venv/bin/pytest -q -m "not slow"   # skip the long Rime export and template tests
.venv/bin/pytest -q tests/rime      # Rime import/export (needs `rime` on PATH)
.venv/bin/ruff check src tests
.venv/bin/mypy
```

| Directory | What it checks | Needs |
| --- | --- | --- |
| `tests/execution` | engine: limits, interactive, multi-pass, multi-process, run-twice | Python |
| `tests/config` | validation errors, positions, schema files | |
| `tests/e2e` | every template passes; TOML = JSON = converted; documents | g++, ss-manager |
| `tests/rime` | differential tests against the pinned Rime; export, re-import, regenerable hashes; migration; cache bug | g++, rime 46b39bc |
| `tests/judges` | DOMjudge package through the judgehost ABI; upload contract tests against fake servers; extension adapter | g++ |
| `tests/random` | `kabosu_random.hpp` | g++ (clang++ optional) |
| `tests/reports` | wikify model, rendering, PukiWiki publishing | g++ |

Tests that need a missing tool are skipped; check the pytest summary for
skips.

## Verification levels

- **contract-tested**: run against fixtures, the pinned local tool (Rime,
  ss-manager), or an in-process fake server. The fake servers in
  `tests/judges/fake_servers.py` encode behaviour read from the pinned
  sources: for example, DOMjudge 9.0.2 deleting test cases missing from an
  update, and yukicoder's `newfiles` field and `detail=1` hashes.
- **remote-verified**: run against a real service with a test account.
  None in this release.

## Live checks (manual)

No test changes external services automatically. To verify a target:

1. Configure `[judges.<name>]` against a test contest or problem, with
   credentials in environment variables.
2. Run `kabosu upload <judge> --dry-run` and read the plan.
3. Run `kabosu upload <judge> --non-interactive` and keep the receipt from
   `kabosu-out/uploads/<name>/receipts/`.
4. Record the server version, date and result in `docs/status.md`.
