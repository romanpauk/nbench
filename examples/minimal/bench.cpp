// A small nbench program: a loop, cases with arguments and threads, a
// latency histogram, a count of its own, and a context line.
#include <nbench/bench.hpp>

#include <stdint.h>

static uint64_t mix(uint64_t x) {
  x ^= x >> 33;
  x *= 0xff51afd7ed558ccdull;
  x ^= x >> 33;
  return x;
}

static void hash(nbench::State &s) {
  uint64_t x = 1;
  for (auto _ : s) {
    x = mix(x);
    nbench::keep(x);
  }
}
NBENCH(hash, "hash");

// Sums a block of `size` words; operations are words.
static void sum(nbench::State &s) {
  static uint64_t words[1 << 16];
  const uint64_t size = s.arg(0);
  for (uint64_t i = 0; i < size; ++i) {
    words[i] = i;
  }
  uint64_t total = 0;
  for (auto _ : s) {
    for (uint64_t i = 0; i < size; ++i) {
      total += words[i];
    }
    nbench::keep(total);
  }
  s.operations(size);
  s.add("words_read", static_cast<int64_t>(s.iterations() * size));
}
NBENCH(sum, "sum", nbench::args{{64}, {4096}, {65536}});

// Every thread hashes on its own; time is wall time over all threads'
// operations, so it falls as threads are added.
static void parallel(nbench::State &s) {
  uint64_t x = static_cast<uint64_t>(s.thread_index()) + 1;
  for (auto _ : s) {
    x = mix(x);
    nbench::keep(x);
  }
}
NBENCH(parallel, "parallel", nbench::threads{1, 2, 4});

// Each call timed on its own with the tick counter.
static void latency(nbench::State &s) {
  nbench::Histogram calls;
  uint64_t x = 1;
  while (s.keep_running()) {
    const uint64_t t0 = nbench::ticks();
    x = mix(x);
    nbench::keep(x);
    calls.add(nbench::ticks() - t0);
  }
  calls.report(s, "mix", nbench::ticks_per_ns());
}
NBENCH(latency, "latency", nbench::iterations{200000});

NBENCH_CONTEXT(+[](nbench::Context &c) { return c.put("example", "minimal"); });

NBENCH_MAIN();
