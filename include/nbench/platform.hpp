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
// tests/freestanding.cpp is such a program, with the hooks;
// tests/freestanding_linux.cpp one without, nor the C library.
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
// QueryPerformanceFrequency, and the time-stamp counter's ticks per
// nanosecond, each found once (by each of threads that ask at once, all of
// which store about the same): plain variables, constant-initialized, read
// and written atomically.
inline int64_t frequency = 0;
inline double tsc_per_ns = 0;
} // namespace win
} // namespace platform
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
// To 1 (output) or 2 (error), or the program's nbench_write, which takes
// both.
inline void write_fd(int fd, const char *data, size_t size) {
  while (size > 0) {
    const long done = nbench_write ? nbench_write(data, size)
                                   : system_call(__NR_write, fd, address(data),
                                                 static_cast<long>(size));
    if (done <= 0) {
      return;
    }
    data += done;
    size -= static_cast<size_t>(done);
  }
}
inline void write_all(const char *data, size_t size) {
  write_fd(1, data, size);
}
inline void write_error(const char *data, size_t size) {
  write_fd(2, data, size);
}
#elif defined(NBENCH_FREESTANDING)
inline uint64_t now_ns() { return nbench_now_ns(); }
inline void write_all(const char *data, size_t size) {
  while (size > 0) {
    // what an unsigned long holds where it has 32 bits
    const unsigned long part =
        size < 0x40000000u ? static_cast<unsigned long>(size) : 0x40000000ul;
    const long done = nbench_write(data, part);
    if (done <= 0) {
      return;
    }
    data += done;
    size -= static_cast<size_t>(done);
  }
}
inline void write_error(const char *data, size_t size) {
  write_all(data, size);
}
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
// To a handle of the standard ones (-11 output, -12 error): bytes as they
// are, to a pipe, a file or a console.
inline void write_handle(unsigned long which, const char *data, size_t size) {
  void *handle = win::GetStdHandle(which);
  while (size > 0) {
    const unsigned long part =
        size < 0x40000000u ? static_cast<unsigned long>(size) : 0x40000000ul;
    unsigned long done = 0;
    if (win::WriteFile(handle, data, part, &done, nullptr) == 0 || done == 0) {
      return;
    }
    data += done;
    size -= done;
  }
}
inline void write_all(const char *data, size_t size) {
  write_handle(static_cast<unsigned long>(-11), data, size);
}
inline void write_error(const char *data, size_t size) {
  write_handle(static_cast<unsigned long>(-12), data, size);
}
#else
inline uint64_t now_ns() {
  timespec ts{};
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return static_cast<uint64_t>(ts.tv_sec) * 1000000000u +
         static_cast<uint64_t>(ts.tv_nsec);
}
inline void write_fd(int fd, const char *data, size_t size) {
  while (size > 0) {
    ssize_t done = write(fd, data, size);
    if (done <= 0) {
      return;
    }
    data += done;
    size -= static_cast<size_t>(done);
  }
}
inline void write_all(const char *data, size_t size) {
  write_fd(1, data, size);
}
inline void write_error(const char *data, size_t size) {
  write_fd(2, data, size);
}
#endif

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

#if defined(NBENCH_FREESTANDING_LINUX) ||                                     \
    (!defined(NBENCH_FREESTANDING) && !defined(NBENCH_WINDOWS))
// Up to size - 1 bytes of a file, terminated; the length read, or -1.
inline int64_t read_file(const char *path, char *buffer, size_t size) {
#if defined(NBENCH_FREESTANDING_LINUX)
  const long fd = system_call(__NR_openat, sys::at_fdcwd, address(path),
                              sys::read_only | sys::close_on_exec);
  auto read = [](long from, char *into, size_t most) {
    return system_call(__NR_read, from, address(into), static_cast<long>(most));
  };
  auto close = [](long f) { system_call(__NR_close, f); };
#else
  const int fd = open(path, O_RDONLY | O_CLOEXEC);
#endif
  if (fd < 0) {
    return -1;
  }
  size_t total = 0;
  while (total + 1 < size) {
    const auto got = read(fd, buffer + total, size - 1 - total);
    if (got <= 0) {
      break;
    }
    total += static_cast<size_t>(got);
  }
  close(fd);
  buffer[total] = '\0';
  return static_cast<int64_t>(total);
}

// The number after `key` in text, skipping spaces; 0 without one.
inline uint64_t number_after(const char *text, const char *key) {
  const size_t n = length(key);
  for (; *text != '\0'; ++text) {
    size_t i = 0;
    while (i < n && text[i] == key[i]) {
      ++i;
    }
    if (i == n) {
      text += n;
      while (*text == ' ' || *text == '\t') {
        ++text;
      }
      uint64_t value = 0;
      while (*text >= '0' && *text <= '9') {
        value = value * 10 + static_cast<uint64_t>(*text++ - '0');
      }
      return value;
    }
  }
  return 0;
}
#endif

#if defined(NBENCH_WINDOWS)
// The process's memory counters; false where Windows gives none.
inline bool memory(win::MemoryCounters &counters) {
  counters = win::MemoryCounters{};
  counters.size = sizeof counters;
  return win::K32GetProcessMemoryInfo(
             win::GetCurrentProcess(),
             reinterpret_cast<_PROCESS_MEMORY_COUNTERS *>(&counters),
             sizeof counters) != 0;
}
#endif

// Resident memory of the process now, in KiB; 0 where unknown.
inline uint64_t rss_kb() {
#if defined(NBENCH_FREESTANDING_LINUX)
  // in KiB as it is, where statm's pages need the page size
  char text[4096];
  if (read_file("/proc/self/status", text, sizeof text) <= 0) {
    return 0;
  }
  return number_after(text, "VmRSS:");
#elif defined(NBENCH_FREESTANDING)
  return 0;
#elif defined(NBENCH_WINDOWS)
  win::MemoryCounters counters;
  return memory(counters) ? counters.working_set / 1024 : 0;
#else
  char text[256];
  if (read_file("/proc/self/statm", text, sizeof text) <= 0) {
    return 0;
  }
  const char *p = text;
  while (*p != ' ' && *p != '\0') {
    ++p;
  }
  uint64_t pages = 0;
  while (*p == ' ') {
    ++p;
  }
  while (*p >= '0' && *p <= '9') {
    pages = pages * 10 + static_cast<uint64_t>(*p++ - '0');
  }
  return pages * static_cast<uint64_t>(sysconf(_SC_PAGESIZE)) / 1024;
#endif
}

// The process's peak resident memory (VmHWM; on Windows the peak working
// set), in KiB. Unlike ru_maxrss it starts afresh at exec, so it leaves out
// the process that started this one.
inline uint64_t peak_rss_kb() {
#if defined(NBENCH_FREESTANDING) && !defined(NBENCH_FREESTANDING_LINUX)
  return 0;
#elif defined(NBENCH_WINDOWS)
  win::MemoryCounters counters;
  return memory(counters) ? counters.peak_working_set / 1024 : 0;
#else
  char text[4096];
  if (read_file("/proc/self/status", text, sizeof text) <= 0) {
    return 0;
  }
  return number_after(text, "VmHWM:");
#endif
}

// Minor faults of the calling thread so far; -1 where unknown (Windows
// counts a process's faults, not a thread's, and hard ones among them).
inline int64_t minor_faults() {
#if defined(NBENCH_FREESTANDING_LINUX)
  long usage[18] = {};
  if (system_call(__NR_getrusage, sys::rusage_thread, address(usage)) != 0) {
    return -1;
  }
  return static_cast<int64_t>(usage[sys::minor_faults_at]);
#elif defined(NBENCH_FREESTANDING) || defined(NBENCH_WINDOWS) ||             \
    !defined(RUSAGE_THREAD)
  return -1;
#else
  rusage usage{};
  if (getrusage(RUSAGE_THREAD, &usage) != 0) {
    return -1;
  }
  return static_cast<int64_t>(usage.ru_minflt);
#endif
}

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
inline int64_t thread_cpu_ns() {
#if defined(NBENCH_FREESTANDING_LINUX)
  return sys::clock(sys::clock_thread_cputime);
#elif defined(NBENCH_FREESTANDING)
  return -1;
#elif defined(NBENCH_WINDOWS)
  // The time-stamp counter ticks it ran (thread_cycles) at the counter's
  // rate, measured once over a millisecond: GetThreadTimes advances by the
  // clock tick (15.6 ms), too coarse for a run's off_cpu.
  double rate = 0;
  __atomic_load(&win::tsc_per_ns, &rate, __ATOMIC_RELAXED);
  if (rate == 0) {
    const uint64_t t0 = now_ns(), k0 = ticks();
    uint64_t t1 = t0;
    while (t1 - t0 < 1000000) {
      t1 = now_ns();
    }
    const uint64_t k1 = ticks();
    if (k1 <= k0) {
      return -1;
    }
    rate = static_cast<double>(k1 - k0) / static_cast<double>(t1 - t0);
    __atomic_store(&win::tsc_per_ns, &rate, __ATOMIC_RELAXED);
  }
  return static_cast<int64_t>(static_cast<double>(thread_cycles()) / rate);
#elif !defined(CLOCK_THREAD_CPUTIME_ID)
  return -1;
#else
  timespec ts{};
  if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts) != 0) {
    return -1;
  }
  return static_cast<int64_t>(ts.tv_sec) * 1000000000 +
         static_cast<int64_t>(ts.tv_nsec);
#endif
}

inline void pause_briefly() {
#if defined(__x86_64__) || defined(__i386__)
  __builtin_ia32_pause();
#elif defined(__aarch64__)
  asm volatile("yield");
#endif
}

inline void yield() {
#if defined(NBENCH_FREESTANDING_LINUX)
  system_call(__NR_sched_yield);
#elif defined(NBENCH_WINDOWS)
  win::SwitchToThread();
#elif !defined(NBENCH_FREESTANDING)
  sched_yield();
#endif
}

inline void sleep_ms(unsigned ms) {
#if defined(NBENCH_FREESTANDING_LINUX)
  long time[2] = {static_cast<long>(ms / 1000),
                  static_cast<long>(ms % 1000) * 1000000L};
  system_call(__NR_nanosleep, address(time), 0);
#elif defined(NBENCH_FREESTANDING)
  const uint64_t end = now_ns() + uint64_t{ms} * 1000000u;
  while (now_ns() < end) {
  }
#elif defined(NBENCH_WINDOWS)
  win::Sleep(ms);
#else
  timespec ts{static_cast<time_t>(ms / 1000),
              static_cast<long>(ms % 1000) * 1000000L};
  nanosleep(&ts, nullptr);
#endif
}

// Threads: start(entry, argument) and join. None in freestanding builds.
struct Thread {
#if defined(NBENCH_WINDOWS)
  void *handle = nullptr;
  void *(*entry)(void *) = nullptr;
  void *argument = nullptr;
  bool start(void *(*function)(void *), void *with) {
    entry = function;
    argument = with;
    handle = win::CreateThread(nullptr, 0, run, this, 0, nullptr);
    return handle != nullptr;
  }
  void join() {
    win::WaitForSingleObject(handle, 0xffffffffu);
    win::CloseHandle(handle);
    handle = nullptr;
  }

private:
  static unsigned long __stdcall run(void *self) {
    Thread *thread = static_cast<Thread *>(self);
    thread->entry(thread->argument);
    return 0;
  }
#elif !defined(NBENCH_FREESTANDING)
  pthread_t handle{};
  bool start(void *(*entry)(void *), void *argument) {
    return pthread_create(&handle, nullptr, entry, argument) == 0;
  }
  void join() { pthread_join(handle, nullptr); }
#else
  bool start(void *(*)(void *), void *) { return false; }
  void join() {}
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
inline const char *pin(const char *list) {
#if defined(NBENCH_FREESTANDING_LINUX)
  // a mask of 1024 CPUs, as a cpu_set_t; the calling thread's, as below
  unsigned long set[1024 / (8 * sizeof(unsigned long))] = {};
  constexpr uint64_t bits = 8 * sizeof(unsigned long);
  if (!each_cpu(list, [&set](uint64_t cpu) {
        if (cpu >= sizeof set * 8) {
          return false;
        }
        set[cpu / bits] |= 1ul << (cpu % bits);
        return true;
      })) {
    return "past the CPUs a cpu_set_t holds";
  }
  if (system_call(__NR_sched_setaffinity, 0, static_cast<long>(sizeof set),
                  address(set)) != 0) {
    return "the system refused them (none of them is a CPU this process "
           "may run on?)";
  }
  return nullptr;
#elif defined(NBENCH_FREESTANDING)
  (void)list;
  return "a freestanding build runs where it is put";
#elif defined(NBENCH_WINDOWS)
  if (win::GetActiveProcessorGroupCount() > 1) {
    return "Windows has several processor groups here (more than 64 "
           "logical processors), across which a process is not pinned";
  }
  unsigned long long mask = 0;
  if (!each_cpu(list, [&mask](uint64_t cpu) {
        mask |= cpu < 64 ? 1ull << cpu : 0;
        return cpu < 64;
      })) {
    return "a processor group has 64 logical processors at most";
  }
  if (win::SetProcessAffinityMask(win::GetCurrentProcess(), mask) == 0) {
    return "Windows refused them (not all of them are this system's?)";
  }
  return nullptr;
#else
  // the calling thread's, which the threads it starts inherit: main pins
  // before any
  cpu_set_t set;
  CPU_ZERO(&set);
  if (!each_cpu(list, [&set](uint64_t cpu) {
        if (cpu >= CPU_SETSIZE) {
          return false;
        }
        CPU_SET(static_cast<size_t>(cpu), &set);
        return true;
      })) {
    return "past the CPUs a cpu_set_t holds";
  }
  if (sched_setaffinity(0, sizeof set, &set) != 0) {
    return "the system refused them (none of them is a CPU this process "
           "may run on?)";
  }
  return nullptr;
#endif
}

} // namespace platform
} // namespace nbench

#endif
