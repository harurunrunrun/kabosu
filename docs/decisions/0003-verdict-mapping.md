# 0003: Verdict mapping

Date: 2026-12-14. Status: accepted.

- **testlib exit codes**: FAIL (3) and unknown codes are `JUDGE_ERROR`. PE
  (2) and unexpected EOF (8) are `PE`. DIRT (4) is `WA`. POINTS (7) is AC
  with a score.
- **On targets without PE or judge-error verdicts**:
  - DOMjudge: PE becomes WA, and FAIL becomes a validator error (exit 1).
  - yukicoder: every non-zero exit is WA, so FAIL becomes WA.
  - Rime export: PE and QLE become WA; MLE and OLE become RE; judge errors
    become Rime validator errors.

  Every such change is listed as `adapted` in the conversion report.
- **Memory**: a crash at 90% or more of the memory limit, or one whose
  stderr mentions `bad_alloc` or `MemoryError`, is classified as MLE.
- **Interactive precedence**: limits first, then judge errors, then a
  rejection by an interactor that finished first, then a solution crash,
  then the interactor's verdict.
