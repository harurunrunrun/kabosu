"""Source files used by ``kabosu init`` / ``kabosu add`` templates.

Every template is a small but complete, runnable problem.
"""

from __future__ import annotations

# --------------------------------------------------------------------------
# batch: A + B
# --------------------------------------------------------------------------

BATCH_REFERENCE = """#include <iostream>

int main() {
    long long a, b;
    std::cin >> a >> b;
    std::cout << a + b << '\\n';
}
"""

BATCH_WRONG = """#include <iostream>

int main() {
    long long a, b;
    std::cin >> a >> b;
    if (a < 0) a = -a;  // bug: drops the sign of a
    std::cout << a + b << '\\n';
}
"""

BATCH_GENERATOR = """// Usage: generator SEED MAX
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <string>

#include "kabosu_random.hpp"

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    kabosu::random::Rng rng(kabosu::random::parse_seed(argv[1]));
    const std::int64_t max = std::stoll(argv[2]);
    std::cout << rng.uniform_i64(-max, max) << ' ' << rng.uniform_i64(-max, max) << '\\n';
}
"""

BATCH_VALIDATOR = """#include "testlib.h"

int main(int argc, char** argv) {
    registerValidation(argc, argv);
    inf.readLong(-1000000000LL, 1000000000LL, "a");
    inf.readSpace();
    inf.readLong(-1000000000LL, 1000000000LL, "b");
    inf.readEoln();
    inf.readEof();
}
"""

# --------------------------------------------------------------------------
# checker: output x y >= 0 with x + y = N (testlib checker)
# --------------------------------------------------------------------------

CHECKER_REFERENCE = """#include <iostream>

int main() {
    long long n;
    std::cin >> n;
    std::cout << 0 << ' ' << n << '\\n';
}
"""

CHECKER_WRONG = """#include <iostream>

int main() {
    long long n;
    std::cin >> n;
    std::cout << 1 << ' ' << n << '\\n';
}
"""

CHECKER_GENERATOR = """// Usage: generator SEED
#include <iostream>

#include "kabosu_random.hpp"

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    kabosu::random::Rng rng(kabosu::random::parse_seed(argv[1]));
    std::cout << rng.uniform_i64(0, 1000000000000000000LL) << '\\n';
}
"""

CHECKER_VALIDATOR = """#include "testlib.h"

int main(int argc, char** argv) {
    registerValidation(argc, argv);
    inf.readLong(0LL, 1000000000000000000LL, "N");
    inf.readEoln();
    inf.readEof();
}
"""

CHECKER_CHECKER = """#include "testlib.h"

int main(int argc, char** argv) {
    registerTestlibCmd(argc, argv);
    long long n = inf.readLong();
    long long x = ouf.readLong(0LL, n, "x");
    long long y = ouf.readLong(0LL, n, "y");
    if (x + y != n) quitf(_wa, "x + y = %lld, expected %lld", x + y, n);
    quitf(_ok, "ok");
}
"""

# --------------------------------------------------------------------------
# interactive: guess the number (testlib interactor)
# --------------------------------------------------------------------------

INTERACTIVE_REFERENCE = """#include <iostream>
#include <string>

int main() {
    long long lo = 1, hi = 1000000000;
    while (lo <= hi) {
        long long mid = (lo + hi) / 2;
        std::cout << "? " << mid << std::endl;
        std::string r;
        if (!(std::cin >> r)) return 0;
        if (r == "=") { std::cout << "! " << mid << std::endl; return 0; }
        if (r == "<") hi = mid - 1; else lo = mid + 1;
    }
}
"""

INTERACTIVE_WRONG = """#include <iostream>
#include <string>

int main() {
    for (long long g = 1;; ++g) {  // linear search: too many queries
        std::cout << "? " << g << std::endl;
        std::string r;
        if (!(std::cin >> r)) return 0;
        if (r == "=") { std::cout << "! " << g << std::endl; return 0; }
    }
}
"""

INTERACTIVE_INTERACTOR = """#include "testlib.h"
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
"""

INTERACTIVE_GENERATOR = """// Usage: generator SEED
#include <iostream>

#include "kabosu_random.hpp"

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    kabosu::random::Rng rng(kabosu::random::parse_seed(argv[1]));
    std::cout << rng.uniform_i64(1, 1000000000) << '\\n';
}
"""

INTERACTIVE_VALIDATOR = """#include "testlib.h"

int main(int argc, char** argv) {
    registerValidation(argc, argv);
    inf.readLong(1LL, 1000000000LL, "secret");
    inf.readEoln();
    inf.readEof();
}
"""

# --------------------------------------------------------------------------
# multi-pass (DOMjudge validator ABI): encode in pass 1, decode in pass 2
# --------------------------------------------------------------------------

MULTIPASS_REFERENCE = """#include <iostream>
#include <string>

// Pass 1 input: "encode X". Pass 2 input: "decode CODE".
int main() {
    std::string kind, value;
    std::cin >> kind >> value;
    if (kind == "encode") {
        unsigned long long x = std::stoull(value);
        std::string code;
        do { code += char('a' + x % 26); x /= 26; } while (x > 0);
        std::cout << code << '\\n';
    } else {
        unsigned long long x = 0;
        for (auto it = value.rbegin(); it != value.rend(); ++it) x = x * 26 + (*it - 'a');
        std::cout << x << '\\n';
    }
}
"""

MULTIPASS_WRONG = """#include <iostream>
#include <string>

int main() {
    std::string kind, value;
    std::cin >> kind >> value;
    if (kind == "encode") std::cout << "abc" << '\\n';
    else std::cout << 0 << '\\n';
}
"""

MULTIPASS_MANAGER = """// DOMjudge output validator (multi-pass).
// argv: INPUT ANSWER FEEDBACK_DIR; stdin: team output. Exit 42 = AC, 43 = WA.
#include <fstream>
#include <iostream>
#include <string>

static int accept() { return 42; }
static int reject(const std::string& dir, const std::string& msg) {
    std::ofstream(dir + "/judgemessage.txt", std::ios::app) << msg << '\\n';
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
        std::ofstream(dir + "/secret.txt") << value << '\\n';
        std::ofstream(dir + "/nextpass.in") << "decode " << out << '\\n';
        return accept();
    }
    std::ifstream saved(dir + "/secret.txt");
    std::string secret;
    saved >> secret;
    if (out != secret) return reject(dir, "decoded " + out + ", expected " + secret);
    return accept();
}
"""

MULTIPASS_GENERATOR = """// Usage: generator SEED
#include <iostream>

#include "kabosu_random.hpp"

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    kabosu::random::Rng rng(kabosu::random::parse_seed(argv[1]));
    std::cout << "encode " << rng.uniform_u64(0, 1000000000000000000ULL) << '\\n';
}
"""

MULTIPASS_VALIDATOR = """#include "testlib.h"

int main(int argc, char** argv) {
    registerValidation(argc, argv);
    inf.readToken("encode");
    inf.readSpace();
    inf.readLong(0LL, 1000000000000000000LL, "x");
    inf.readEoln();
    inf.readEof();
}
"""

# --------------------------------------------------------------------------
# multi-process (yukicoder communication): two copies + manager on FD 0/1/3/4
# --------------------------------------------------------------------------

MULTIPROCESS_REFERENCE = """#include <algorithm>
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
"""

MULTIPROCESS_WRONG = """#include <iostream>
#include <string>

int main() {
    int role;
    std::string s;
    std::cin >> role >> s;
    std::cout << (role == 1 ? s : s + "x") << std::endl;
}
"""

MULTIPROCESS_MANAGER = """// yukicoder-style communication manager.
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
    std::fprintf(w1, "1 %s\\n", secret.c_str());
    std::fflush(w1);
    char buf[1 << 16];
    if (std::fscanf(r1, "%65535s", buf) != 1) return 1;
    std::string code = buf;
    std::fprintf(w2, "2 %s\\n", code.c_str());
    std::fflush(w2);
    if (std::fscanf(r2, "%65535s", buf) != 1) return 1;
    return std::string(buf) == secret ? 0 : 1;
}
"""

MULTIPROCESS_GENERATOR = """// Usage: generator SEED
#include <iostream>
#include <string>

#include "kabosu_random.hpp"

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    kabosu::random::Rng rng(kabosu::random::parse_seed(argv[1]));
    const std::size_t n = static_cast<std::size_t>(rng.uniform_u64(1, 100));
    std::string s;
    for (std::size_t i = 0; i < n; ++i) s += char('a' + rng.uniform_below(26));
    std::cout << s << '\\n';
}
"""

MULTIPROCESS_VALIDATOR = """#include "testlib.h"

int main(int argc, char** argv) {
    registerValidation(argc, argv);
    inf.readToken("[a-z]{1,100}", "s");
    inf.readEoln();
    inf.readEof();
}
"""

# --------------------------------------------------------------------------
# run-twice (kabosu-run-twice-v1)
# --------------------------------------------------------------------------

RUNTWICE_REFERENCE = MULTIPASS_REFERENCE.replace("Pass 1", "Run 1").replace("Pass 2", "Run 2")

RUNTWICE_WRONG = MULTIPASS_WRONG

RUNTWICE_TRANSFORMER = """// kabosu-run-twice-v1 transformer.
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
    std::ofstream(argv[3]) << "decode " << code << '\\n';
    return 0;
}
"""

RUNTWICE_GENERATOR = MULTIPASS_GENERATOR
RUNTWICE_VALIDATOR = MULTIPASS_VALIDATOR

# The final checker reads the number from the original input.
RUNTWICE_CHECKER = """#include "testlib.h"

int main(int argc, char** argv) {
    registerTestlibCmd(argc, argv);
    inf.readToken();
    long long x = inf.readLong();
    long long got = ouf.readLong();
    if (got != x) quitf(_wa, "got %lld, expected %lld", got, x);
    quitf(_ok, "ok");
}
"""
