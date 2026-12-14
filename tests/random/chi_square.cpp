// Auxiliary statistical smoke test: chi-square statistic of 100000 draws of
// uniform_below(10) with a fixed seed. Not a proof of correctness; the
// pytest side compares it against a loose fixed threshold.
#include <cstdint>
#include <cstdio>

#include "kabosu_random.hpp"

int main() {
    kabosu::random::Rng r(0x00000000c0ffee00ULL);
    const int N = 100000, K = 10;
    long count[K] = {};
    for (int i = 0; i < N; ++i) ++count[r.uniform_below(K)];
    double chi2 = 0;
    const double expected = double(N) / K;
    for (long c : count) {
        const double diff = static_cast<double>(c) - expected;
        chi2 += diff * diff / expected;
    }
    std::printf("%.6f\n", chi2);
    return 0;
}
