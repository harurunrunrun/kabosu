// kabosu-run-twice-v1 transformer.
// argv: INPUT RUN1_OUTPUT RUN2_INPUT. Exit 0 = continue, otherwise WA.
#include <fstream>
#include <string>

int main(int argc, char** argv) {
    if (argc < 4) return 3;
    std::ifstream out(argv[2]);
    std::string code, extra;
    if (!(out >> code) || (out >> extra)) return 1;
    if (code.empty() || code.size() > 40) return 1;
    for (char c : code) if (c < 'a' || c > 'z') return 1;
    std::ofstream(argv[3]) << "decode " << code << '\n';
    return 0;
}
