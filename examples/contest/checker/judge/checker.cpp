#include "testlib.h"

int main(int argc, char** argv) {
    registerTestlibCmd(argc, argv);
    long long n = inf.readLong();
    long long x = ouf.readLong(0LL, n, "x");
    long long y = ouf.readLong(0LL, n, "y");
    if (x + y != n) quitf(_wa, "x + y = %lld, expected %lld", x + y, n);
    quitf(_ok, "ok");
}
