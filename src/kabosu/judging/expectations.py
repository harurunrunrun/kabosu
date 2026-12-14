"""Decide whether a solution behaved as expected."""

from __future__ import annotations

from kabosu.judging.patterns import match_case
from kabosu.model import Expectation, SubtaskSpec
from kabosu.model.results import ExpectationResult


def compute_score(subtasks: tuple[SubtaskSpec, ...], verdicts: dict[str, str]) -> int:
    """Sum the scores of subtasks whose matching cases are all AC."""
    total = 0
    for st in subtasks:
        matched = [v for cid, v in verdicts.items()
                   if any(match_case(cid, p) for p in st.cases)]
        if all(v == "AC" for v in matched):
            total += st.score
    return total


def evaluate(exp: Expectation, verdicts: dict[str, str],
             subtasks: tuple[SubtaskSpec, ...] = ()) -> ExpectationResult:
    """``verdicts`` maps case id -> verdict, in case order."""
    errors = [cid for cid, v in verdicts.items() if v == "JUDGE_ERROR"]
    if errors:
        return ExpectationResult(False, f"{errors[0]}: judge error")
    if not verdicts:
        return ExpectationResult(False, "no test case")
    score = compute_score(subtasks, verdicts) if subtasks else None
    if exp.score is not None:
        if score is None:
            return ExpectationResult(False, "expected score given but no subtasks defined")
        ok = score == exp.score
        return ExpectationResult(ok, f"score {score}" + ("" if ok else f" (expected {exp.score})"),
                                 score)
    if exp.result == "accepted":
        for cid, v in verdicts.items():
            if v != "AC":
                return ExpectationResult(False, f"{cid}: {v}", score)
        return ExpectationResult(True, "all accepted", score)
    if exp.cases:
        selected = {}
        for pattern in exp.cases:
            hits = [cid for cid in verdicts if match_case(cid, pattern)]
            if not hits:
                return ExpectationResult(False, f"challenge case not found: {pattern}", score)
            for cid in hits:
                selected[cid] = verdicts[cid]
    else:
        selected = dict(verdicts)
    failing = {cid: v for cid, v in selected.items() if v != "AC"}
    unexpected = {cid: v for cid, v in failing.items() if v not in exp.verdicts}
    if unexpected:
        cid, v = next(iter(unexpected.items()))
        return ExpectationResult(False, f"{cid}: unexpected verdict {v}", score)
    if exp.match == "all":
        passed = [cid for cid, v in selected.items() if v == "AC"]
        if passed:
            return ExpectationResult(False, f"{passed[0]}: unexpectedly accepted", score)
        return ExpectationResult(True, "expectedly failed all selected cases", score)
    if not failing:
        return ExpectationResult(False, "unexpectedly accepted all selected cases", score)
    cid, v = next(iter(failing.items()))
    return ExpectationResult(True, f"{cid}: {v}", score)
