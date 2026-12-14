// Usage: generator SEED
#include <iostream>
#include <string>

#include "kabosu_random.hpp"

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    kabosu::random::Rng rng(kabosu::random::parse_seed(argv[1]));
    const std::size_t n = static_cast<std::size_t>(rng.uniform_u64(1, 100));
    std::string s;
    for (std::size_t i = 0; i < n; ++i) s += char('a' + rng.uniform_below(26));
    std::cout << s << '\n';
}
