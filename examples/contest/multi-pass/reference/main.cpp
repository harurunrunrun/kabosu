#include <iostream>
#include <string>

// Pass 1 input: "encode X". Pass 2 input: "decode CODE".
int main() {
    std::string kind, value;
    std::cin >> kind >> value;
    if (kind == "encode") {
        unsigned long long x = std::stoull(value);
        std::string code;
        do { code += char('a' + x % 26); x /= 26; } while (x > 0);
        std::cout << code << '\n';
    } else {
        unsigned long long x = 0;
        for (auto it = value.rbegin(); it != value.rend(); ++it) x = x * 26 + (*it - 'a');
        std::cout << x << '\n';
    }
}
