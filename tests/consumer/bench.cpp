// The consumer's benchmark, of nbench::nbench.
#include <nbench/bench.hpp>

static void hash(nbench::State &s) {
  unsigned long long x = 1;
  for (auto _ : s) {
    x ^= x >> 33;
    x *= 0xff51afd7ed558ccdull;
    nbench::keep(x);
  }
}
NBENCH(hash, "hash");
NBENCH_MAIN();
