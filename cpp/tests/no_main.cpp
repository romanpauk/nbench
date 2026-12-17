//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// Cases without NBENCH_MAIN: nbench::main gives the program its main.
#include <nbench/bench.hpp>

#include <stdint.h>

static void hash(nbench::State &s) {
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    x ^= x >> 33;
    x *= 0xff51afd7ed558ccdull;
    nbench::keep(x);
  }
}
NBENCH(hash, "hash");
