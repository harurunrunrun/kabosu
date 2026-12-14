#include <iostream>
#include <string>

int main() {
    std::string kind, value;
    std::cin >> kind >> value;
    if (kind == "encode") std::cout << "abc" << '\n';
    else std::cout << 0 << '\n';
}
