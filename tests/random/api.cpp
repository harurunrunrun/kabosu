// Checks of the public 64-bit API: known engine vector, pinned golden
// values (reproducibility contract for kabosu-rng-v1), full-width ranges,
// endpoints, invalid arguments, parse_seed and shuffle value consumption.

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <limits>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

#include "check.hpp"
#include "kabosu_random.hpp"

using kabosu::random::Rng;
using kabosu::random::parse_seed;

static const std::uint64_t U = std::numeric_limits<std::uint64_t>::max();
static const std::int64_t IMIN = std::numeric_limits<std::int64_t>::min();
static const std::int64_t IMAX = std::numeric_limits<std::int64_t>::max();
static const std::uint64_t SEED = 0x0123456789abcdefULL;

// True if both generators produce the same next k outputs (state equality
// for all practical purposes; mt19937_64 state is not otherwise exposed).
static bool same_state(Rng a, Rng b, int k = 400) {
    for (int i = 0; i < k; ++i)
        if (a.next_u64() != b.next_u64()) return false;
    return true;
}

template <class F>
static bool throws_invalid(F f) {
    try {
        f();
    } catch (const std::invalid_argument&) {
        return true;
    }
    return false;
}

static std::uint64_t double_bits(double d) {
    std::uint64_t b;
    std::memcpy(&b, &d, sizeof b);
    return b;
}

int main() {
    // Known vector required by the C++ standard ([rand.predef]).
    {
        std::mt19937_64 e;
        e.discard(9999);
        CHECK(e() == 9981545732273789042ULL);
        Rng r(5489);
        std::uint64_t x = 0;
        for (int i = 0; i < 10000; ++i) x = r.next_u64();
        CHECK(x == 9981545732273789042ULL);
    }
    CHECK(std::string(kabosu::random::algorithm_version()) == "kabosu-rng-v1");

    // Golden values for Rng(0x0123456789abcdef). Changing any of these means
    // the kabosu-rng-v1 contract was broken.
    {
        Rng r(SEED);
        CHECK(r.next_u64() == 13169394222641354532ULL);
        CHECK(r.next_u64() == 341231063478520994ULL);
        CHECK(r.next_u64() == 9087906688904613890ULL);
        CHECK(r.uniform_below(10) == 7);
        CHECK(r.uniform_below(10) == 4);
        CHECK(r.uniform_below(10) == 3);
        CHECK(r.uniform_below((1ULL << 63) + 1) == 7558998582327451255ULL);
        CHECK(r.uniform_below((1ULL << 63) + 1) == 7156752634356998902ULL);
        CHECK(r.uniform_u64(100, 200) == 129);
        CHECK(r.uniform_u64(100, 200) == 166);
        CHECK(r.uniform_i64(-50, 50) == -34);
        CHECK(r.uniform_i64(-50, 50) == 20);
        CHECK(r.uniform_i64(IMIN, IMAX) == 4221252944561756394LL);
        CHECK(double_bits(r.real01()) == 0x3f9be12e4da19280ULL);
        CHECK(double_bits(r.real01()) == 0x3fda2b415f941d90ULL);
        std::vector<int> v = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9};
        r.shuffle(v.begin(), v.end());
        CHECK((v == std::vector<int>{7, 3, 8, 5, 2, 6, 1, 0, 4, 9}));
    }

    // Full-width ranges return the raw value (u64) or its ordered image (i64).
    {
        Rng a(SEED), raw(SEED);
        for (int i = 0; i < 1000; ++i) CHECK(a.uniform_u64(0, U) == raw.next_u64());
        for (int i = 0; i < 1000; ++i) {
            const std::uint64_t x = raw.next_u64() ^ (1ULL << 63);
            std::int64_t expected;
            std::memcpy(&expected, &x, sizeof expected);  // two's complement image
            CHECK(a.uniform_i64(IMIN, IMAX) == expected);
        }
    }

    // Single-point ranges return the point and consume exactly one value.
    {
        Rng a(SEED), b(SEED);
        CHECK(a.uniform_u64(0, 0) == 0);
        CHECK(a.uniform_u64(U, U) == U);
        CHECK(a.uniform_i64(IMIN, IMIN) == IMIN);
        CHECK(a.uniform_i64(IMAX, IMAX) == IMAX);
        CHECK(a.uniform_i64(0, 0) == 0);
        CHECK(a.uniform_below(1) == 0);
        for (int i = 0; i < 6; ++i) b.next_u64();
        CHECK(same_state(a, b));
    }

    // Endpoints are reachable and nothing falls outside the range.
    {
        Rng r(SEED);
        bool seen[3] = {false, false, false};
        for (int i = 0; i < 200; ++i) {
            const std::uint64_t x = r.uniform_u64(U - 1, U);
            CHECK(x >= U - 1);
            seen[x - (U - 1)] = true;
        }
        CHECK(seen[0] && seen[1]);

        bool lo_seen = false, hi_seen = false;
        for (int i = 0; i < 200; ++i) {
            const std::int64_t x = r.uniform_i64(IMIN, IMIN + 1);
            CHECK(x == IMIN || x == IMIN + 1);
            lo_seen |= x == IMIN;
            hi_seen |= x == IMIN + 1;
        }
        CHECK(lo_seen && hi_seen);
        lo_seen = hi_seen = false;
        for (int i = 0; i < 200; ++i) {
            const std::int64_t x = r.uniform_i64(IMAX - 1, IMAX);
            CHECK(x == IMAX - 1 || x == IMAX);
            lo_seen |= x == IMAX - 1;
            hi_seen |= x == IMAX;
        }
        CHECK(lo_seen && hi_seen);

        // Crossing zero.
        bool z[3] = {false, false, false};
        for (int i = 0; i < 300; ++i) {
            const std::int64_t x = r.uniform_i64(-1, 1);
            CHECK(x >= -1 && x <= 1);
            z[x + 1] = true;
        }
        CHECK(z[0] && z[1] && z[2]);
        // Wide ranges crossing zero and touching the extremes.
        for (int i = 0; i < 1000; ++i) {
            const std::int64_t a = r.uniform_i64(IMIN, 0);
            CHECK(a <= 0);
            const std::int64_t b = r.uniform_i64(-1, IMAX);
            CHECK(b >= -1);
            const std::int64_t c = r.uniform_i64(IMIN + 1, IMAX);
            CHECK(c > IMIN);
            const std::uint64_t d = r.uniform_u64(1, U);
            CHECK(d >= 1);
            const std::uint64_t e = r.uniform_u64(0, U - 1);
            CHECK(e < U);
            const std::uint64_t f = r.uniform_below(U);
            CHECK(f < U);
        }
    }

    // real01 stays in [0, 1) on the 2^-53 grid.
    {
        Rng r(SEED);
        for (int i = 0; i < 10000; ++i) {
            const double x = r.real01();
            CHECK(x >= 0.0 && x < 1.0);
            const double scaled = x * 9007199254740992.0;
            CHECK(scaled == static_cast<double>(static_cast<std::uint64_t>(scaled)));
        }
    }

    // Invalid arguments throw, also in release builds, and consume nothing.
    {
        Rng a(SEED), b(SEED);
        CHECK(throws_invalid([&] { a.uniform_below(0); }));
        CHECK(throws_invalid([&] { a.uniform_u64(2, 1); }));
        CHECK(throws_invalid([&] { a.uniform_u64(U, 0); }));
        CHECK(throws_invalid([&] { a.uniform_i64(1, -1); }));
        CHECK(throws_invalid([&] { a.uniform_i64(IMAX, IMIN); }));
        CHECK(throws_invalid([&] { a.uniform_i64(0, IMIN); }));
        CHECK(same_state(a, b));
    }

    // parse_seed accepts exactly 16 hex digits with an optional 0x prefix.
    {
        CHECK(parse_seed("0123456789abcdef") == SEED);
        CHECK(parse_seed("0123456789ABCDEF") == SEED);
        CHECK(parse_seed("0x0123456789abcdef") == SEED);
        CHECK(parse_seed("0X0123456789abcdef") == SEED);
        CHECK(parse_seed("0000000000000000") == 0);
        CHECK(parse_seed("ffffffffffffffff") == U);
        const char* bad[] = {"", "0", "0x", "123456789abcdef", "00123456789abcdef",
                             "0123456789abcdeg", " 123456789abcdef", "123456789abcdef ",
                             "+123456789abcdef", "-123456789abcdef", "0x123456789abcdef",
                             "0x0123456789abcdef0", "0123456789abcde\xff", "0g01234567890123"};
        for (const char* s : bad) CHECK(throws_invalid([&] { parse_seed(s); }));
        CHECK(throws_invalid([&] { parse_seed(std::string("01234567\0abcdef0", 16)); }));
    }

    // Shuffles of length 0 and 1 consume no raw values; length 2 consumes one.
    {
        Rng a(SEED), b(SEED);
        std::vector<int> empty, one = {42};
        a.shuffle(empty.begin(), empty.end());
        a.shuffle(one.begin(), one.end());
        CHECK(one[0] == 42);
        CHECK(same_state(a, b));
        std::vector<int> two = {1, 2};
        a.shuffle(two.begin(), two.end());
        b.next_u64();
        CHECK(same_state(a, b));
        // Works on raw pointers too.
        int arr[5] = {0, 1, 2, 3, 4};
        a.shuffle(arr, arr + 5);
        int sum = 0;
        for (int x : arr) sum += x;
        CHECK(sum == 10);
    }

    if (g_failures) return 1;
    std::printf("ok\n");
    return 0;
}
