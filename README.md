# kabosu

kabosu is a Python 3 toolkit for preparing competitive programming problems.
It generates, validates and tests data; builds statements and editorials
with [statements-manager](https://github.com/tsutaj/statements-manager);
packages problems for judges; uploads them; and reports status to PukiWiki.
It reads and runs existing [Rime](https://github.com/icpc-jag/rime)
projects unchanged, and exports kabosu projects back to standalone Rime
projects.

- JSON and TOML configuration with one schema (`schemas/`)
- batch, special judge (checker), interactive, and communication problems:
  DOMjudge multi-pass, yukicoder multi-process, Polygon-style run-twice
- one execution engine for local runs and for Rime exports
- reproducible generators with `include/kabosu_random.hpp` (`kabosu-rng-v1`)
- adapters for DOMjudge, yukicoder, AtCoder, Polygon (Codeforces) and ICPC
  packages, plus third-party adapters through entry points

## Install

```
pip install .            # Python 3.12 or newer
kabosu doctor            # checks compilers, ss-manager, rime, ...
```

Runtime dependency: `tomlkit`. Optional external tools: `g++`/`gcc`,
`ss-manager` (statements), `wkhtmltopdf` (PDF through statements-manager),
`pdfunite` (booklets), `rime` (to run Rime exports), `php` (AtCoder
uploader).

## Quick start

```
kabosu init contest                  # TOML project with an A+B example
cd contest
kabosu add . problem guess --kind interactive
kabosu toolchain update              # pin the installed compilers
kabosu test -j 4                     # build data, run every solution
kabosu export domjudge               # kabosu-out/packages/domjudge/*.zip
kabosu export rime --output ../contest-rime
```

Everything kabosu generates goes to `kabosu-out/` (see
[docs/getting-started.md](docs/getting-started.md)).

## Status

Status values:

- **implemented**: code exists.
- **contract-tested**: tested against a fixture, an in-process fake server
  built from the pinned upstream sources, or the pinned tool itself.
- **remote-verified**: tested against a real service. Nothing in this
  version is remote-verified.

| Area | Status |
| --- | --- |
| JSON/TOML config, schema, init/add, doctor, clean, toolchain lock | implemented, tested |
| Batch, checker, interactive, multi-pass, multi-process and run-twice local execution | implemented, tested (Linux) |
| Running unmodified Rime projects (baseline `46b39bc`) | contract-tested against the pinned Rime: same verdicts on 3 fixtures |
| Rime export: snapshot and regenerable, all six problem kinds | contract-tested: runs on the pinned Rime without kabosu installed, verdicts and data hashes compared |
| `kabosu_random.hpp` | tested with GCC 15.2 and Clang 21.1 on Linux x86_64 |
| statements-manager statements, editorials, constraint headers | tested with ss-manager 2.0.3 (HTML). PDF needs wkhtmltopdf, which was not available during testing |
| Problem set and editorial set booklets | implemented (contest-order assembly is tested; rendering PDFs needs wkhtmltopdf) |
| DOMjudge 9.0.2 package, upload, `problemset.pdf` | contract-tested (package programs run through the judgehost ABI; upload against a fake server). Not remote-verified |
| yukicoder sync of existing problems | contract-tested against a fake OpenAPI server. Not remote-verified |
| Polygon sync, commit and verified package build | contract-tested against a fake API server. Not remote-verified |
| AtCoder `atcoder-rime` pack and external uploader | contract-tested with a stand-in uploader. The official backend has not been connected |
| ICPC legacy package export | implemented, shares the DOMjudge package tests |
| wikify (PukiWiki) | contract-tested against a fake PukiWiki (UTF-8 and EUC-JP) |
| Third-party judge adapters | tested with a separately registered distribution |

Known gaps are listed in [docs/status.md](docs/status.md).

## Documentation

- [Getting started](docs/getting-started.md)
- [Configuration](docs/configuration.md)
- [Toolchains](docs/toolchains.md)
- [Judging and communication](docs/judging.md)
- [Rime compatibility](docs/rime-compatibility.md)
- Judges: [DOMjudge](docs/judges/domjudge.md), [yukicoder](docs/judges/yukicoder.md),
  [AtCoder](docs/judges/atcoder.md), [Polygon](docs/judges/polygon.md),
  [ICPC package](docs/judges/icpc-package.md)
- [Documents](docs/documents.md)
- [wikify](docs/wikify.md)
- [Random numbers](docs/random.md)
- Development: [architecture](docs/development/architecture.md),
  [adding a judge](docs/development/adding-a-judge.md),
  [testing](docs/development/testing.md), [decisions](docs/decisions/)
- [Status and known gaps](docs/status.md), [changelog](CHANGELOG.md),
  [upstream research record](docs/research/upstream-baseline.md)

## License

MIT. `include/testlib.h` is MIT (Mike Mirzayanov); see
`include/testlib.LICENSE`.
