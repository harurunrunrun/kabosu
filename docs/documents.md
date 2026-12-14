# Statements, editorials and booklets

kabosu calls [statements-manager](https://github.com/tsutaj/statements-manager)
(`ss-manager`; tested with 2.0.3). Its `problem.toml` is the source of truth
for constraints; kabosu does not duplicate them.

```toml
# problem kabosu.toml
[statements]
provider = "statements-manager"
config = "problem.toml"

[[editorials]]
language = "ja"
source = "editorials/ja.md"

# project kabosu.toml
[documents]
statements_manager_project = "problemset.toml"
languages = ["ja", "en"]
problemset_language = "ja"
```

```
kabosu statements build        # kabosu-out/statements/<lang>/<problem>.html
kabosu editorials build        # kabosu-out/editorials/<lang>/<problem>.html
kabosu problemset build --language ja      # kabosu-out/problemset/ja/problemset.pdf
kabosu editorialset build --language ja    # kabosu-out/editorialset/ja/editorialset.pdf
```

## Staging

statements-manager writes to fixed `ss-out/` and `problemset/` directories
and searches recursively for `problem.toml`. kabosu therefore never runs it
on your tree. For each problem and language, it creates
`kabosu-out/work/<kind>/<lang>/<problem>/` containing:

- `problemset.toml`, with template paths made absolute;
- a `problem.toml` with only that language's statement, absolute asset
  paths, `params_path` redirected into the staging directory, and
  `sample_path` pointing at the verified samples;
- the samples, copied from the built testset (cases in the `sample` group,
  named so statements-manager recognises them). Explanation `*.md` files
  are copied from the original sample directory.

Editorials use separate staging (`work/editorials/...`), so editorial text
can never appear in a statement, a judge package or the samples.

## Constraint headers

When `problem.toml` sets `params_path` and `[constraints]`, kabosu runs
`ss-manager run -c` in a staging copy, before compiling any of the
problem's programs. The generated header (for example `constraints.hpp`)
is written to `kabosu-out/work/params/...` and that directory goes first on
the include path of every role: generator, validator, checker, solutions.

A quoted `#include` looks in the source's own directory first. So if a
different file with the same name sits next to a source, kabosu stops with
an error instead of compiling against the stale copy. The original
`params_path` is never written.

## Booklets and PDFs

- **PDF output**: statements-manager produces PDFs through pdfkit, which
  needs `wkhtmltopdf`. Without it, PDF builds stop with an explicit error.
  (wkhtmltopdf was not installed in the development environment, so PDF
  rendering is untested.)
- **Problem order**: statements-manager orders a problem set by sorted
  problem ID. kabosu instead joins the per-problem PDFs in contest order
  with `pdfunite`.
- **Manifest**: each booklet gets a JSON manifest with the order, the
  SHA-256 of each part, and the booklet's own SHA-256.
- **Not generated**: covers and tables of contents.
- **Reproducibility**: the bytes can differ between runs because of PDF
  metadata, so an uploaded PDF is identified by its hash.

## Target-specific text

- **DOMjudge**: uses the per-problem statement PDF.
- **yukicoder**: uses the statement HTML and the editorial markdown.
- **Polygon**: uses per-section TeX files
  (`statements/<lang>/polygon/*.tex`). kabosu does not paste a whole
  rendered HTML page into a single Polygon field.
- **Interactive and communication problems**: their samples are not
  input/answer pairs. Put interaction examples in the statement's sample
  explanation files.
