// DOMjudge output validator (multi-pass).
// argv: INPUT ANSWER FEEDBACK_DIR; stdin: team output. Exit 42 = AC, 43 = WA.
#include <fstream>
#include <iostream>
#include <string>

static int accept() { return 42; }
static int reject(const std::string& dir, const std::string& msg) {
    std::ofstream(dir + "/judgemessage.txt", std::ios::app) << msg << '\n';
    return 43;
}

int main(int argc, char** argv) {
    if (argc < 4) return 1;
    std::string dir = argv[3];
    std::ifstream in(argv[1]);
    std::string kind, value;
    in >> kind >> value;
    std::string out;
    if (!(std::cin >> out)) return reject(dir, "no output");
    std::string extra;
    if (std::cin >> extra) return reject(dir, "trailing output");
    if (kind == "encode") {
        if (out.empty() || out.size() > 40) return reject(dir, "bad code length");
        for (char c : out) if (c < 'a' || c > 'z') return reject(dir, "bad code character");
        std::ofstream(dir + "/secret.txt") << value << '\n';
        std::ofstream(dir + "/nextpass.in") << "decode " << out << '\n';
        return accept();
    }
    std::ifstream saved(dir + "/secret.txt");
    std::string secret;
    saved >> secret;
    if (out != secret) return reject(dir, "decoded " + out + ", expected " + secret);
    return accept();
}
