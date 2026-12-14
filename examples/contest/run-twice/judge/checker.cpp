#include "testlib.h"

int main(int argc, char** argv) {
    registerTestlibCmd(argc, argv);
    inf.readToken();
    long long x = inf.readLong();
    long long got = ouf.readLong();
    if (got != x) quitf(_wa, "got %lld, expected %lld", got, x);
    quitf(_ok, "ok");
}
