# Judging, interactive and communication problems

## Verdicts

kabosu reports `AC`, `WA`, `PE`, `TLE`, `MLE`, `RE`, `OLE`, `QLE` and
`JUDGE_ERROR`. The raw facts behind each verdict are kept in the results:
exit code, signal, CPU time, wall time, peak RSS, and which limit was hit.

## Protocols (calling conventions)

| Protocol | argv | I/O | Exit codes |
| --- | --- | --- | --- |
| `rime-checker` | `--infile IN --difffile ANS --outfile OUT` | | 0 AC, >0 WA, signal = judge error |
| `testlib-checker` | `IN OUT ANS` | | 0 AC, 1 WA, 2 PE, 3 FAIL→judge error, 4 WA, 7 AC (points), 8 PE |
| `testlib-interactor` | `IN TRANSCRIPT ANS` | stdin/stdout = live solution | as testlib-checker |
| `domjudge-validator-v9` | `IN ANS FEEDBACK_DIR` | stdin = output (checker) or live solution (interactive) | 42 AC, 43 WA, other = judge error |
| `yukicoder-judge` | `IN ANS SOURCE SCORE_FILE` | stdin = output | 0 AC, 100 QLE, other WA |
| `yukicoder-reactive` | same as yukicoder-judge | FD0/FD1 = live solution | as yukicoder-judge |
| `yukicoder-communication` | `IN ANS SOURCE SCORE_FILE` | FD0/1 = process 1, FD3/4 = process 2 | as yukicoder-judge |
| `kabosu-run-twice-v1` (transformer) | `IN RUN1_OUTPUT RUN2_INPUT` | | 0 continue, other WA |
| `kupc-reactive` (Rime import only) | `"'<solution command>'"` | stdin = input, stdout = judged output | Rime semantics |

Calling conventions are adapted with wrappers and argv mapping, never by
editing program sources. For testlib interactors, the second argument is
always a dedicated transcript file and never the answer file. A testlib
`FAIL`, an unknown exit code, a signal or a timeout of a judge program is a
judge error, never WA.

## Batch and checkers

The solution runs with stdin set to the input file and stdout set to a
file. Built-in comparisons:

- `exact`: identical bytes.
- `lines`: lines compared after trailing whitespace is stripped.
- `tokens`: whitespace-separated tokens.
- `float`: token-wise, accepted when within `float_absolute_error` or
  `float_relative_error`; NaN and infinity are always WA.

## Interactive

The solution and the interactor are connected through two proxy threads,
which log direction, byte count, time and case ID to `transcript.jsonl`.
Early EOF, broken pipes and large outputs never block the run. On timeout
every process group is killed. Verdict precedence:

1. the solution hit a limit (TLE, MLE, OLE);
2. interactor judge error;
3. the interactor rejected the solution and finished first;
4. the solution crashed (RE);
5. the interactor's verdict.

## Communication modes

The communication problem kind and the execution mode are separate
settings. kabosu never derives the mode from the judge's name.

### multi-pass (DOMjudge 9 semantics)

1. Each pass runs in a fresh solution directory, so files written by the
   solution in one pass are not carried over.
2. The validator's feedback directory is copied into the next pass, minus
   `nextpass.in`.
3. When a pass is AC and the validator wrote `nextpass.in`, that file
   becomes the next pass's input. The answer file stays the original.
4. Limits apply to each pass separately, never as a sum.
5. A continuation request after `max_passes` is a judge error. (DOMjudge
   reports an internal error and disables the validator.)

### multi-process (yukicoder semantics)

Two copies of the solution are started, and the manager gets FD 0/1 for
process 1 and FD 3/4 for process 2. No other descriptor is inherited.
Memory is the maximum over the two processes. If one process crashes,
hangs or sends EOF, the other is never left waiting forever: the manager's
wall limit applies and every process group is killed. Roles are passed by
the manager, as the problem's protocol defines.

### run-twice (Polygon semantics)

Run 1 reads the test input. Its output becomes run 2's input:

- **Batch run 1**: the output is the solution's stdout.
- **Interactive run 1**: the output is the interactor's transcript file.
- **No `judge.transformer`**: the output is passed on unchanged. This is
  Polygon's `runTwice`.
- **With a transformer**: the transformer converts the output into run 2's
  input. Polygon cannot express this.

Each run has fresh state and its own limits. The output of run 2 is judged
against the original answer, using the original input.

### Converting between judges

Converting a calling convention (argv, exit codes) is automatic.
Converting a communication protocol is not: a live two-process protocol
cannot be turned into sequential passes mechanically. When a target cannot
run the mode, its export reports `unsupported` instead of exporting
something with different semantics. The capability table:

| Mode | DOMjudge | yukicoder | Polygon | AtCoder (atcoder-rime) | Rime export |
| --- | --- | --- | --- | --- | --- |
| multi-pass | native | unsupported | unsupported | unsupported | bridge |
| multi-process | relay (interactive multi-pass, sequential protocols) | native (judgeType kept, see yukicoder docs) | unsupported | unsupported | bridge |
| run-twice | relay (interactive multi-pass) | unsupported | native (identity transfer only) | unsupported | bridge |
