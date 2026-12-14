// Exhaustive checks of the width-generic range mapping in
// kabosu::random::detail at reduced widths (8-bit fully, 16-bit for a set of
// boundary and pseudo-random widths). Every raw value of the reduced width is
// fed through the mapping exactly once; the accepted values must hit every
// result equally often and the number of rejected raw values must be
// 2^w mod width.

#include <cstdint>
#include <cstdio>
#include <limits>
#include <type_traits>
#include <vector>

#include "check.hpp"
#include "kabosu_random.hpp"

namespace d = kabosu::random::detail;

// Returns `first` on the first call. A second call means `first` was
// rejected; it then returns the maximum value, which is always accepted
// (threshold = 2^w mod n < n <= 2^w), and records the rejection.
template <class UInt>
struct OneShot {
    UInt first;
    int calls = 0;
    UInt operator()() {
        ++calls;
        return calls == 1 ? first : std::numeric_limits<UInt>::max();
    }
    bool rejected() const { return calls > 1; }
};

// uniform_below_w over every raw value for width n.
template <class UInt>
bool check_below(std::uint32_t n) {
    const std::uint32_t space = std::uint32_t(std::numeric_limits<UInt>::max()) + 1;
    std::vector<std::uint32_t> count(n, 0);
    std::uint32_t rejected = 0;
    for (std::uint32_t x = 0; x < space; ++x) {
        OneShot<UInt> src{static_cast<UInt>(x)};
        const UInt r = d::uniform_below_w<UInt>(src, static_cast<UInt>(n));
        if (src.rejected()) { ++rejected; continue; }
        if (r >= n || r != x % n) return false;
        ++count[r];
    }
    if (rejected != space % n) return false;
    for (std::uint32_t c : count)
        if (c != (space - rejected) / n) return false;
    return true;
}

// uniform_closed_w over every raw value for [lo, hi].
template <class UInt>
bool check_closed(std::uint32_t lo, std::uint32_t hi) {
    const std::uint32_t space = std::uint32_t(std::numeric_limits<UInt>::max()) + 1;
    const std::uint32_t width = hi - lo + 1;
    std::vector<std::uint32_t> count(width, 0);
    std::uint32_t rejected = 0;
    for (std::uint32_t x = 0; x < space; ++x) {
        OneShot<UInt> src{static_cast<UInt>(x)};
        const UInt r = d::uniform_closed_w<UInt>(src, static_cast<UInt>(lo), static_cast<UInt>(hi));
        if (src.rejected()) { ++rejected; continue; }
        if (r < lo || r > hi) return false;
        if (width == space && r != x) return false;  // full width returns the raw value
        ++count[r - lo];
    }
    if (rejected != space % width) return false;
    for (std::uint32_t c : count)
        if (c != (space - rejected) / width) return false;
    return true;
}

// uniform_closed_signed_w over every raw value for signed [lo, hi].
template <class SInt>
bool check_signed(int lo, int hi) {
    using UInt = typename std::make_unsigned<SInt>::type;
    const std::uint32_t space = std::uint32_t(std::numeric_limits<UInt>::max()) + 1;
    const std::uint32_t width = static_cast<std::uint32_t>(hi - lo + 1);
    std::vector<std::uint32_t> count(width, 0);
    std::uint32_t rejected = 0;
    for (std::uint32_t x = 0; x < space; ++x) {
        OneShot<UInt> src{static_cast<UInt>(x)};
        const SInt r = d::uniform_closed_signed_w<SInt>(src, static_cast<SInt>(lo), static_cast<SInt>(hi));
        if (src.rejected()) { ++rejected; continue; }
        if (r < lo || r > hi) return false;
        ++count[static_cast<std::uint32_t>(r - lo)];
    }
    if (rejected != space % width) return false;
    for (std::uint32_t c : count)
        if (c != (space - rejected) / width) return false;
    return true;
}

// The ordered map must be a strictly increasing bijection.
template <class SInt>
bool check_ordered_map() {
    using UInt = typename std::make_unsigned<SInt>::type;
    long expected = 0;
    for (long v = std::numeric_limits<SInt>::min(); v <= std::numeric_limits<SInt>::max(); ++v) {
        const UInt u = d::to_ordered(static_cast<SInt>(v));
        if (long(u) != expected++) return false;
        if (d::from_ordered<SInt>(u) != v) return false;
    }
    return true;
}

int main() {
    // ---- 8-bit: everything.
    CHECK(check_ordered_map<std::int8_t>());
    for (std::uint32_t n = 1; n <= 255; ++n) CHECK(check_below<std::uint8_t>(n));
    for (std::uint32_t lo = 0; lo <= 255; ++lo)
        for (std::uint32_t hi = lo; hi <= 255; ++hi) CHECK(check_closed<std::uint8_t>(lo, hi));
    for (int lo = -128; lo <= 127; ++lo)
        for (int hi = lo; hi <= 127; ++hi) CHECK(check_signed<std::int8_t>(lo, hi));
    std::printf("8-bit ok\n");

    // ---- 16-bit: boundary widths plus pseudo-random widths.
    CHECK(check_ordered_map<std::int16_t>());
    std::vector<std::uint32_t> widths = {1, 2, 3, 32767, 32768, 32769, 65534, 65535};
    for (int k = 2; k <= 15; ++k) {
        widths.push_back((1u << k) - 1);
        widths.push_back(1u << k);
        widths.push_back((1u << k) + 1);
    }
    std::uint32_t lcg = 12345;
    for (int i = 0; i < 48; ++i) {
        lcg = lcg * 1103515245u + 12345u;
        widths.push_back(1 + (lcg >> 8) % 65535);
    }
    for (std::uint32_t n : widths) CHECK(check_below<std::uint16_t>(n));
    // Closed ranges: [0, n-1] for each width, a shifted copy, and full width.
    for (std::uint32_t n : widths) {
        CHECK(check_closed<std::uint16_t>(0, n - 1));
        CHECK(check_closed<std::uint16_t>(65536 - n, 65535));
    }
    CHECK(check_closed<std::uint16_t>(0, 65535));
    const int S_MIN = -32768, S_MAX = 32767;
    const int signed_ranges[][2] = {{S_MIN, S_MAX}, {S_MIN, S_MIN}, {S_MAX, S_MAX}, {S_MIN, S_MIN + 1},
                                    {S_MAX - 1, S_MAX}, {-1, 0}, {-1, 1}, {0, 0}, {S_MIN, -1},
                                    {0, S_MAX}, {S_MIN, 0}, {-1, S_MAX}, {S_MIN + 1, S_MAX},
                                    {S_MIN, S_MAX - 1}, {-12345, 23456}, {-3, 16384}};
    for (auto& p : signed_ranges) CHECK(check_signed<std::int16_t>(p[0], p[1]));
    std::printf("16-bit ok (%zu widths)\n", widths.size());

    if (g_failures) return 1;
    std::printf("ok\n");
    return 0;
}
