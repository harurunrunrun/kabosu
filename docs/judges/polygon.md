# Polygon (Codeforces)

`codeforces` is an alias of this adapter. Uploading to Polygon is never
reported as publishing a Codeforces contest or blog post. API reference:
`Codeforces/polygon-misc@31d3509` `API.md`. Tested against a fake API
server that checks request signatures; not verified against Polygon.

```toml
[judges.polygon]
adapter = "polygon"
key_ref = "env:KABOSU_POLYGON_KEY"
secret_ref = "env:KABOSU_POLYGON_SECRET"
# allow_create = false
# api_base_url = "https://polygon.codeforces.com/api"

[targets.polygon]
problem_id = "123456"
```

Requests are signed with `apiKey` and `time`, plus `apiSig` = six random
characters followed by SHA-512 of `rand/method?sorted-params#secret`.
Secrets never appear in logs or receipts.

## Sync

1. `problem.updateInfo`:
   - `timeLimit`: rounded to a multiple of 50 within 250–15000 ms.
   - `memoryLimit`: at most 1024 MB.
   - `interactive`, `runTwice`, `interactiveSecondRun`.
2. `problem.saveFile`: resources (`testlib.h`, `kabosu_random.hpp`) and
   sources.
3. Program selection:
   - `problem.setChecker`: a testlib checker, or a standard checker for the
     built-in comparisons (`wcmp`, `lcmp`, `fcmp`, `rcmp9`).
   - `problem.setValidator` and `problem.setInteractor`.
4. `problem.saveSolution`: tag `MA` for the reference solution; `OK`, `WA`,
   `TL`, `ML`, `RE`, `PE` or `RJ` for the others, following expectations.
5. `problem.saveTest`: static tests. Samples set `testUseInStatements`.
6. `problem.saveStatement`:
   - Sections come from
     `<statements dir>/statements/<lang>/polygon/{name,legend,input,output,...}.tex`.
   - Editorials are sent as `tutorial`.
7. `problem.commitChanges`: a conflict stops the sync.
8. `problem.buildPackage(full=true, verify=true)`, then poll
   `problem.packages` until the state is `READY` or `FAILED`, with a time
   limit.
9. The receipt records the problem ID, commit, package ID and revision.

A failed or lost `problem.create` is not retried; set
`targets.polygon.problem_id` instead. Other people's working copies are
never discarded.

## Mapping

- **run-twice**: Polygon's `runTwice` passes the first run's output
  unchanged. A kabosu run-twice problem without `judge.transformer` maps
  directly. A problem with a transformer is reported as unsupported.
- **multi-pass and multi-process**: unsupported.

## Not implemented yet

- Reading `problem.invocations` and comparing per-solution results.
- Downloading the built package to compare Polygon-generated answers with
  kabosu's.
- Statement rendering checks with `problem.renderStatements`.
