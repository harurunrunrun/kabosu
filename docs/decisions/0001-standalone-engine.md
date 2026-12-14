# 0001: One standalone execution engine, shared with Rime exports

Date: 2026-12-14. Status: accepted.

## Context

Rime exports must run on the pinned Rime without kabosu installed, for
multi-pass, multi-process and run-twice problems too, and with kabosu's
time, memory and output limits.

## Decision

`kabosu/execution/engine.py` uses only the standard library. kabosu runs it
in-process, and the Rime exporter copies the file verbatim as
`kabosu_engine.py`. The bridge plugs into Rime through existing rime_plus
interfaces, so Rime itself needs no fork:

- a reactive program (`kupc_reactive_runner`): the bridge;
- a judge (`rime_judge_runner`): verdicts;
- a generator: preparation and regeneration.

Inner limits are enforced by the bridge. Rime's `time_limit` is set to an
outer budget, so the two timers never compete.

## Consequences

One implementation is tested by both paths, and the differential tests
compare them. The engine cannot use third-party packages.
