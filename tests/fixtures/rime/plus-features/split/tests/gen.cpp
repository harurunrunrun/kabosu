#include <fstream>
#include <string>
int main() {
    for (int i = 0; i < 3; ++i) std::ofstream("2" + std::to_string(i) + "-large.in") << 1000000 + i * 7 << '\n';
}
