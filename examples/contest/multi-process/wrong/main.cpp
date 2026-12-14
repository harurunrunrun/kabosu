#include <iostream>
#include <string>

int main() {
    int role;
    std::string s;
    std::cin >> role >> s;
    std::cout << (role == 1 ? s : s + "x") << std::endl;
}
