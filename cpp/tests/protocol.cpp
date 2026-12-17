//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// Cases at the protocol's edges, which python/tests/test_limits.py and
// cpp/tests/harness_check.py run: a line longer than Line's buffer, keys a case
// may not take, values of every size, loops left early, pauses, counters
// shared, not opened or as --counter sets them, the CPUs the process runs
// on, a run that outlives its timeout, a count that follows where the stack
// is, and the cases python/tests/test_listing.py lists.
#include <nbench/bench.hpp>

#include <stdint.h>
#if defined(_WIN32)
// after the harness's own declarations, which agree with it
#include <windows.h>
#else
#include <sched.h>
#endif

static uint64_t mix(uint64_t x) {
  x ^= x >> 33;
  x *= 0xff51afd7ed558ccdull;
  x ^= x >> 33;
  return x;
}

// A value whose key is longer than a line's buffer.
static char long_key[6000];
static void long_line(nbench::State &s) {
  for (size_t i = 0; i + 1 < sizeof long_key; ++i) {
    long_key[i] = static_cast<char>('a' + i % 26);
  }
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    x = mix(x);
    nbench::keep(x);
  }
  s.counter(long_key, 1.5);
}
NBENCH(long_line, "long_line", nbench::iterations{10});

static void count_clash(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.add("cycles", 7);
}
NBENCH(count_clash, "clash/count", nbench::iterations{10});

static void value_clash(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.counter("rss_kb", 1.0);
}
NBENCH(value_clash, "clash/value", nbench::iterations{10});

static void both_clash(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.add("bytes", 1);
  s.counter("bytes", 1.0);
}
NBENCH(both_clash, "clash/both", nbench::iterations{10});

static void values(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.counter("tiny", 1e-7);
  s.counter("third", 1.0 / 3);
  s.counter("big", 1.5e20);
  s.counter("negative", -2.5);
  s.counter("whole", 2048);
  s.counter("zero", 0);
  s.counter("small", 0.00125);
}
NBENCH(values, "values", nbench::iterations{10});

// Each leaves its loop after 10 iterations: of fixed iterations, of one
// thread calibrating within its loop, of two threads, and in a while loop.
static void ten(nbench::State &s) {
  uint64_t x = 1, n = 0;
  for ([[maybe_unused]] auto _ : s) {
    x = mix(x);
    nbench::keep(x);
    if (++n == 10) {
      break;
    }
  }
  s.counter("seen", static_cast<double>(s.iterations()));
}
NBENCH(ten, "early/fixed", nbench::iterations{1000000});
NBENCH(ten, "early/calibrated");
NBENCH(ten, "early/fixed_threads", nbench::iterations{1000000},
       nbench::threads{2});

static void ten_while(nbench::State &s) {
  uint64_t x = 1, n = 0;
  while (s.keep_running()) {
    x = mix(x);
    nbench::keep(x);
    if (++n == 10) {
      break;
    }
  }
}
NBENCH(ten_while, "early/while", nbench::iterations{1000000});

// Pauses for each iteration: what a pause and resume cost.
static void pause_each(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
    s.pause();
    s.resume();
  }
}
NBENCH(pause_each, "pause/each", nbench::iterations{2000});

// Paused most of its time, so that its wall time ends it.
static void pause_most(nbench::State &s) {
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    s.pause();
    for (int i = 0; i < 2000; ++i) {
      x = mix(x);
      nbench::keep(x);
    }
    s.resume();
  }
}
NBENCH(pause_most, "pause/most");

static void hash(nbench::State &s) {
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    x = mix(x);
    nbench::keep(x);
  }
}
NBENCH(hash, "counters/alone");
// Each thread opens its counters: under a low limit of open files, some
// cannot.
NBENCH(hash, "counters/threads", nbench::threads{8});

// Holds the core's counters with two Counters of its own, so that the
// harness's share them with these: multiplexed, and scaled.
static void shared(nbench::State &s) {
  nbench::Counters a, b;
  hash(s);
}
NBENCH(shared, "counters/shared");

// A walk to the next line of 64 bytes from a buffer on the stack, a byte at a
// time, then over a line: its instructions follow where the buffer is in its
// line, so they stay the same only where main's frame is placed
// (nbench::entry), whatever the environment and the program's path hold.
static void align(nbench::State &s) {
  char line[192];
  for (char &c : line) {
    c = 1;
  }
  for ([[maybe_unused]] auto _ : s) {
    char *at = line;
    nbench::keep(at);
    uint64_t sum = 0;
    while (reinterpret_cast<uintptr_t>(at) % 64 != 0) {
      sum += static_cast<unsigned char>(*at++);
    }
    for (int i = 0; i < 64; ++i) {
      sum += static_cast<unsigned char>(at[i]);
    }
    nbench::keep(sum);
  }
}
NBENCH(align, "stack/align");

// The counters as the process has them (--counter): how many, and where
// cycles and an absent one are.
static void counter_names(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.counter("named", nbench::Counters::size());
  s.counter("cycles_at", nbench::Counters::index("cycles"));
  s.counter("absent_at", nbench::Counters::index("absent"));
}
NBENCH(counter_names, "counters/names", nbench::iterations{1});

// The CPUs the process may run on (--cpus): how many, and the first.
static void affinity(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
#if defined(_WIN32)
  DWORD_PTR mask = 0, system = 0;
  GetProcessAffinityMask(GetCurrentProcess(), &mask, &system);
  auto allowed = [&mask](int cpu) { return cpu < 64 && (mask >> cpu & 1); };
#else
  cpu_set_t set;
  sched_getaffinity(0, sizeof set, &set);
  auto allowed = [&set](int cpu) { return CPU_ISSET(cpu, &set); };
#endif
  double count = 0, first = -1;
  for (int cpu = 0; cpu < 1024; ++cpu) {
    if (allowed(cpu)) {
      first = first < 0 ? cpu : first;
      ++count;
    }
  }
  s.counter("cpus", count);
  s.counter("first_cpu", first);
}
NBENCH(affinity, "affinity", nbench::iterations{1});

// Of --list, which python/tests/test_listing.py lists: a template's cases of
// arguments and threads, and a name to escape.
template <class A, class B> static void sized(nbench::State &s) {
  uint64_t x = sizeof(A) + sizeof(B);
  for ([[maybe_unused]] auto _ : s) {
    x = mix(x);
    nbench::keep(x);
  }
}
NBENCH((sized<int, long>), "list/sized<int, long>", nbench::args{{1}, {2}},
       nbench::threads{1, 2});
NBENCH(hash, "list/\"quoted\"\\name");

// A minute in one iteration: a run that outlives its timeout.
static void sleep(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
    nbench::platform::sleep_ms(60000);
  }
}
NBENCH(sleep, "sleep", nbench::iterations{1});

NBENCH_MAIN();
