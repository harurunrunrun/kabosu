#include "testlib.h"
#include <iostream>

int main(int argc, char** argv) {
    registerInteraction(argc, argv);
    long long secret = inf.readLong();
    for (int q = 0; q < 31; ++q) {
        std::string kind = ouf.readToken();
        long long v = ouf.readLong(1LL, 1000000000LL, "value");
        if (kind == "!") {
            tout << q << std::endl;
            if (v == secret) quitf(_ok, "found in %d queries", q);
            quitf(_wa, "wrong answer %lld", v);
        }
        if (kind != "?") quitf(_pe, "unknown command");
        if (v == secret) std::cout << "=" << std::endl;
        else if (v > secret) std::cout << "<" << std::endl;
        else std::cout << ">" << std::endl;
    }
    quitf(_wa, "too many queries");
}
