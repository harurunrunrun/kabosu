#include "testlib.h"

int main(int argc, char** argv) {
    registerValidation(argc, argv);
    inf.readToken("encode");
    inf.readSpace();
    inf.readLong(0LL, 1000000000000000000LL, "x");
    inf.readEoln();
    inf.readEof();
}
