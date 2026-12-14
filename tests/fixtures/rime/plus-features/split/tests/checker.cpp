#include "testlib.h"
int main(int argc, char** argv) {
    registerTestlibCmd(argc, argv);
    long long n = inf.readLong();
    long long x = ouf.readLong(0LL, n, "x"), y = ouf.readLong(0LL, n, "y");
    if (x + y != n) quitf(_wa, "sum mismatch");
    quitf(_ok, "ok");
}
