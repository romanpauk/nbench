//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// nbench platform layer: clocks, output, process statistics, threads and
// the CPUs the process runs on.
//
// Linux by default. With NBENCH_FREESTANDING (and -ffreestanding) nbench
// includes no C library header and calls nothing of it. One thread then.
// Where the compiler targets Linux on x86_64, aarch64 or riscv64
// (NBENCH_RAW_SYSCALLS) it makes the system calls itself, by their
// instruction, and includes the kernel's headers only (<asm/unistd.h>,
// <linux/perf_event.h>, <linux/errno.h>): it counts with perf_event_open as
// a hosted build does, --counter's events too, reads the clock
// (clock_gettime), writes (write, to 1 and 2), and has the thread's CPU time
// and minor faults (clock_gettime, getrusage), resident memory
// (/proc/self/status), --cpus (sched_setaffinity), sleep and yield, but no
// threads (clone would need a stack and TLS of the program's own). The
// program may supply
//   extern "C" uint64_t nbench_now_ns(void);
//   extern "C" long nbench_write(const void *data, unsigned long size);
// which are used where it does (nbench_write then takes errors too). Else,
// on bare metal, other systems or architectures, or with NBENCH_NO_SYSCALLS
// (bare metal built by a compiler that targets Linux), it must supply
// those, and may supply nbench_cycles() and nbench_instret() (counted as
// cycles and instructions); there are no threads, perf events, CPU time,
// faults, memory or --cpus then. The hooks count only where perf does not:
// there, and with NBENCH_NO_PERF. As of any freestanding program, GCC and
// Clang expect memcpy, memmove, memset and memcmp (they zero the harness's
// tables with memset), and the start code constructs the static objects
// (the cases) before main, which NBENCH_MAIN gives C linkage.
// cpp/tests/freestanding.cpp is such a program, with the hooks;
// cpp/tests/freestanding_linux.cpp one without, nor the C library.
//
// Windows (_WIN32: MinGW-w64's GCC or Clang) by Win32 alone, not winpthreads
// nor the C++ library, so either thread model of MinGW serves, and without
// <windows.h>: the few functions are declared here, with the types and
// attributes <windows.h> gives them, so that a program may include it before
// or after. It gives the clock (QueryPerformanceCounter), threads, the
// process's resident and peak memory (its working set), pinning to CPUs of
// one processor group, and of the counters cycles only: the time-stamp
// counter's ticks while the thread ran, in user and kernel mode
// (QueryThreadCycleTime), not the core's clock cycles in user mode that
// perf counts on Linux; a thread's CPU time is those ticks at the counter's
// rate. It counts no other event, and no minor faults: Windows counts a
// process's page faults, hard ones among them, not a thread's minor ones.
// Address randomization is the image's: link with -Wl,--disable-dynamicbase
// for what setarch -R gives on Linux.
//
// GCC and Clang only: the headers use asm volatile, __builtin_clzll,
// __builtin_ia32_rdtsc and __attribute__((weak)).
//
// Nothing here allocates, throws or uses RTTI.
#ifndef NBENCH_PLATFORM_HPP
#define NBENCH_PLATFORM_HPP

#include <stddef.h>
#include <stdint.h>

// NBENCH_RAW_SYSCALLS: Linux on x86_64 (not x32), aarch64 or riscv64, whose
// system calls platform::system_call makes by the instruction itself, with
// the numbers of <asm/unistd.h>, the kernel's header; not with
// NBENCH_NO_SYSCALLS, which a freestanding build for bare metal by a
// compiler that targets Linux defines.
#if defined(__linux__) && !defined(NBENCH_NO_SYSCALLS) &&                   \
    ((defined(__x86_64__) && !defined(__ILP32__)) || defined(__aarch64__) ||  \
     (defined(__riscv) && __riscv_xlen == 64))
#if defined(__has_include)
#if __has_include(<asm/unistd.h>)
#define NBENCH_RAW_SYSCALLS 1
#endif
#else
#define NBENCH_RAW_SYSCALLS 1
#endif
#endif
#if defined(NBENCH_RAW_SYSCALLS)
#include <asm/unistd.h>
#endif
// NBENCH_FREESTANDING_LINUX: freestanding, and those system calls in place of
// the C library's.
#if defined(NBENCH_FREESTANDING) && defined(NBENCH_RAW_SYSCALLS)
#define NBENCH_FREESTANDING_LINUX 1
#endif

// NBENCH_NO_PERF: no perf_event_open, so no counters on Linux (the build
// says why: "this build has no counter for it"); also where the system has
// no <linux/perf_event.h>. NBENCH_PERF: Linux, perf_event_open, hosted or
// freestanding with system calls of its own (NBENCH_RAW_SYSCALLS), which
// makes those of perf by them and includes the kernel's headers alone; a
// hosted build makes them by them too where it can, else by the C library.
#if defined(__has_include)
#if !__has_include(<linux/perf_event.h>) && !defined(NBENCH_NO_PERF)
#define NBENCH_NO_PERF 1
#endif
#endif
#if defined(__linux__) && !defined(NBENCH_NO_PERF) &&                        \
    (!defined(NBENCH_FREESTANDING) || defined(NBENCH_RAW_SYSCALLS))
#define NBENCH_PERF 1
#endif

// The forms of the harness. Header-only by default: the headers define
// everything, the definitions of what they declare in detail/*_impl.hpp,
// which each includes at its end. With NBENCH_LINKED, a library the program
// links defines those, once (cpp/src/nbench.cpp: static, or shared with
// NBENCH_SHARED). Either way the headers define what runs from a read of a
// case's counters to the next (State, Policy, Counters::start and stop,
// now_ns), so that its counts are those of every form. NBENCH_API marks
// what they declare only, exported from a shared library; NBENCH_OUTLINE
// its definitions, inline in a header-only build but called as the
// library's are, so that the code around a call is the same of every form
// too; NBENCH_IMPL what only the definitions call, and their variables,
// inline in a header-only build.
//
// NBENCH_NOINLINE: a function called as if the compiler did not see it (GCC's
// noipa: neither inlined nor specialized); NBENCH_ALWAYS_INLINE: one always
// inlined. So the code of a case's loop does not follow how much else its
// unit holds, which a compiler's inlining weighs: the loop's own check
// (State::more) is always inlined into the case, its two ends and what
// reads the counters never.
#if defined(__clang__)
#define NBENCH_NOINLINE __attribute__((noinline))
#else
#define NBENCH_NOINLINE __attribute__((noipa))
#endif
#define NBENCH_ALWAYS_INLINE __attribute__((always_inline))
#if !defined(NBENCH_LINKED)
#define NBENCH_API
#define NBENCH_OUTLINE NBENCH_NOINLINE inline
#define NBENCH_IMPL inline
#else
#if defined(NBENCH_SHARED) && defined(_WIN32) && defined(NBENCH_BUILDING)
#define NBENCH_API __declspec(dllexport)
#elif defined(NBENCH_SHARED) && defined(_WIN32)
#define NBENCH_API __declspec(dllimport)
#elif defined(NBENCH_SHARED)
#define NBENCH_API __attribute__((visibility("default")))
#else
#define NBENCH_API
#endif
#define NBENCH_OUTLINE
#define NBENCH_IMPL
#endif

// The version of the nbench protocol (bench.hpp) the harness speaks.
#define NBENCH_PROTOCOL 4

// Every name of the harness is in an inline namespace that says the protocol
// and what changes its layout or what it does: header-only or linked;
// hosted, freestanding, or freestanding by system calls of its own; perf or
// not (nbench::v4_linked_hosted_perf::State, which nbench::State names). A
// program compiled for one does not link with a library built for another.
#if defined(NBENCH_LINKED)
#define NBENCH_ABI_FORM linked
#else
#define NBENCH_ABI_FORM header
#endif
#if defined(NBENCH_FREESTANDING_LINUX)
#define NBENCH_ABI_HOST freestanding_linux
#elif defined(NBENCH_FREESTANDING)
#define NBENCH_ABI_HOST freestanding
#else
#define NBENCH_ABI_HOST hosted
#endif
#if defined(NBENCH_PERF)
#define NBENCH_ABI_COUNT perf
#else
#define NBENCH_ABI_COUNT noperf
#endif
#define NBENCH_ABI_JOIN2(p, f, h, c) v##p##_##f##_##h##_##c
#define NBENCH_ABI_JOIN(p, f, h, c) NBENCH_ABI_JOIN2(p, f, h, c)
#define NBENCH_ABI                                                             \
  NBENCH_ABI_JOIN(NBENCH_PROTOCOL, NBENCH_ABI_FORM, NBENCH_ABI_HOST,           \
                  NBENCH_ABI_COUNT)

#if defined(NBENCH_FREESTANDING_LINUX)
// The program's, where it has them; else the system calls.
extern "C" uint64_t nbench_now_ns(void) __attribute__((weak));
extern "C" long nbench_write(const void *data, unsigned long size)
    __attribute__((weak));
extern "C" uint64_t nbench_cycles(void) __attribute__((weak));
extern "C" uint64_t nbench_instret(void) __attribute__((weak));
#elif defined(NBENCH_FREESTANDING)
extern "C" uint64_t nbench_now_ns(void);
extern "C" long nbench_write(const void *data, unsigned long size);
extern "C" uint64_t nbench_cycles(void) __attribute__((weak));
extern "C" uint64_t nbench_instret(void) __attribute__((weak));
#elif defined(_WIN32)
#define NBENCH_WINDOWS 1
// The tags of <windows.h>'s types, which its declarations below take.
struct _OVERLAPPED;
struct _PROCESS_MEMORY_COUNTERS;
struct _SECURITY_ATTRIBUTES;
union _LARGE_INTEGER;
namespace nbench {
inline namespace NBENCH_ABI {
namespace platform {
namespace win {
// As <windows.h> declares them: HANDLE void *, DWORD unsigned long (32
// bits), BOOL int, SIZE_T and DWORD_PTR unsigned long long; kernel32's
// imported, and psapi.h's K32GetProcessMemoryInfo not marked so.
extern "C" {
__declspec(dllimport) int __stdcall QueryPerformanceCounter(_LARGE_INTEGER *);
__declspec(dllimport) int __stdcall QueryPerformanceFrequency(
    _LARGE_INTEGER *);
__declspec(dllimport) void *__stdcall GetStdHandle(unsigned long);
__declspec(dllimport) int __stdcall WriteFile(void *, const void *,
                                              unsigned long, unsigned long *,
                                              _OVERLAPPED *);
__declspec(dllimport) void *__stdcall GetCurrentProcess(void);
__declspec(dllimport) void *__stdcall GetCurrentThread(void);
__declspec(dllimport) int __stdcall QueryThreadCycleTime(void *,
                                                         unsigned long long *);
int __stdcall K32GetProcessMemoryInfo(void *, _PROCESS_MEMORY_COUNTERS *,
                                      unsigned long);
__declspec(dllimport) int __stdcall SwitchToThread(void);
__declspec(dllimport) void __stdcall Sleep(unsigned long);
__declspec(dllimport) void *__stdcall CreateThread(
    _SECURITY_ATTRIBUTES *, unsigned long long,
    unsigned long(__stdcall *)(void *), void *, unsigned long,
    unsigned long *);
__declspec(dllimport) unsigned long __stdcall WaitForSingleObject(
    void *, unsigned long);
__declspec(dllimport) int __stdcall CloseHandle(void *);
__declspec(dllimport) int __stdcall SetProcessAffinityMask(void *,
                                                           unsigned long long);
__declspec(dllimport) unsigned short __stdcall GetActiveProcessorGroupCount(
    void);
}
// PROCESS_MEMORY_COUNTERS.
struct MemoryCounters {
  unsigned long size, page_faults;
  unsigned long long peak_working_set, working_set, other[6];
};
// QueryPerformanceFrequency, found once (by each of threads that ask at
// once, all of which store the same): a plain variable, constant-initialized,
// read and written atomically. now_ns reads it, inline: a program and a DLL
// of the harness have one each, which agree.
inline int64_t frequency = 0;
} // namespace win
} // namespace platform
} // namespace NBENCH_ABI
} // namespace nbench
#else
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
#endif

namespace nbench {
inline namespace NBENCH_ABI {
namespace platform {

inline size_t length(const char *text) {
  size_t n = 0;
  while (text[n] != '\0') {
    ++n;
  }
  return n;
}

inline bool equal(const char *a, const char *b) {
  while (*a != '\0' && *a == *b) {
    ++a;
    ++b;
  }
  return *a == *b;
}

inline bool contains(const char *text, const char *part) {
  const size_t n = length(part);
  for (; *text != '\0'; ++text) {
    size_t i = 0;
    while (i < n && text[i] == part[i]) {
      ++i;
    }
    if (i == n) {
      return true;
    }
  }
  return n == 0;
}

// Decimal digits of text as a number; false when there are none, or others,
// or more than a uint64_t holds.
inline bool parse(const char *text, uint64_t &value) {
  value = 0;
  if (*text == '\0') {
    return false;
  }
  for (; *text != '\0'; ++text) {
    if (*text < '0' || *text > '9') {
      return false;
    }
    const auto digit = static_cast<uint64_t>(*text - '0');
    if (value > (~uint64_t{0} - digit) / 10) {
      return false;
    }
    value = value * 10 + digit;
  }
  return true;
}

#if defined(NBENCH_RAW_SYSCALLS)
// A system call by its instruction alone, no C library: its number and
// arguments, of up to three or of up to six (the form of three loads no
// more registers than it is given), pointers as longs. The kernel's
// result: -errno where it failed (-4095 to -1).
inline long system_call(long number, long a = 0, long b = 0, long c = 0) {
#if defined(__x86_64__)
  long result;
  asm volatile("syscall"
               : "=a"(result)
               : "0"(number), "D"(a), "S"(b), "d"(c)
               : "rcx", "r11", "memory");
  return result;
#elif defined(__aarch64__)
  register long x8 asm("x8") = number;
  register long x0 asm("x0") = a;
  register long x1 asm("x1") = b;
  register long x2 asm("x2") = c;
  asm volatile("svc 0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2) : "memory");
  return x0;
#else
  register long a7 asm("a7") = number;
  register long a0 asm("a0") = a;
  register long a1 asm("a1") = b;
  register long a2 asm("a2") = c;
  asm volatile("ecall" : "+r"(a0) : "r"(a7), "r"(a1), "r"(a2) : "memory");
  return a0;
#endif
}
inline long system_call(long number, long a, long b, long c, long d, long e = 0,
                        long f = 0) {
#if defined(__x86_64__)
  register long r10 asm("r10") = d;
  register long r8 asm("r8") = e;
  register long r9 asm("r9") = f;
  long result;
  asm volatile("syscall"
               : "=a"(result)
               : "0"(number), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9)
               : "rcx", "r11", "memory");
  return result;
#elif defined(__aarch64__)
  register long x8 asm("x8") = number;
  register long x0 asm("x0") = a;
  register long x1 asm("x1") = b;
  register long x2 asm("x2") = c;
  register long x3 asm("x3") = d;
  register long x4 asm("x4") = e;
  register long x5 asm("x5") = f;
  asm volatile("svc 0"
               : "+r"(x0)
               : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5)
               : "memory");
  return x0;
#else
  register long a7 asm("a7") = number;
  register long a0 asm("a0") = a;
  register long a1 asm("a1") = b;
  register long a2 asm("a2") = c;
  register long a3 asm("a3") = d;
  register long a4 asm("a4") = e;
  register long a5 asm("a5") = f;
  asm volatile("ecall"
               : "+r"(a0)
               : "r"(a7), "r"(a1), "r"(a2), "r"(a3), "r"(a4), "r"(a5)
               : "memory");
  return a0;
#endif
}
inline long address(const void *pointer) {
  return reinterpret_cast<long>(pointer);
}
#endif

#if defined(NBENCH_FREESTANDING_LINUX)
// The kernel's numbers (linux/time.h, linux/resource.h, asm-generic/fcntl.h
// of these architectures), its headers not included: their structs would
// clash with those of a C library the program includes. A timespec and a
// timeval are two longs, a rusage two timevals and fourteen longs.
namespace sys {
constexpr long clock_monotonic = 1, clock_thread_cputime = 3;
constexpr long rusage_thread = 1, minor_faults_at = 8;
constexpr long at_fdcwd = -100, read_only = 0, close_on_exec = 02000000;
// The clock's nanoseconds; -1 where it has none.
inline int64_t clock(long which) {
  long time[2] = {0, 0};
  if (system_call(__NR_clock_gettime, which, address(time)) != 0) {
    return -1;
  }
  return static_cast<int64_t>(time[0]) * 1000000000 +
         static_cast<int64_t>(time[1]);
}
} // namespace sys

// clock_gettime by its system call where the program has no nbench_now_ns:
// slower than the C library's, which reads the vDSO's clock without one, so
// that a case's time takes in the reads at its start and end, and each pause
// (State::restart), some 100 ns each; the counters, in user mode, count
// fewer instructions of them.
inline uint64_t now_ns() {
  if (nbench_now_ns) {
    return nbench_now_ns();
  }
  return static_cast<uint64_t>(sys::clock(sys::clock_monotonic));
}
#elif defined(NBENCH_FREESTANDING)
inline uint64_t now_ns() { return nbench_now_ns(); }
#elif defined(NBENCH_WINDOWS)
inline uint64_t now_ns() {
  int64_t count = 0, f = __atomic_load_n(&win::frequency, __ATOMIC_RELAXED);
  if (f == 0) {
    win::QueryPerformanceFrequency(reinterpret_cast<_LARGE_INTEGER *>(&f));
    __atomic_store_n(&win::frequency, f, __ATOMIC_RELAXED);
  }
  win::QueryPerformanceCounter(reinterpret_cast<_LARGE_INTEGER *>(&count));
  // in two parts, which do not overflow below 18 GHz
  const auto c = static_cast<uint64_t>(count), hz = static_cast<uint64_t>(f);
  return c / hz * 1000000000u + c % hz * 1000000000u / hz;
}
#else
inline uint64_t now_ns() {
  timespec ts{};
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return static_cast<uint64_t>(ts.tv_sec) * 1000000000u +
         static_cast<uint64_t>(ts.tv_nsec);
}
#endif

// To stdout and stderr: freestanding, the program's nbench_write, which
// takes both, where it has one (on Linux to 1 and 2 by the system call where
// it has none); on Windows bytes as they are, to a pipe, a file or a
// console.
NBENCH_API void write_all(const char *data, size_t size);
NBENCH_API void write_error(const char *data, size_t size);

// A cheap tick counter for timing single calls: the time-stamp counter, the
// virtual counter on Arm, else nanoseconds.
inline uint64_t ticks() {
#if defined(__x86_64__) || defined(__i386__)
  return __builtin_ia32_rdtsc();
#elif defined(__aarch64__)
  uint64_t value;
  asm volatile("mrs %0, cntvct_el0" : "=r"(value));
  return value;
#else
  return now_ns();
#endif
}

// Resident memory of the process now, in KiB; 0 where unknown.
NBENCH_API uint64_t rss_kb();

// The process's peak resident memory (VmHWM; on Windows the peak working
// set), in KiB. Unlike ru_maxrss it starts afresh at exec, so it leaves out
// the process that started this one.
NBENCH_API uint64_t peak_rss_kb();

// Minor faults of the calling thread so far; -1 where unknown (Windows
// counts a process's faults, not a thread's, and hard ones among them).
NBENCH_API int64_t minor_faults();

#if defined(NBENCH_WINDOWS)
// The time-stamp counter ticks the calling thread ran, in user and kernel
// mode.
inline uint64_t thread_cycles() {
  unsigned long long cycles = 0;
  win::QueryThreadCycleTime(win::GetCurrentThread(), &cycles);
  return cycles;
}
#endif

// CPU time of the calling thread so far, in nanoseconds; -1 where unknown.
// Beside wall time it tells a run the host took the CPU from.
NBENCH_API int64_t thread_cpu_ns();

inline void pause_briefly() {
#if defined(__x86_64__) || defined(__i386__)
  __builtin_ia32_pause();
#elif defined(__aarch64__)
  asm volatile("yield");
#endif
}

NBENCH_API void yield();

NBENCH_API void sleep_ms(unsigned ms);

// Threads: start(entry, argument) and join. None in freestanding builds.
struct Thread {
#if defined(NBENCH_WINDOWS)
  void *handle = nullptr;
  void *(*entry)(void *) = nullptr;
  void *argument = nullptr;
#elif !defined(NBENCH_FREESTANDING)
  pthread_t handle{};
#endif
  NBENCH_API bool start(void *(*function)(void *), void *with);
  NBENCH_API void join();
#if defined(NBENCH_WINDOWS)

private:
  static unsigned long __stdcall run(void *self);
#endif
};

// Each CPU of a list (N or N-M, by commas: 0-3,8) to take(cpu), which
// returns false to refuse it; false when the list is not one, or refused.
template <class Take> inline bool each_cpu(const char *list, Take take) {
  for (;;) {
    uint64_t low = 0, high = 0;
    auto number = [&list](uint64_t &value) {
      if (*list < '0' || *list > '9') {
        return false;
      }
      value = 0;
      while (*list >= '0' && *list <= '9' && value < 1000000) {
        value = value * 10 + static_cast<uint64_t>(*list++ - '0');
      }
      return value < 1000000;
    };
    if (!number(low)) {
      return false;
    }
    high = low;
    if (*list == '-' && (++list, !number(high) || high < low)) {
      return false;
    }
    for (uint64_t cpu = low; cpu <= high; ++cpu) {
      if (!take(cpu)) {
        return false;
      }
    }
    if (*list == '\0') {
      return true;
    }
    if (*list++ != ',') {
      return false;
    }
  }
}

// Runs the process, its threads and those it starts, on the CPUs of a list
// (each_cpu) only. nullptr when it does, else why not.
NBENCH_API const char *pin(const char *list);

} // namespace platform
} // namespace NBENCH_ABI
} // namespace nbench

#if !defined(NBENCH_LINKED)
#include "detail/platform_impl.hpp"
#endif

#endif
