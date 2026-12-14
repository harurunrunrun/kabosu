// testlib.h and kabosu_random.hpp in one translation unit (kabosu first).
#include "kabosu_random.hpp"
#include "testlib.h"

int main(int argc, char* argv[]) {
    registerGen(argc, argv, 1);
    kabosu::random::Rng r(kabosu::random::parse_seed("0123456789abcdef"));
    std::printf("%d %llu\n", rnd.next(1, 10), static_cast<unsigned long long>(r.uniform_below(10)));
    return 0;
}
