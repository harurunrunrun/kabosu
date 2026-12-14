kabosu
======

> **Alpha:** kabosu is still in its testing stage. Commands, configuration
> keys and file layouts may change in future releases.

kabosu is a toolkit for preparing competitive programming problems. It
generates, validates and tests data; builds statements and editorials with
[statements-manager](https://github.com/tsutaj/statements-manager);
packages and uploads problems to DOMjudge, yukicoder, AtCoder and Polygon;
and reports status to PukiWiki. It runs existing
[Rime](https://github.com/icpc-jag/rime) projects as they are, and exports
kabosu projects back to Rime.

Features
--------

* JSON and TOML configuration with JSON Schemas
* batch, special judge, interactive and communication problems
  (DOMjudge multi-pass, yukicoder multi-process, Polygon-style run-twice)
* time, memory and output limits; reproducible, cached builds
* `kabosu_random.hpp`: reproducible random numbers for generators
* judge packages and uploads for DOMjudge, ICPC packages, yukicoder,
  AtCoder and Polygon (Codeforces); more judges can be added as plugins
* Rime import, migration and export (the export runs without kabosu)
* PukiWiki status reports (Rime's wikify)

Requirements: Python 3.12 or newer, GCC. Optional tools: `ss-manager`
(statements), `wkhtmltopdf` (PDF), `pdfunite` (booklets), `rime`, and
`php` (AtCoder uploader).


Cheat sheet
-----------

#### Install kabosu

```
$ pip install .
```

#### Check the environment and configuration

```
$ kabosu doctor
```

#### Initialize a project

```
$ kabosu init <project_dir>                  # TOML
$ kabosu init <project_dir> --format json    # JSON
$ kabosu init <project_dir> --format rime    # Rime (rime_plus) project
```

#### Add a problem

```
$ kabosu add . problem <problem_name> --kind batch|checker|interactive|multi-pass|multi-process|run-twice
```

#### Add a solution

```
$ kabosu add <problem_dir> solution <solution_name> [--rejected] [--language cxx|c|python]
```

#### Add a testset

```
$ kabosu add <problem_dir> testset <testset_name>
```

#### Pin the compilers

```
$ kabosu toolchain update
```

#### Build a target (project/problem/solution/testset)

```
$ kabosu build <target_path>
```

#### Test a target (project/problem/solution/testset)

```
$ kabosu test <target_path> -j <#workers> [--cache-tests] [--json]
```

#### Remove generated files

```
$ kabosu clean <target_path> [--all]
```

#### Validate or convert configuration

```
$ kabosu config validate
$ kabosu config convert --to json|toml
```

#### Build statements, editorials and booklets

```
$ kabosu statements build
$ kabosu editorials build
$ kabosu problemset build --language ja
$ kabosu editorialset build --language ja
```

#### Export a target for a judge (project/problem)

```
$ kabosu export domjudge|icpc-package|yukicoder|atcoder|polygon <target_path>
```

#### Upload a target to a judge (project/problem)

```
$ kabosu upload <judge> <target_path> --dry-run
$ kabosu upload <judge> <target_path> --non-interactive
$ kabosu upload domjudge --non-interactive --problemset    # with problemset.pdf
```

#### List judges

```
$ kabosu judges list
```

#### Use a Rime project

```
$ kabosu test <rime_project>                    # run it as it is
$ kabosu import rime <rime_project>             # add kabosu.toml files next to the Rime files
$ kabosu export rime <project> [--mode snapshot|regenerable]   # add Rime files next to kabosu.toml
$ kabosu test <project> --config-mode rime      # pick a format when both exist
```

#### Report test status to PukiWiki

```
$ kabosu wikify build
$ kabosu wikify publish
$ kabosu wikify run
```

#### Edit a configuration file (project/problem/solution/testset)

```
$ vi/emacs/nano <target_path>/kabosu.toml
```


Configuration at a glance
-------------------------

```toml
# aplusb/kabosu.toml
schema_version = 1
kind = "problem"
id = "aplusb"
title = "A + B"
solutions = ["reference", "wrong"]
testsets = ["tests"]

[limits]
time_seconds = 2.0
memory_mib = 256

[judge]
kind = "batch"
comparison = "tokens"
```

```toml
# aplusb/wrong/kabosu.toml
schema_version = 1
kind = "solution"
id = "wrong"
source = "main.cpp"
[expect]
result = "rejected"
verdicts = ["WA"]
```

```toml
# aplusb/tests/kabosu.toml
schema_version = 1
kind = "testset"
id = "tests"
static_inputs = ["*.in"]
samples = ["00-sample*"]

[[generators]]
id = "random"
source = "generator.cpp"

[[validators]]
id = "validator"
source = "validator.cpp"

[[cases]]
id = "random-01"
generator = "random"
args = ["{seed}", "1000000000"]
```

Generated files go to `kabosu-out/`.


Documentation
-------------

* [Getting started](docs/getting-started.md)
* [Configuration](docs/configuration.md)
* [Toolchains](docs/toolchains.md)
* [Judging and communication](docs/judging.md)
* [Rime compatibility](docs/rime-compatibility.md)
* Judges: [DOMjudge](docs/judges/domjudge.md), [yukicoder](docs/judges/yukicoder.md),
  [AtCoder](docs/judges/atcoder.md), [Polygon](docs/judges/polygon.md),
  [ICPC package](docs/judges/icpc-package.md)
* [Statements and editorials](docs/documents.md)
* [wikify](docs/wikify.md)
* [Random numbers](docs/random.md)
* [Changelog](CHANGELOG.md)


For developers
--------------

#### Run the tests

```
$ pip install -e ".[dev]"
$ pytest -q
$ ruff check src tests && mypy
```

* [Architecture](docs/development/architecture.md)
* [Adding a judge](docs/development/adding-a-judge.md)
* [Testing](docs/development/testing.md)
* [Design decisions](docs/decisions/)


License
-------

MIT. `include/testlib.h` is MIT (Mike Mirzayanov); see `include/testlib.LICENSE`.
