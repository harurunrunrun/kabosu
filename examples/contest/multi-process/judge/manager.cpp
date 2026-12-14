// yukicoder-style communication manager.
// FD 0/1: process 1 (read/write), FD 3/4: process 2 (read/write).
// argv: INPUT ANSWER SOURCE SCORE_FILE. Exit 0 = AC, otherwise WA.
#include <cstdio>
#include <fstream>
#include <iostream>
#include <string>

int main(int argc, char** argv) {
    if (argc < 2) return 1;
    std::ifstream in(argv[1]);
    std::string secret;
    in >> secret;
    FILE* r1 = fdopen(0, "r");
    FILE* w1 = fdopen(1, "w");
    FILE* r2 = fdopen(3, "r");
    FILE* w2 = fdopen(4, "w");
    if (!r1 || !w1 || !r2 || !w2) return 1;
    std::fprintf(w1, "1 %s\n", secret.c_str());
    std::fflush(w1);
    char buf[1 << 16];
    if (std::fscanf(r1, "%65535s", buf) != 1) return 1;
    std::string code = buf;
    std::fprintf(w2, "2 %s\n", code.c_str());
    std::fflush(w2);
    if (std::fscanf(r2, "%65535s", buf) != 1) return 1;
    return std::string(buf) == secret ? 0 : 1;
}
