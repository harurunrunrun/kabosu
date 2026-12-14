// kabosu_random.hpp - reproducible random numbers for test data generators.
//
// Algorithm identifier: kabosu-rng-v1
//
// The whole output sequence is part of the versioned contract: engine,
// seeding, integer range mapping, floating point mapping and shuffle order.
// For the same algorithm version, seed and sequence of API calls, every
// conforming C++17 (or later) compiler produces the same values.
//
// Engine: std::mt19937_64, whose output sequence is fixed by the C++
// standard ([rand.predef]). Nothing here uses std::uniform_*_distribution or
// std::shuffle, whose outputs are implementation-specific.
//
// Not for cryptographic use.
//
// License: MIT (same as kabosu).

#ifndef KABOSU_RANDOM_HPP
#define KABOSU_RANDOM_HPP

#include <cstddef>
#include <cstdint>
#include <iterator>
#include <limits>
#include <random>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <utility>

namespace kabosu {
namespace random {

inline const char* algorithm_version() { return "kabosu-rng-v1"; }

// Width-generic range mapping. The public 64-bit API below is these templates
// instantiated with std::uint64_t / std::int64_t; tests instantiate them with
// 8- and 16-bit types to check the mapping exhaustively. `next` is any
// callable returning one uniformly distributed raw value of type UInt.
namespace detail {

// Uniform value in [0, n), n > 0, by rejection: raw values below
// threshold = 2^w mod n are rejected so the number of accepted raw values
// is a multiple of n.
template <class UInt, class Next>
UInt uniform_below_w(Next& next, UInt n) {
    static_assert(std::is_unsigned<UInt>::value, "UInt must be unsigned");
    if (n == 0) throw std::invalid_argument("kabosu::random::uniform_below: n must be > 0");
    // Casts undo integer promotion for types narrower than int.
    const UInt threshold = static_cast<UInt>(static_cast<UInt>(UInt(0) - n) % n);
    for (;;) {
        const UInt x = static_cast<UInt>(next());
        if (x >= threshold) return static_cast<UInt>(x % n);
    }
}

// Uniform value in [lo, hi], both inclusive. The full range is a dedicated
// branch returning one raw value, because its width 2^w does not fit in UInt.
template <class UInt, class Next>
UInt uniform_closed_w(Next& next, UInt lo, UInt hi) {
    static_assert(std::is_unsigned<UInt>::value, "UInt must be unsigned");
    if (lo > hi) throw std::invalid_argument("kabosu::random::uniform: lo > hi");
    if (lo == 0 && hi == std::numeric_limits<UInt>::max()) return static_cast<UInt>(next());
    return static_cast<UInt>(lo + uniform_below_w<UInt>(next, static_cast<UInt>(hi - lo + 1)));
}

// Order-preserving bijection between SInt and its unsigned counterpart:
// SInt min -> 0, SInt max -> UInt max. Uses no out-of-range conversions.
template <class SInt>
typename std::make_unsigned<SInt>::type to_ordered(SInt v) {
    using UInt = typename std::make_unsigned<SInt>::type;
    const UInt top = static_cast<UInt>(UInt(1) << (std::numeric_limits<UInt>::digits - 1));
    UInt u;
    if (v >= 0) u = static_cast<UInt>(v);
    else u = static_cast<UInt>(~static_cast<UInt>(-(v + 1)));
    return static_cast<UInt>(u ^ top);
}

template <class SInt>
SInt from_ordered(typename std::make_unsigned<SInt>::type u) {
    using UInt = typename std::make_unsigned<SInt>::type;
    const UInt top = static_cast<UInt>(UInt(1) << (std::numeric_limits<UInt>::digits - 1));
    u = static_cast<UInt>(u ^ top);
    if (u < top) return static_cast<SInt>(u);
    return static_cast<SInt>(-static_cast<SInt>(static_cast<UInt>(~u)) - 1);
}

// Uniform signed value in [lo, hi], both inclusive, computed on the ordered
// unsigned image so hi - lo + 1 is never evaluated in signed arithmetic.
template <class SInt, class Next>
SInt uniform_closed_signed_w(Next& next, SInt lo, SInt hi) {
    static_assert(std::is_signed<SInt>::value, "SInt must be signed");
    using UInt = typename std::make_unsigned<SInt>::type;
    if (lo > hi) throw std::invalid_argument("kabosu::random::uniform: lo > hi");
    return from_ordered<SInt>(uniform_closed_w<UInt>(next, to_ordered(lo), to_ordered(hi)));
}

}  // namespace detail

// Parse a seed written as exactly 16 hexadecimal digits (as stored in kabosu
// manifests). An optional "0x" prefix is accepted. Anything else throws.
inline std::uint64_t parse_seed(const std::string& text) {
    std::string s = text;
    if (s.size() >= 2 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) s = s.substr(2);
    if (s.size() != 16) throw std::invalid_argument("kabosu::random::parse_seed: need 16 hex digits");
    std::uint64_t v = 0;
    for (char c : s) {
        int d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else throw std::invalid_argument("kabosu::random::parse_seed: not hexadecimal");
        v = (v << 4) | static_cast<std::uint64_t>(d);
    }
    return v;
}

class Rng {
public:
    explicit Rng(std::uint64_t seed) : engine_(seed) {}

    // One raw 64-bit engine output.
    std::uint64_t next_u64() { return engine_(); }

    // Uniform integer in [0, n). Requires n > 0 (n == 0 throws; it is not a
    // "full width" request). Rejection keeps the accepted raw values a
    // multiple of n, so the range mapping adds no modulo bias.
    std::uint64_t uniform_below(std::uint64_t n) {
        if (n == 0) throw std::invalid_argument("kabosu::random::uniform_below: n must be > 0");
        return detail::uniform_below_w<std::uint64_t>(engine_, n);
    }

    // Uniform integer in [lo, hi] (both inclusive). lo > hi throws.
    std::uint64_t uniform_u64(std::uint64_t lo, std::uint64_t hi) {
        if (lo > hi) throw std::invalid_argument("kabosu::random::uniform_u64: lo > hi");
        return detail::uniform_closed_w<std::uint64_t>(engine_, lo, hi);
    }

    // Uniform integer in [lo, hi] (both inclusive). lo > hi throws.
    // Works on the order-preserving unsigned image of the range, so
    // hi - lo + 1 is never computed in signed arithmetic.
    std::int64_t uniform_i64(std::int64_t lo, std::int64_t hi) {
        if (lo > hi) throw std::invalid_argument("kabosu::random::uniform_i64: lo > hi");
        return detail::uniform_closed_signed_w<std::int64_t>(engine_, lo, hi);
    }

    // Uniform double in [0, 1) on the fixed 53-bit grid k * 2^-53.
    double real01() {
        return static_cast<double>(next_u64() >> 11) * (1.0 / 9007199254740992.0);
    }

    // Fisher-Yates shuffle: for i = n-1 down to 1, swap a[i] with
    // a[uniform_below(i + 1)]. Ranges of length 0 or 1 consume no values.
    template <class RandomIt>
    void shuffle(RandomIt first, RandomIt last) {
        using diff_t = typename std::iterator_traits<RandomIt>::difference_type;
        const diff_t n = last - first;
        for (diff_t i = n - 1; i > 0; --i) {
            const diff_t j = static_cast<diff_t>(uniform_below(static_cast<std::uint64_t>(i) + 1));
            using std::swap;
            swap(first[i], first[j]);
        }
    }

private:
    std::mt19937_64 engine_;
};

}  // namespace random
}  // namespace kabosu

#endif  // KABOSU_RANDOM_HPP
