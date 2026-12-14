// Minimal check macro shared by the C++ test programs in tests/random.
#ifndef KABOSU_TEST_CHECK_HPP
#define KABOSU_TEST_CHECK_HPP

#include <cstdio>

static int g_failures = 0;

#define CHECK(cond)                                                              \
    do {                                                                         \
        if (!(cond)) {                                                           \
            std::fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, \
                         #cond);                                                 \
            if (++g_failures > 50) return 1;                                     \
        }                                                                        \
    } while (0)

#endif
