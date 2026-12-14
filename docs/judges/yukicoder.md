# yukicoder

Sources: OpenAPI `https://yukicoder.me/api/swagger.yaml` (v2.0.0, sha256
recorded in the research record) and the judge code help page. Tested
against a fake API server; not verified against yukicoder.

kabosu updates existing problems only. The public API has no endpoint for
creating problems, and making a problem public is a separate act.

## Configuration

```toml
[judges.yukicoder]
adapter = "yukicoder"
credential_ref = "env:KABOSU_YUKICODER_TOKEN"   # account API key or ypt_ edit token (not ysb_)
lang_ids = { cxx = "cpp23" }                     # from GET /v1/languages
# api_base_url = "https://yukicoder.me/api"
# adopt_existing = false

[targets.yukicoder]
problem_id = "123456"
```

## What is synchronised

- Test files go to `file/in` and `file/out` under the same name. Names are
  sanitised to `[A-Za-z0-9._]`, and collisions are errors. Uploads are
  batched below the 30 MiB request limit.
- Before uploading, local and remote SHA-256 values are compared, so
  unchanged files are not re-sent.
- Remote files that kabosu does not manage block deletion unless
  `adopt_existing = true`.
- After an upload, the stored hashes are read back. A difference that only
  comes from newline or trailing-whitespace normalisation is accepted and
  remembered. Any other difference is an error.
- `PATCH /edit` sends only the managed fields: title, timeLimitMs,
  memoryLimit, judgeType, epsMode, eps, and the statement `html` from
  `kabosu statements build`. A response with `Ignored` fields is a failure.
- Judge code (`PUT /code`) and validator (`PUT /validator`): kabosu polls
  until compilation (`AC`) or validation finishes. `WJ` only means
  "accepted for processing".
- testlib checkers and interactors are wrapped. The original source is
  included unchanged, and its `main` is renamed by the preprocessor so an
  adapter `main` can map yukicoder's argv. yukicoder treats every non-zero
  exit as WA, so testlib PE and FAIL become WA.
- Editorial: `PUT /editorial` with the editorial's markdown.

## Limits of this adapter

- **Communication `judgeType`**: the value is not in the OpenAPI enum. For
  multi-process problems kabosu uploads code and tests but does not change
  the remote `judgeType`; set it on yukicoder.
- **`judge-verified` status**: submitting solutions and reading results
  needs supporter rights for Bearer tokens, so this is not automated.
  Results are reported as `uploaded`. Registering an old AC submission is
  not treated as evidence for newly uploaded data.
- **multi-pass and run-twice**: unsupported.
