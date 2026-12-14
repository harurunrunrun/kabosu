# Changelog

## 0.1.0a1 (alpha)

First alpha release. Commands, configuration and layouts may still change.

- Native JSON/TOML configuration with generated JSON Schemas.
- `init`/`add` templates for batch, checker, interactive, multi-pass,
  multi-process and run-twice problems, plus a Rime-format skeleton.
- Toolchain lock, fingerprint-cached builds, testset pipeline, test runner.
- Self-contained execution engine shared with Rime exports.
- Rime: run unmodified projects; `import rime` / `export rime` add the other
  format's files to the same directory (snapshot/regenerable exports).
- Judge adapters: DOMjudge, ICPC package, yukicoder, AtCoder (atcoder-rime),
  Polygon; versioned third-party entry points.
- DOMjudge: multi-process and run-twice problems through a generated
  interactive multi-pass relay validator.
- statements-manager documents, constraint headers and booklets.
- wikify reports and PukiWiki publishing.
- `kabosu_random.hpp` (`kabosu-rng-v1`).
