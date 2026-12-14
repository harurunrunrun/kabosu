#include <algorithm>
#include <iostream>
#include <string>

// The manager first sends the role (1 or 2), then a string.
// Role 1 encodes, role 2 decodes; the encoding here is reversal.
int main() {
    int role;
    std::string s;
    std::cin >> role >> s;
    std::reverse(s.begin(), s.end());
    std::cout << s << std::endl;
}
