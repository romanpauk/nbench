//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// The consumer's benchmark, of nbench::nbench.
#include <nbench/bench.hpp>

static void hash(nbench::State &s) {
  unsigned long long x = 1;
  for ([[maybe_unused]] auto _ : s) {
    x ^= x >> 33;
    x *= 0xff51afd7ed558ccdull;
    nbench::keep(x);
  }
}
NBENCH(hash, "hash");
NBENCH_MAIN();
