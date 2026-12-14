// Usage: generator SEED MAX
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <string>

#include "kabosu_random.hpp"

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    kabosu::random::Rng rng(kabosu::random::parse_seed(argv[1]));
    const std::int64_t max = std::stoll(argv[2]);
    std::cout << rng.uniform_i64(-max, max) << ' ' << rng.uniform_i64(-max, max) << '\n';
}
