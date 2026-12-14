# Reproducible random numbers (`kabosu_random.hpp`)

`include/kabosu_random.hpp` is a header-only C++17 library for test data
generators. It gives the same values for the same seed on every conforming
compiler and platform, handles the full signed and unsigned 64-bit ranges, and
adds no bias when it maps raw values to a range.

```cpp
#include "kabosu_random.hpp"

int main(int argc, char** argv) {
    kabosu::random::Rng rng(kabosu::random::parse_seed(argv[1]));  // e.g. {seed}
    long long n = rng.uniform_i64(1, 200000);
    // ...
}
```

The header is shipped inside the kabosu wheel. Generators that include it
must have it available wherever they are rebuilt (for example next to the
generator in an exported package).

**Not for cryptography.** It is meant for generating test data only.

## API

All names are in namespace `kabosu::random`.

| API | Contract |
| --- | --- |
| `algorithm_version()` | Returns `"kabosu-rng-v1"`, the version of the whole output contract |
| `parse_seed(const std::string&)` | Exactly 16 hexadecimal digits (either case), optional `0x`/`0X` prefix. Anything else throws `std::invalid_argument` |
| `Rng(std::uint64_t seed)` | Generator seeded explicitly. There is no default or time-based seed |
| `next_u64()` | One raw 64-bit engine output |
| `uniform_below(n)` | Uniform integer in `[0, n)`. `n == 0` throws; it does not mean "full width" |
| `uniform_u64(lo, hi)` | Uniform unsigned integer in `[lo, hi]`, both ends included. `lo > hi` throws |
| `uniform_i64(lo, hi)` | Uniform signed integer in `[lo, hi]`, both ends included. `lo > hi` throws |
| `real01()` | Uniform `double` in `[0, 1)` on the grid `k * 2^-53` |
| `shuffle(first, last)` | Fisher–Yates shuffle of a random-access range |

Invalid arguments are checked in every build mode, not only with assertions
enabled. A call that throws consumes no random values.

## What `kabosu-rng-v1` fixes

The whole output sequence is part of the versioned contract. If any item below
changes, the algorithm identifier changes too.

- **Engine.** `std::mt19937_64`, seeded with the 64-bit seed through its
  standard `seed(value)` constructor. Its output sequence is defined by the C++
  standard ([rand.predef]); the 10000th output for the default seed 5489 must
  be 9981545732273789042.
- **`uniform_below(n)`.** Compute `threshold = (2^64 - n) mod n` (which equals
  `2^64 mod n`) in unsigned 64-bit arithmetic. Draw raw values `x` until
  `x >= threshold`, then return `x % n`. The number of accepted raw values is
  a multiple of `n`, so if the raw values are uniform the result is exactly
  uniform. This is a statement about the range mapping only, not a claim that
  the engine produces truly independent uniform values.
- **`uniform_u64(lo, hi)`.** If the range is `[0, 2^64 - 1]`, return one raw
  value (the width `2^64` does not fit in 64 bits). Otherwise return
  `lo + uniform_below(hi - lo + 1)`. A single-point range consumes one value.
- **`uniform_i64(lo, hi)`.** Map both ends to unsigned with the
  order-preserving map `v + 2^63` (implemented as "flip the sign bit" without
  implementation-defined conversions), call `uniform_u64`, and map back. The
  signed expression `hi - lo + 1` is never evaluated.
- **`real01()`.** `(next_u64() >> 11) * 2^-53`, i.e. the top 53 bits.
- **`shuffle(first, last)`.** For `i = n-1` down to `1`, swap element `i` with
  element `uniform_below(i + 1)`. Ranges of length 0 or 1 consume no values;
  a range of length `n >= 2` makes `n - 1` calls to `uniform_below`.

### Why the standard distributions are not used

`std::uniform_int_distribution`, `std::uniform_real_distribution` and
`std::shuffle` are specified only by their statistical properties. GCC's
libstdc++, LLVM's libc++ and MSVC's library produce different values from the
same engine state, and may change between versions. A generator using them
would create different test data on a different judge or a newer compiler.
kabosu therefore uses only the engine (whose sequence is fixed by the standard)
and does all mapping itself.

## Seeds

Seeds are written as **16 lowercase hexadecimal digits** in configuration
files and manifests (a string, so that 64-bit values survive JSON parsers that
use doubles).

When a generated case has no explicit `seed`, kabosu derives one from the
project's `master_seed`:

```
payload = "kabosu-seed-v1" NUL master_seed NUL problem_id NUL generator_id NUL case_id
seed    = first 16 hex digits of SHA-256(UTF-8(payload))
```

`NUL` is the byte `0x00`; `master_seed` is lowercased first. For example,
master seed `0123456789abcdef`, problem `aplusb`, generator `gen` and case
`random-01` give the case seed `d341a566ca7c6013`. The derivation does not
depend on time, process IDs, Python's `hash()` or the order in which tasks run,
so it is the same with any `--jobs` value.

Generator arguments are argv arrays, and these placeholders are replaced in
each argument:

| Placeholder | Value |
| --- | --- |
| `{seed}` | The case seed, 16 hex digits (pass it to `parse_seed`) |
| `{seed_dec}` | The same seed as an unsigned decimal integer |
| `{case_id}`, `{problem_id}`, `{testset_id}` | The corresponding IDs |

A 64-bit seed selects one of 2^64 engine states. That is not the same as
choosing uniformly among all possible `mt19937_64` states, and kabosu does not
claim it is.

## Using it with testlib

`testlib.h` and `kabosu_random.hpp` can be included in the same translation
unit, in either order. testlib checkers, validators and interactors keep
working unchanged.

- Do not replace testlib's `rnd` with macros or wrappers. `rnd` and
  `kabosu::random::Rng` are separate generators with separate sequences.
- Existing generators that use testlib's `rnd` keep using the pinned testlib
  and their existing seeds, so their data is reproduced exactly.
- New generators should use `kabosu::random`.
- Moving a generator from `rnd` to `kabosu::random` is an explicit migration:
  the same seed produces different test data afterwards, and the change must be
  reviewed and recorded like any other change to test data.

## Verification

The tests live in `tests/random/` and run with
`pytest tests/random`. They compile the C++ test programs with every
compiler that can build C++17 in the environment and skip compilers that are
missing.

| Check | How |
| --- | --- |
| Engine known vector | 10000th output of `mt19937_64` with seed 5489, both through `std::mt19937_64` and `Rng`; also a pure-Python MT19937-64 compared against the C++ raw stream |
| Golden values | Fixed outputs of `Rng(0x0123456789abcdef)` for every API; a change means the contract was broken |
| Independent reference | A Python implementation of `uniform_below`, `uniform_u64`, `uniform_i64`, `real01` and `shuffle` recomputes every mapped value from the raw stream printed by the C++ program, for three seeds, including near-`2^63` widths with frequent rejection, and checks how many raw values were consumed |
| 8-bit exhaustive | The width-generic mapping in `kabosu::random::detail` instantiated for 8 bits: every raw value for every `n` in 1..255, every unsigned range `lo <= hi` (including the full range), and every signed `int8` range. Each result must occur equally often and exactly `2^8 mod width` raw values must be rejected |
| 16-bit | The same checks for widths 1, 2, 3, `2^k - 1`, `2^k`, `2^k + 1`, `2^15 ± 1`, 65534, 65535, 48 pseudo-random widths, the full 65536 range, and boundary signed `int16` ranges |
| 64-bit edge cases | Full-width `u64`/`i64` ranges, single-point ranges, `INT64_MIN`/`INT64_MAX`/`UINT64_MAX` endpoints, ranges crossing zero, inverted ranges and `uniform_below(0)` throwing, `parse_seed` rejecting bad input, shuffles of length 0 and 1 consuming nothing |
| Build modes | `-O0` and `-O2`; AddressSanitizer + UndefinedBehaviorSanitizer with `-fno-sanitize-recover=all`; a warning-free build with `-Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion -Werror`; identical output across optimization levels and compilers |
| testlib coexistence | Two programs including both headers in each order, compiled and run |
| Statistical smoke test | Auxiliary only: chi-square of 100000 draws of `uniform_below(10)` with a fixed seed against a loose threshold. It is not a proof of correctness and is not meant to catch subtle bias; the exhaustive checks are |

Verified so far (2026-12-14): GCC 15.2 and Clang 21.1 (with libstdc++ from
GCC 15) on Linux x86_64 (WSL2), C++17. **Linux arm64 and other platforms
have not been verified yet.** The contract does not depend on the platform,
but it is only claimed for configurations that have run these tests.
