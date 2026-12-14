# Upstream baseline (P0 research record)

Retrieved: 2026-12-14. This record lists the upstream revisions kabosu is
designed against and the facts that were read from primary sources. Every
fact is tagged with how it was established:

- **source-read**: read from the pinned source code or official document.
- **local-run**: reproduced by running the pinned software on the
  development machine.
- **unconfirmed**: not established; adapters must not rely on it.

Mock tests and source reading are never reported as remote verification.

## Pinned revisions

| Component | Revision | Notes |
| --- | --- | --- |
| Rime | `46b39bc451b5e3bc84d2dc83c2d16bf693ca7be4` (2026-09-04) | Baseline for import and export. The local `rime` 2.2.1 install matches it except `plugins/judge_system/domjudge.py`. |
| DOMjudge | tag `9.0.2` (`9798a8103e1f2d2283d26c24ffac7209392e1719`) | Judgedaemon, ImportProblemService, API controllers |
| testlib | `4f3df1d02ff0d5c8c29195b3c7dbec6db45118df` (VERSION 0.9.52) | Vendored as `include/testlib.h` (MIT, see `include/testlib.LICENSE`) |
| Polygon API doc | `Codeforces/polygon-misc@31d3509a5b55efe07337d2d42a54d19b16ee4da8` | `API.md` |
| yukicoder OpenAPI | `https://yukicoder.me/api/swagger.yaml`, sha256 `79efaf37…b9da0e0` | OpenAPI 3.1, v2.0.0 |
| yukicoder judge code help | `https://yukicoder.me/help/judge_code`, sha256 `f7e2c9bf…c90b9` | |
| statements-manager | 2.0.3 (local install) | |
| Toolchain on the development machine | GCC 15.2.0, Python 3.14.4, Linux x86_64 (WSL2) | Recorded in `toolchain.lock.json` by `kabosu toolchain update` |

## Rime (source-read; local-run where noted)

- Configuration files `PROJECT`, `PROBLEM`, `SOLUTION` and `TESTSET` are run
  with `exec(code, exports, configs)`. `use_plugin(name)` imports
  `rime.plugins.<name>` and reloads the configuration.
- In a testset build, `rime-out/<testset>` is replaced by a copy of the
  source directory. Then every generator runs with no arguments, with
  `cwd` set to that copy and stdin/stdout set to `/dev/null`. Validators
  read each `*.in` on stdin; exit code 0 means valid. The reference
  solution creates a `.diff` only where none exists.
- Test cases are the `*.in` files, sorted with every run of digits
  right-aligned to width 8 using spaces (`'%08s'`).
- The default judge is `diff -u ANSWER OUTPUT`, i.e. an exact line
  comparison.
- A judge is called as `--infile IN --difffile DIFF --outfile OUT`. Exit 0
  means AC, a positive exit means WA, and a signal means a judge error.
- Time limit: a wall-clock timer sends `SIGXCPU` to the solution process
  after `time_limit` seconds. Exit status `-SIGXCPU` is reported as TLE.
  Rime enforces no memory limit.
- Expected failures:
  - Basic Rime: `challenge_cases` names exact files, and every listed case
    must fail. An empty list means at least one case must fail.
  - Rime Plus: challenge cases are `fnmatch` globs, and a single failing
    case is enough. `expected_verdicts([...])` restricts the allowed
    verdicts.
  - With `expected_verdicts`, the verdict Plus reports depends on the order
    in which cases finish. kabosu uses a deterministic rule instead; see
    `docs/rime-compatibility.md`.
- Implicit defaults in Rime Plus:
  - `cxx_*`: `['-std=c++11', '-O2'] + flags`, and `.cpp` is accepted as a
    C++ extension.
  - `c_*`: `['-O2'] + ['-lm']`.
  - `rust_*`: `['-C', 'opt-level=2']`.
  - Script interpreters come from the shebang, split on spaces.
- Plus result cache bug candidate: `j['verdict'].encode('ascii')` turns the
  cached verdict into `bytes` and then compares it with the `str` field
  `TestVerdict.msg`, so reading a cache entry raises `IndexError`.
  Status: **local-run** reproduction pending (see
  `tests/rime/test_rime_cache_bug.py`).
- Plus reactive runner (`kupc_reactive_runner`, the default): the reactive
  program receives a single argument, `"'" + ' '.join(solution_run_args) + "'"`,
  with stdin set to the test input, stdout set to the solution output file,
  and `cwd` set to the solution output directory.
- Rime DOMjudge reactive runner: the second argument is the solution's
  truncated `.out` path, not the answer. The DOMjudge judgehost passes the
  answer file in that position.
- AtCoder pack layout: `in/<stem>`, `out/<stem>`, `etc/output_checker.cpp`,
  `etc/reactive.cpp` (in that case `out/` is removed) and `etc/score.txt`
  (default `All(100): *`). Upload runs `php SCRIPT TASK_ID PACK_DIR` with
  `cwd` set to the project root.
- Issue #94: the uploader is checked for existence relative to the project
  root but read relative to the process `cwd`.
- `wikify` / `wikify_full`:
  - `wikify_config(url, page, encoding, auth_realm, auth_username, auth_password)`.
  - With wikify loaded, `problem()` requires `wiki_name`, `assignees` and
    `need_custom_judge`.
  - The PukiWiki digest is found by searching for any 32-hex-digit
    `value="..."`.
  - Summary thresholds: solutions are GOOD with at least 2 correct
    solutions; inputs are GOOD with at least 20 cases; MD5 values are
    truncated to 7 characters.

## DOMjudge 9.0.2 (source-read)

- Multi-pass (`judge/judgedaemon.main.php`):
  - The pass limit comes from `limits.validation_passes`. It defaults to 2
    for multi-pass problems.
  - Each pass gets a fresh execution directory.
  - From pass 2 on, the previous `feedback/` directory is copied and then
    `nextpass.in` is removed from it.
  - If the pass is correct and `feedback/nextpass.in` exists, that file is
    the next input. The answer file stays the original.
  - If the passes are used up while `nextpass.in` still exists, the
    judgehost reports an internal error and disables the compare script.
  - Limits apply to each pass separately.
- Problem import (`ImportProblemService.php`):
  - `problem.yaml` keys read: `name`, `type` (space-separated: `pass-fail`,
    `scoring`, `multi-pass`, `interactive`, `submit-answer`),
    `validator_flags`, `validation` (`custom`, `custom interactive`,
    `custom multi-pass`) and `limits.{memory,output,validation_passes}`
    (memory and output in MiB).
  - Not read: a time limit in `problem.yaml`, and `time_multiplier`. The
    time limit comes from `domjudge-problem.ini` `timelimit`.
  - Problem statement: `problem_statement/` is searched first, then the
    package root, trying pdf, then html, then txt; the first match wins.
  - Test cases are `data/{sample,secret}/**.in` files that have a matching
    `.ans`.
  - On update, existing test cases that are not in the ZIP are deleted, so
    a ZIP must always contain the full test set.
  - The `externalid` in the ZIP must match the problem being updated.
  - `submissions/<result>/...` are submitted automatically as jury
    solutions when the problem is linked to a contest.
  - Whether interactive and multi-pass work together end to end:
    **unconfirmed**.
- API:
  - `POST /contests/{cid}/problems`: multipart `zip`, plus an optional
    `problem` matched against the externalid. Returns
    `{"problem_id": <externalid>, "messages": {...}}`.
  - `POST /contests/{cid}/problems/add-data`: multipart `data`.
  - `POST` and `PUT /contests/{cid}/problemset`: multipart `problemset`;
    returns 204. `GET` reads it back.
  - `GET /info`: server version information.
- Validator ABI: `INPUT ANSWER FEEDBACK_DIR [ARGS] < team_output`. Exit 42
  means AC, 43 means WA, anything else is a judge error.
  - Interactive validators use the same argv, with stdin and stdout
    connected to the team program.

## yukicoder (source-read)

- Judge code: `CMD INPUT ANSWER SOURCE SCORE_FILE`, with the submission
  output on stdin. A non-zero exit means WA, 100 means QLE (provisional),
  and 0 means AC (implied rather than stated).
- Reactive: FD0 reads the solution's stdout, FD1 writes to the solution's
  stdin, and the test input comes from `argv[1]`.
- Communication:
  - Two processes run the same submission. FD0/FD1 connect to process 1,
    FD3 (read) and FD4 (write) to process 2.
  - Memory is the maximum of the two processes.
  - **Unconfirmed**: how roles are passed, and how CPU time is aggregated.
- OpenAPI:
  - Bearer authentication with an account API key or a `ypt_` problem edit
    token. `ysb_` tokens cannot edit problems.
  - Tests are uploaded as multipart `newfiles`, at most 30 MiB per request.
  - `judgeType` lists only 0, 1 and 2, with no value for communication, so
    the communication value is **unconfirmed**.
  - `PATCH /edit` rejects unknown fields; `PUT /edit` replaces the whole
    problem.
  - Code and validator updates return `WJ`; the client must poll until
    they finish.

## Polygon (source-read)

- Request signing: `apiSig = rand6 + sha512_hex(rand6 + "/" + method + "?" + sorted_params + "#" + secret)`.
  The parameters are sorted by key and then value, and include `apiKey`
  and `time`.
- `problem.updateInfo` accepts `interactive`, `runTwice`,
  `interactiveSecondRun`, `timeLimit` (ms) and `memoryLimit` (MB).
  `runTwice` passes the output of the first run (from the solution or the
  interactor) to the second run.
- `problem.commitChanges` returns `{committed, conflictOccurred, message}`.
- Package states are `PENDING`, `RUNNING`, `READY` and `FAILED`. Only
  `linux` and `windows` packages contain generated tests.

## testlib 0.9.52 (source-read)

- Default exit codes: OK 0, WA 1, PE 2, FAIL 3, DIRT 4, POINTS 7,
  UNEXPECTED_EOF 8.
- `registerInteraction`: `INPUT TRANSCRIPT [ANSWER [REPORT [-appes]]]`. The
  second argument is a file the interactor writes; it is not the answer.
