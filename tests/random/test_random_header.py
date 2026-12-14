"""Tests for include/kabosu_random.hpp (algorithm kabosu-rng-v1).

The C++ programs in this directory are compiled with every available compiler
(g++, and clang++ when it can build a C++ program), at -O0 and -O2, and with
sanitizers when the toolchain supports them. See docs/random.md.
"""

from __future__ import annotations

import functools
import shutil
import struct
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
INCLUDE = HERE.parent.parent / "include"
SEED = 0x0123456789ABCDEF
U64 = (1 << 64) - 1

STD = "-std=c++17"
SANITIZE = ["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
STRICT = ["-Wall", "-Wextra", "-Wpedantic", "-Wconversion", "-Wsign-conversion", "-Werror"]


# --------------------------------------------------------------------------
# Compiler discovery and building
# --------------------------------------------------------------------------


def _compiles(argv: list[str], tmp: Path, extra: tuple[str, ...] = ()) -> bool:
    src = tmp / "probe.cpp"
    src.write_text("#include <cstdint>\n#include <random>\nint main() { return 0; }\n")
    proc = subprocess.run(
        [*argv, STD, *extra, str(src), "-o", str(tmp / "probe")],
        capture_output=True,
        check=False,
    )
    return (
        proc.returncode == 0 and subprocess.run([str(tmp / "probe")], check=False).returncode == 0
    )


@functools.cache
def _compilers(tmp: Path) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    gxx = shutil.which("g++")
    if gxx and _compiles([gxx], tmp):
        found["g++"] = [gxx]
    clang = shutil.which("clang++")
    if clang:
        if _compiles([clang], tmp):
            found["clang++"] = [clang]
        elif gxx:
            # clang may select a GCC installation without libstdc++ headers;
            # point it at the one g++ itself uses.
            libgcc = subprocess.run(
                [gxx, "-print-libgcc-file-name"], capture_output=True, text=True, check=False
            ).stdout.strip()
            argv = [clang, f"--gcc-install-dir={Path(libgcc).parent}"]
            if libgcc and _compiles(argv, tmp):
                found["clang++"] = argv
    return found


@pytest.fixture(scope="session")
def build_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("kabosu_random")


def _compiler(build_dir: Path, name: str) -> list[str]:
    if shutil.which(name) is None:
        pytest.skip(f"{name} not installed")
    argv = _compilers(build_dir).get(name)
    if argv is None:
        pytest.skip(f"{name} cannot build a C++17 program in this environment")
    return argv


@functools.cache
def _build(build_dir: Path, compiler: tuple[str, ...], source: str, flags: tuple[str, ...]) -> Path:
    tag = "_".join(f.strip("-").replace("=", "").replace(",", "") for f in flags) or "default"
    out = build_dir / f"{Path(compiler[0]).name}_{Path(source).stem}_{tag}"
    cmd = [*compiler, STD, *flags, f"-I{INCLUDE}", f"-I{HERE}", str(HERE / source), "-o", str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"compile failed: {' '.join(cmd)}\n{proc.stderr}"
    return out


def build(build_dir: Path, name: str, source: str, flags: list[str]) -> Path:
    return _build(build_dir, tuple(_compiler(build_dir, name)), source, tuple(flags))


def run(exe: Path, *args: str) -> str:
    proc = subprocess.run(
        [str(exe), *args], capture_output=True, text=True, timeout=60, check=False
    )
    assert proc.returncode == 0, (
        f"{exe.name} failed ({proc.returncode})\n{proc.stdout}\n{proc.stderr}"
    )
    return proc.stdout


def _sanitizers_supported(build_dir: Path, name: str) -> bool:
    return _compiles(_compiler(build_dir, name), build_dir, tuple(SANITIZE))


COMPILERS = ["g++", "clang++"]
OPT_LEVELS = ["-O0", "-O2"]


# --------------------------------------------------------------------------
# Independent Python reference
# --------------------------------------------------------------------------


def mt19937_64(seed: int) -> Iterator[int]:
    """Reference MT19937-64 (Matsumoto & Nishimura parameters, as in [rand.predef])."""
    n, m = 312, 156
    mask = U64
    mt = [seed & mask]
    for i in range(1, n):
        mt.append((6364136223846793005 * (mt[-1] ^ (mt[-1] >> 62)) + i) & mask)
    upper, lower = 0xFFFFFFFF80000000, 0x7FFFFFFF
    idx = n
    while True:
        if idx >= n:
            for i in range(n):
                x = (mt[i] & upper) | (mt[(i + 1) % n] & lower)
                xa = x >> 1
                if x & 1:
                    xa ^= 0xB5026F5AA96619E9
                mt[i] = mt[(i + m) % n] ^ xa
            idx = 0
        y = mt[idx]
        idx += 1
        y ^= (y >> 29) & 0x5555555555555555
        y ^= (y << 17) & 0x71D67FFFEDA60000
        y ^= (y << 37) & 0xFFF7EEE000000000
        y ^= y >> 43
        yield y & mask


class RefRng:
    """Range mappings of kabosu-rng-v1, written independently of the header."""

    def __init__(self, raw: Iterator[int]) -> None:
        self.raw = raw
        self.consumed = 0

    def next(self) -> int:
        self.consumed += 1
        return next(self.raw)

    def below(self, n: int) -> int:
        assert 0 < n < (1 << 64)
        reject = (1 << 64) % n  # raw values in [0, 2^64 mod n) are rejected
        while True:
            x = self.next()
            if x >= reject:
                return x % n

    def u64(self, lo: int, hi: int) -> int:
        assert 0 <= lo <= hi <= U64
        if lo == 0 and hi == U64:
            return self.next()
        return lo + self.below(hi - lo + 1)

    def i64(self, lo: int, hi: int) -> int:
        bias = 1 << 63
        return self.u64(lo + bias, hi + bias) - bias

    def real01_bits(self) -> int:
        value = (self.next() >> 11) / float(1 << 53)
        bits: int = struct.unpack("<Q", struct.pack("<d", value))[0]
        return bits

    def shuffle(self, items: list[int]) -> None:
        for i in range(len(items) - 1, 0, -1):
            j = self.below(i + 1)
            items[i], items[j] = items[j], items[i]


def check_stream_output(text: str, seed: int) -> None:
    lines = text.splitlines()
    raw = [int(line.split()[1]) for line in lines if line.startswith("raw ")]
    # The engine itself, against the Python MT19937-64.
    engine = mt19937_64(seed)
    assert raw == [next(engine) for _ in raw]

    ref = RefRng(iter(raw))
    ops = [line.split() for line in lines if not line.startswith("raw ")]
    kinds = set()
    for op in ops:
        kind = op[0]
        kinds.add(kind)
        if kind == "below":
            assert ref.below(int(op[1])) == int(op[2]), op
        elif kind == "u64":
            assert ref.u64(int(op[1]), int(op[2])) == int(op[3]), op
        elif kind == "i64":
            assert ref.i64(int(op[1]), int(op[2])) == int(op[3]), op
        elif kind == "real01":
            assert ref.real01_bits() == int(op[2]), op
        elif kind == "shuffle":
            items = list(range(int(op[1])))
            ref.shuffle(items)
            assert items == [int(x) for x in op[2:]], op
        elif kind == "end":
            assert ref.consumed == int(op[1])
        else:
            raise AssertionError(f"unknown line {op}")
    assert kinds == {"below", "u64", "i64", "real01", "shuffle", "end"}


def test_python_reference_engine_known_vector() -> None:
    engine = mt19937_64(5489)
    for _ in range(9999):
        next(engine)
    assert next(engine) == 9981545732273789042


# --------------------------------------------------------------------------
# C++ programs
# --------------------------------------------------------------------------


@pytest.mark.parametrize("opt", OPT_LEVELS)
@pytest.mark.parametrize("compiler", COMPILERS)
def test_api(build_dir: Path, compiler: str, opt: str) -> None:
    assert run(build(build_dir, compiler, "api.cpp", [opt, "-Wall", "-Wextra"])).strip() == "ok"


@pytest.mark.parametrize("opt", OPT_LEVELS)
@pytest.mark.parametrize("compiler", COMPILERS)
def test_exhaustive_reduced_width(build_dir: Path, compiler: str, opt: str) -> None:
    out = run(build(build_dir, compiler, "exhaustive.cpp", [opt]))
    assert out.splitlines()[-1] == "ok"


@pytest.mark.parametrize("opt", OPT_LEVELS)
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("seed", ["0123456789abcdef", "0000000000000000", "ffffffffffffffff"])
def test_stream_matches_python_reference(
    build_dir: Path, compiler: str, opt: str, seed: str
) -> None:
    out = run(build(build_dir, compiler, "stream.cpp", [opt]), seed)
    check_stream_output(out, int(seed, 16))


@pytest.mark.parametrize("compiler", COMPILERS)
def test_stream_identical_across_builds(build_dir: Path, compiler: str) -> None:
    outputs = {opt: run(build(build_dir, compiler, "stream.cpp", [opt])) for opt in OPT_LEVELS}
    if compiler == "clang++" and "g++" in _compilers(build_dir):
        outputs["g++"] = run(build(build_dir, "g++", "stream.cpp", ["-O2"]))
    assert len(set(outputs.values())) == 1


@pytest.mark.parametrize("source", ["api.cpp", "exhaustive.cpp"])
@pytest.mark.parametrize("compiler", COMPILERS)
def test_sanitizers(build_dir: Path, compiler: str, source: str) -> None:
    if not _sanitizers_supported(build_dir, compiler):
        pytest.skip(f"{compiler} cannot link ASan/UBSan here")
    out = run(build(build_dir, compiler, source, SANITIZE))
    assert out.splitlines()[-1] == "ok"


@pytest.mark.parametrize("compiler", COMPILERS)
def test_header_is_warning_free(build_dir: Path, compiler: str) -> None:
    build(build_dir, compiler, "api.cpp", ["-O2", *STRICT])
    build(build_dir, compiler, "exhaustive.cpp", ["-O2", *STRICT])


@pytest.mark.parametrize("source", ["testlib_first.cpp", "testlib_second.cpp"])
@pytest.mark.parametrize("compiler", COMPILERS)
def test_coexists_with_testlib(build_dir: Path, compiler: str, source: str) -> None:
    out = run(build(build_dir, compiler, source, ["-O2"])).split()
    assert len(out) == 2
    assert 1 <= int(out[0]) <= 10
    assert 0 <= int(out[1]) < 10


def test_auxiliary_chi_square_smoke(build_dir: Path) -> None:
    """Auxiliary statistical smoke test (fixed seed, loose threshold).

    9 degrees of freedom; P(chi2 > 40) is about 7e-6 for a uniform source.
    This is not a proof of correctness; the exhaustive tests are.
    """
    name = "g++" if shutil.which("g++") else "clang++"
    chi2 = float(run(build(build_dir, name, "chi_square.cpp", ["-O2"])))
    assert chi2 < 40.0
