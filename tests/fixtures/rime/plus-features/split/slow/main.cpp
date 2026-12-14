#include <iostream>
int main() { long long n; std::cin >> n; if (n > 100) { volatile unsigned long long s = 0; for (;;) s++; } std::cout << 0 << ' ' << n << '\n'; }
