// Prints the raw mt19937_64 stream for a seed, then the results of a fixed
// sequence of public API calls on a fresh generator with the same seed.
// test_random_header.py recomputes every mapped value from the raw stream
// with an independent Python implementation and compares.
//
// Output format (one item per line):
//   raw <u64>                        (RAW_COUNT lines)
//   below <n> <result>
//   u64 <lo> <hi> <result>
//   i64 <lo> <hi> <result>
//   real01 <%.17g result> <bits of result as u64>
//   shuffle <len> <elements...>
//   end <total raw values consumed by the call sequence>

#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <vector>

#include "kabosu_random.hpp"

namespace kr = kabosu::random;

static const int RAW_COUNT = 20000;

int main(int argc, char** argv) {
    std::uint64_t seed = argc > 1 ? kr::parse_seed(argv[1]) : 0x0123456789abcdefULL;
    {
        kr::Rng raw(seed);
        for (int i = 0; i < RAW_COUNT; ++i) std::printf("raw %" PRIu64 "\n", raw.next_u64());
    }
    kr::Rng r(seed);
    const std::uint64_t U = std::numeric_limits<std::uint64_t>::max();
    const std::int64_t IMIN = std::numeric_limits<std::int64_t>::min();
    const std::int64_t IMAX = std::numeric_limits<std::int64_t>::max();

    const std::uint64_t below_ns[] = {1, 2, 3, 7, 10, 1000000007ULL, (1ULL << 32) + 1,
                                      (1ULL << 63) - 1, (1ULL << 63), (1ULL << 63) + 1,
                                      (1ULL << 63) + 12345, U - 1, U};
    for (int rep = 0; rep < 20; ++rep)
        for (std::uint64_t n : below_ns) std::printf("below %" PRIu64 " %" PRIu64 "\n", n, r.uniform_below(n));

    const std::uint64_t u_ranges[][2] = {{0, 0}, {5, 5}, {U, U}, {0, U}, {1, U}, {0, U - 1},
                                         {10, 20}, {U - 3, U}, {1ULL << 62, (1ULL << 63) + 7}};
    for (int rep = 0; rep < 20; ++rep)
        for (auto& p : u_ranges)
            std::printf("u64 %" PRIu64 " %" PRIu64 " %" PRIu64 "\n", p[0], p[1], r.uniform_u64(p[0], p[1]));

    const std::int64_t i_ranges[][2] = {{IMIN, IMAX}, {IMIN, IMIN}, {IMAX, IMAX}, {IMIN, IMIN + 2},
                                        {IMAX - 2, IMAX}, {-5, 5}, {-1, 0}, {0, 0}, {-1000000, -999990},
                                        {IMIN, 0}, {-1, IMAX}, {IMIN + 1, IMAX}, {-3, IMAX / 2}};
    for (int rep = 0; rep < 20; ++rep)
        for (auto& p : i_ranges)
            std::printf("i64 %" PRId64 " %" PRId64 " %" PRId64 "\n", p[0], p[1], r.uniform_i64(p[0], p[1]));

    for (int rep = 0; rep < 50; ++rep) {
        double d = r.real01();
        std::uint64_t bits;
        std::memcpy(&bits, &d, sizeof bits);
        std::printf("real01 %.17g %" PRIu64 "\n", d, bits);
    }

    for (int len : {0, 1, 2, 3, 5, 10, 64}) {
        std::vector<int> v(len);
        for (int i = 0; i < len; ++i) v[i] = i;
        r.shuffle(v.begin(), v.end());
        std::printf("shuffle %d", len);
        for (int x : v) std::printf(" %d", x);
        std::printf("\n");
    }

    // Number of raw values consumed: find the call sequence's next output in
    // the recorded raw stream (a 64-bit collision is not a practical concern).
    std::vector<std::uint64_t> stream;
    {
        kr::Rng raw(seed);
        for (int i = 0; i < RAW_COUNT; ++i) stream.push_back(raw.next_u64());
    }
    const std::uint64_t next = r.next_u64();
    long consumed = 0;
    while (consumed < RAW_COUNT && stream[consumed] != next) ++consumed;
    std::printf("end %ld\n", consumed);
    return 0;
}
