# Status and known gaps

Status as of 2026-12-14. Terms:

- **implemented**: code exists and has unit or integration tests.
- **contract-tested**: verified against the pinned local tool or a fake
  server built from the pinned sources.
- **remote-verified**: verified against a real service.
- **blocked-by-environment**: needs a tool, service or account that was not
  available.
- **unsupported**: deliberately not done; reported as an error when needed.

## Requirements

| Requirement (AGENTS.md section) | Status |
| --- | --- |
| JSON/TOML config, schema, conflicts, errors with file and setting (§4) | implemented |
| init/add for all six kinds, Rime-format init (§5) | implemented |
| `kabosu-out` layout, safe clean, no changes to `rime-out` (§5.1) | implemented |
| toolchain lock, one build path for every role, fingerprint cache (§6) | implemented |
| Limits and cleanup on timeout and crash (§6.3) | implemented (Linux) |
| Run unmodified Rime projects (§7) | contract-tested (pinned Rime, 3 fixtures) |
| Rime export, snapshot and regenerable, all modes through the bridge (§8) | contract-tested (pinned Rime without kabosu installed) |
| Rime → native migration (§7.2) | contract-tested (3 fixtures, same verdicts) |
| Calling-convention mapping; testlib transcript is never the answer (§9) | implemented |
| DOMjudge multi-pass, yukicoder multi-process, run-twice (§10) | implemented; DOMjudge package checked through the judgehost ABI |
| Adapter contracts, entry points, extension test (§11) | implemented |
| Upload plan, dry run, receipts, state, unknown outcomes (§12) | implemented |
| DOMjudge package, upload, problemset.pdf readback (§13) | contract-tested; remote: blocked-by-environment |
| yukicoder sync (§14) | contract-tested; remote: blocked-by-environment |
| AtCoder pack and uploader (§15) | contract-tested with a stand-in uploader; official backend: blocked-by-environment |
| Polygon sync, commit, verified build (§16) | contract-tested; remote: blocked-by-environment |
| statements-manager statements, editorials, constraints (§17) | contract-tested with ss-manager 2.0.3 (HTML) |
| PDFs and booklets (§17.3) | assembly implemented; PDF rendering blocked-by-environment (no wkhtmltopdf) |
| wikify build and publish (§18) | contract-tested (fake PukiWiki) |
| `kabosu_random.hpp` (§19) | implemented; GCC 15.2 and Clang 21.1 on x86_64; arm64 not run |
| English README and docs (§20) | implemented |
| Python wheel with schemas and headers (§20.2) | implemented (`python -m build` checked) |

## Known gaps

- **Remote verification**: no adapter has been run against a real
  DOMjudge, yukicoder, AtCoder or Polygon.
- **PDF output**: requires `wkhtmltopdf`, which was not installed here.
  Booklets have no cover or table of contents.
- **Polygon**: invocation results and the downloaded package's answers are
  not compared yet. The interactive + run-twice stage mapping is
  unconfirmed. Statements are taken only from per-section TeX files.
- **yukicoder**: the communication `judgeType` value is not in the
  OpenAPI, so it is kept rather than set. `judge-verified` through
  submissions needs supporter rights and is not automated.
- **DOMjudge**: the interactive + multi-pass combination is unconfirmed.
  Multi-process and run-twice have no DOMjudge equivalent.
- **Rime import**: `merged_testset`, mergers and `scoring_judge` are
  recognised and reported as unsupported, as are `aoj_config` and
  `hacker_rank_config`. C#, JavaScript and Haskell solutions are
  unsupported. Java, Kotlin, Rust and Go are implemented but untested.
- **Rime export**: a KUPC reactive imported from Rime cannot be re-exported
  through the bridge. With `regenerable`, files-mode generators are
  exported as snapshot data.
- **Toolchain**: `toolchain update` records installed tools; it does not
  install compilers or record judge-side compiler profiles.
- **Platform**: only Linux was tested. macOS and WSL1 lack some limits.
- **Legacy testlib generators**: kabosu ships testlib 0.9.52. A legacy
  generator that depends on an older testlib's random number stream needs
  that testlib version supplied explicitly (as Rime's `testlib=` option or
  a dependency) to reproduce old data.
