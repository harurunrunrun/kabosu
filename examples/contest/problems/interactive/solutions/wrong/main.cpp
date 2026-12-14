#include <iostream>
#include <string>

int main() {
    for (long long g = 1;; ++g) {  // linear search: too many queries
        std::cout << "? " << g << std::endl;
        std::string r;
        if (!(std::cin >> r)) return 0;
        if (r == "=") { std::cout << "! " << g << std::endl; return 0; }
    }
}
