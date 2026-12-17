//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// A freestanding build (NBENCH_FREESTANDING, -ffreestanding): the harness
// with no C library header, the program supplying the hooks platform.hpp
// names. Here they call the C library's clock_gettime and write, declared
// rather than included, and the C library gives memset and the start, so
// that the program runs where the tests run; a target without an operating
// system has its own. nbench_instret is left out: a weak hook may be. On
// Linux the harness counts with perf, by its own system calls, and
// nbench_cycles counts only without it (NBENCH_NO_PERF, as
// nbench_freestanding_hooks is built).
#include <nbench/bench.hpp>

#include <stdint.h>

namespace {
struct Time {
  long seconds, nanoseconds;
};
} // namespace

extern "C" int clock_gettime(int clock, Time *time);
extern "C" long write(int fd, const void *data, unsigned long size);

extern "C" uint64_t nbench_now_ns(void) {
  Time time{0, 0};
  clock_gettime(1, &time); // CLOCK_MONOTONIC
  return static_cast<uint64_t>(time.seconds) * 1000000000u +
         static_cast<uint64_t>(time.nanoseconds);
}

extern "C" long nbench_write(const void *data, unsigned long size) {
  return write(1, data, size);
}

extern "C" uint64_t nbench_cycles(void) { return nbench::platform::ticks(); }

static void hash(nbench::State &s) {
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    x ^= x >> 33;
    x *= 0xff51afd7ed558ccdull;
    nbench::keep(x);
  }
}
NBENCH(hash, "hash");

static void latency(nbench::State &s) {
  nbench::Histogram calls;
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    const uint64_t t0 = nbench::ticks();
    x = x * 3 + 1;
    nbench::keep(x);
    calls.add(nbench::ticks() - t0);
  }
  calls.report(s, "step", nbench::ticks_per_ns());
}
NBENCH(latency, "latency", nbench::iterations{1000});

NBENCH_MAIN();
