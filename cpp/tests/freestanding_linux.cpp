//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// A freestanding build on Linux (NBENCH_FREESTANDING, -ffreestanding,
// linked -nostdlib -static): no C library at all, and no hooks. The harness
// makes its system calls itself, counts with perf_event_open, and writes and
// reads the clock by system calls; the program gives only what any program
// without the C library gives: the start (_start: argc and argv, the static
// objects' constructors of .init_array, which register the cases, main,
// exit_group) and memcpy, memmove, memset and memcmp, which GCC and Clang
// call. x86_64 and aarch64. Its cases are those of cpp/tests/protocol.cpp
// that cpp/tests/harness_check.py --counters runs, and one that counts.
#include <nbench/bench.hpp>

#include <stddef.h>
#include <stdint.h>

// Loops that the compiler would make a call of the function they are in:
// the empty asm in each is a side effect of every iteration.
extern "C" void *memcpy(void *to, const void *from, size_t n) {
  auto *d = static_cast<unsigned char *>(to);
  const auto *s = static_cast<const unsigned char *>(from);
  for (size_t i = 0; i < n; ++i) {
    d[i] = s[i];
    asm volatile("" ::: "memory");
  }
  return to;
}

extern "C" void *memmove(void *to, const void *from, size_t n) {
  auto *d = static_cast<unsigned char *>(to);
  const auto *s = static_cast<const unsigned char *>(from);
  if (d < s) {
    return memcpy(to, from, n);
  }
  for (size_t i = n; i > 0; --i) {
    d[i - 1] = s[i - 1];
    asm volatile("" ::: "memory");
  }
  return to;
}

extern "C" void *memset(void *to, int c, size_t n) {
  auto *d = static_cast<unsigned char *>(to);
  for (size_t i = 0; i < n; ++i) {
    d[i] = static_cast<unsigned char>(c);
    asm volatile("" ::: "memory");
  }
  return to;
}

extern "C" int memcmp(const void *a, const void *b, size_t n) {
  const auto *x = static_cast<const unsigned char *>(a);
  const auto *y = static_cast<const unsigned char *>(b);
  for (size_t i = 0; i < n; ++i) {
    if (x[i] != y[i]) {
      return x[i] < y[i] ? -1 : 1;
    }
  }
  return 0;
}

extern "C" int main(int argc, char **argv);

typedef void (*Constructor)(void);
extern "C" Constructor __init_array_start[], __init_array_end[];

// From _start, the stack as the kernel left it: argc, then argv. Runs the
// constructors, main, and exits with what it returns.
extern "C" [[noreturn]] void nbench_start(long *stack) {
  const int argc = static_cast<int>(stack[0]);
  char **argv = reinterpret_cast<char **>(stack + 1);
  for (Constructor *c = __init_array_start; c != __init_array_end; ++c) {
    (*c)();
  }
  const int status = main(argc, argv);
  for (;;) {
    nbench::platform::system_call(__NR_exit_group, status);
  }
}

// The stack pointer, aligned to 16 bytes, to nbench_start, the frame
// pointer and return address zero: the outermost frame.
#if defined(__x86_64__)
asm(".text\n"
    ".globl _start\n"
    ".type _start, @function\n"
    "_start:\n"
    "  xor %ebp, %ebp\n"
    "  mov %rsp, %rdi\n"
    "  and $-16, %rsp\n"
    "  call nbench_start\n"
    "  hlt\n");
#elif defined(__aarch64__)
asm(".text\n"
    ".globl _start\n"
    ".type _start, %function\n"
    "_start:\n"
    "  mov x29, #0\n"
    "  mov x30, #0\n"
    "  mov x0, sp\n"
    "  and x1, x0, #-16\n"
    "  mov sp, x1\n"
    "  bl nbench_start\n"
    "  brk #0\n");
#else
#error "cpp/tests/freestanding_linux.cpp starts on x86_64 and aarch64"
#endif

static uint64_t mix(uint64_t x) {
  x ^= x >> 33;
  x *= 0xff51afd7ed558ccdull;
  x ^= x >> 33;
  return x;
}

static void hash(nbench::State &s) {
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    x = mix(x);
    nbench::keep(x);
  }
}
NBENCH(hash, "counters/alone");

static void count_clash(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.add("cycles", 7);
}
NBENCH(count_clash, "clash/count", nbench::iterations{10});

static void counter_names(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.counter("named", nbench::Counters::size());
  s.counter("cycles_at", nbench::Counters::index("cycles"));
  s.counter("absent_at", nbench::Counters::index("absent"));
}
NBENCH(counter_names, "counters/names", nbench::iterations{1});

// Pages touched afresh each iteration: minor faults, and resident memory.
static char pages[64 * 4096];
static void touch(nbench::State &s) {
  size_t at = 0;
  for ([[maybe_unused]] auto _ : s) {
    pages[at] = 1;
    nbench::keep(pages[at]);
    at = (at + 4096) % sizeof pages;
  }
}
NBENCH(touch, "touch", nbench::iterations{64});

NBENCH_MAIN();
