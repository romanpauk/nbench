// Cases whose counts follow where the stack starts, which the size of the
// process's environment and of its program's path moves (they are on the
// stack, above main's frame; address randomization off, nothing else
// moves it): environment.py measures them under environments of every
// size. Built twice: as it is (stack), and with main's frame moved to one
// place in a page whatever is above it (stack_placed, -DPLACED), which is
// what the harness could do.
#include <nbench/bench.hpp>

#include <stdint.h>
#include <string.h>

// A copy between two buffers on the stack: the C library's memcpy could follow
// the destination's alignment; glibc 2.4x's (unaligned vector loads and
// stores) runs the same instructions at any (measured: it does not move).
static void copy(nbench::State &s) {
  const auto size = s.arg(0);
  char from[8192], to[8192];
  memset(from, 1, sizeof from);
  for (auto _ : s) {
    nbench::keep(from);
    memcpy(to, from, size);
    nbench::keep(to);
  }
}
NBENCH(copy, "stack/copy", nbench::args{{1000}, {4000}});

// A walk to the next line of 64 bytes from a buffer on the stack, a byte at
// a time, then over a line: as code that aligns its work to cache lines (a
// copy's head, a table's slots) does, its instructions follow where the
// buffer is in its line.
static void align(nbench::State &s) {
  char line[192];
  memset(line, 0, sizeof line);
  for (auto _ : s) {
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

// A hash of a word in registers: nothing it does reads the stack's
// alignment.
static void mix(nbench::State &s) {
  uint64_t x = 1;
  for (auto _ : s) {
    x ^= x >> 33;
    x *= 0xff51afd7ed558ccdull;
    nbench::keep(x);
  }
}
NBENCH(mix, "registers/mix");

#if defined(PLACED)
// main's frame moved down to the same offset in a page whatever the
// environment and the program's path hold, then the harness's main called
// through a pointer (not inlined into this frame, whose locals stay above
// the room made).
int main(int argc, char **argv) {
  char here;
  const uintptr_t at = reinterpret_cast<uintptr_t>(&here);
  const uintptr_t room = (at - 0x100) % 4096;
  volatile char *made = static_cast<char *>(__builtin_alloca(room + 1));
  made[0] = 0;
  int (*volatile entry)(int, char **) = nbench::main;
  return entry(argc, argv);
}
#else
NBENCH_MAIN();
#endif
