// Usage: generator SEED
#include <iostream>

#include "kabosu_random.hpp"

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    kabosu::random::Rng rng(kabosu::random::parse_seed(argv[1]));
    std::cout << "encode " << rng.uniform_u64(0, 1000000000000000000ULL) << '\n';
}
