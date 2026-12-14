"""Case selection patterns.

A pattern is an ``fnmatch`` glob over the case ID. A pattern starting with
``rime-input:`` is instead matched against ``<case id>.in``, which is how
Rime matches ``challenge_cases`` and ``subtask_testset`` patterns; the Rime
importer uses it to keep their meaning exactly.
"""

from __future__ import annotations

import fnmatch

RIME_PREFIX = "rime-input:"


def match_case(case_id: str, pattern: str) -> bool:
    if pattern.startswith(RIME_PREFIX):
        return fnmatch.fnmatchcase(case_id + ".in", pattern[len(RIME_PREFIX):])
    return fnmatch.fnmatchcase(case_id, pattern)
