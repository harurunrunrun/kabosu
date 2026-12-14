# Toolchains

## Lock file

`kabosu toolchain update` detects the installed C, C++ and Python tools.
Commands come from `CC`, `CXX` and `KABOSU_PYTHON`, defaulting to `gcc`,
`g++` and `python3`. It records each tool's path, its `--version` line,
its target triple (`-dumpmachine`), the platform and the SHA-256 of the
bundled headers in `toolchain.lock.json`. Every later build compares the
installed tools with the lock and stops on drift unless `--allow-drift` is
given. Builds never fetch "latest".

"Update to the latest stable release" means: install the release you have
checked on the official GCC/LLVM/Python release pages, then run
`kabosu toolchain update` to verify and record it. kabosu does not download
compilers.

The compiler version and the language standard are separate settings.
New C++ programs default to `-std=c++23`, and C programs to `-std=c17`,
plus `-O2`. Imported Rime programs keep their effective Rime flags (for
example `-std=c++11 -O2` from rime_plus).

## One build path for every role

Generators, validators, checkers, interactors, managers, transformers and
solutions all go through the same planner (`kabosu.toolchains.toolchain.plan`).
C and C++ are compiled with `-MMD`. The resulting header list (common
headers and `testlib.h` included) is part of the cache fingerprint, together
with the source, dependencies, flags, standard and compiler identity. The
include path is: the program's own `deps/`, the source directory, the
project `common/`, then kabosu's bundled `include/` (`testlib.h`,
`kabosu_random.hpp`).

## Judge profiles

The compiler versions of DOMjudge, yukicoder, AtCoder and Polygon are not
recorded by kabosu. Before exporting, check that the language standard you
use is available on the target judge.

## Limits on the local machine

Linux is the reference platform.

| Limit | Mechanism |
| --- | --- |
| CPU time | `RLIMIT_CPU`, plus a measured `ru_utime + ru_stime` check |
| Wall time | `max(2 × limit, limit + 1 s)`; the process group is killed |
| Memory | `RLIMIT_DATA` and `RLIMIT_STACK`; peak RSS is measured |
| Output | `RLIMIT_FSIZE` for files; byte counting for pipes |

When a limit-hit process ends by crashing, kabosu reports MLE if its peak
RSS reached 90% of the limit or its stderr mentions `bad_alloc` or
`MemoryError`. Values that could not be measured are reported as `null`,
never as 0. macOS and WSL1 lack some of these limits and are not tested.
