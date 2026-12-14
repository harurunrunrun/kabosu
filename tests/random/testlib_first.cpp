// testlib.h and kabosu_random.hpp in one translation unit (testlib first).
#include "testlib.h"
#include "kabosu_random.hpp"

int main(int argc, char* argv[]) {
    registerGen(argc, argv, 1);
    kabosu::random::Rng r(kabosu::random::parse_seed("0123456789abcdef"));
    std::vector<int> v = {1, 2, 3};
    shuffle(v.begin(), v.end());          // testlib's global shuffle
    r.shuffle(v.begin(), v.end());        // kabosu's member shuffle
    std::printf("%d %llu\n", rnd.next(1, 10), static_cast<unsigned long long>(r.uniform_below(10)));
    return 0;
}
