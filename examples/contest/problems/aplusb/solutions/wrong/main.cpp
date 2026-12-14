#include <iostream>

int main() {
    long long a, b;
    std::cin >> a >> b;
    if (a < 0) a = -a;  // bug: drops the sign of a
    std::cout << a + b << '\n';
}
