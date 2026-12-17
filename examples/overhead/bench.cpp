//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// nbench's own overhead: cases whose work is nothing or one small operation,
// and the same loops without the harness when built with -DOVERHEAD_RAW.
// examples/overhead/overhead.py runs both builds and compares their counts of
// instructions per operation. Built with -nostdlib++ like the examples'.
#include <stdint.h>

#include <nbench/bench.hpp>

namespace {

constexpr uint64_t batch_operations = 64;

uint64_t mix(uint64_t x) {
  x ^= x >> 33;
  x *= 0xff51afd7ed558ccdull;
  x ^= x >> 33;
  return x;
}

#if defined(OVERHEAD_RAW)
bool same(const char *a, const char *b) {
  while (*a && *a == *b) {
    ++a;
    ++b;
  }
  return *a == *b;
}

bool number(const char *text, uint64_t &out) {
  if (*text == '\0') {
    return false;
  }
  out = 0;
  for (; *text; ++text) {
    if (*text < '0' || *text > '9') {
      return false;
    }
    out = out * 10 + static_cast<uint64_t>(*text - '0');
  }
  return true;
}
#endif

} // namespace

#if defined(OVERHEAD_RAW)
#if defined(NBENCH_FREESTANDING)
extern "C"
#endif
int main(int argc, char **argv) {
  if (argc != 3) {
    return 2;
  }
  const bool hash = same(argv[1], "overhead/hash");
  const bool batch = same(argv[1], "overhead/batch");
  uint64_t iterations = 0;
  if ((!hash && !batch) || !number(argv[2], iterations) || iterations == 0 ||
      (batch && iterations > UINT64_MAX / batch_operations)) {
    return 2;
  }
  const uint64_t operations =
      hash ? iterations : iterations * batch_operations;
  nbench::Counters counters;
  uint64_t x = 1;
  counters.start();
  if (hash) {
    for (uint64_t i = 0; i < iterations; ++i) {
      x = mix(x);
      nbench::keep(x);
    }
  } else {
    for (uint64_t i = 0; i < iterations; ++i) {
      for (uint64_t j = 0; j < batch_operations; ++j) {
        x = mix(x);
      }
      nbench::keep(x);
    }
  }
  const nbench::Counts counts = counters.stop();
  const int instructions = nbench::Counters::index("instructions");
  const int cycles = nbench::Counters::index("cycles");
  nbench::Line line;
  line.str("case", argv[1]);
  line.real("instructions_per_op",
            instructions >= 0 && counts.error[instructions] == 0 &&
                    counts.value[instructions] >= 0
                ? static_cast<double>(counts.value[instructions]) /
                      static_cast<double>(operations)
                : -1.0);
  line.real("cycles_per_op",
            cycles >= 0 && counts.error[cycles] == 0 &&
                    counts.value[cycles] >= 0
                ? static_cast<double>(counts.value[cycles]) /
                      static_cast<double>(operations)
                : -1.0);
  line.emit();
  return 0;
}
#else
static void empty(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
}
NBENCH(empty, "overhead/empty");

static void hash(nbench::State &s) {
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    x = mix(x);
    nbench::keep(x);
  }
}
NBENCH(hash, "overhead/hash");

static void batch(nbench::State &s) {
  s.operations(batch_operations);
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    for (uint64_t j = 0; j < batch_operations; ++j) {
      x = mix(x);
    }
    nbench::keep(x);
  }
}
NBENCH(batch, "overhead/batch");

NBENCH_MAIN();
#endif
