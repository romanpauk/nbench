// nbench platform layer: clocks, output, process statistics and threads.
//
// Linux by default. With NBENCH_FREESTANDING the program supplies
//   extern "C" uint64_t nbench_now_ns(void);
//   extern "C" long nbench_write(const void *data, unsigned long size);
// and may supply nbench_cycles() and nbench_instret() (counted as cycles and
// instructions); there are no threads, perf events or /proc then.
//
// Nothing here allocates, throws or uses RTTI.
#ifndef NBENCH_PLATFORM_HPP
#define NBENCH_PLATFORM_HPP

#include <stddef.h>
#include <stdint.h>

#if defined(NBENCH_FREESTANDING)
extern "C" uint64_t nbench_now_ns(void);
extern "C" long nbench_write(const void *data, unsigned long size);
extern "C" uint64_t nbench_cycles(void) __attribute__((weak));
extern "C" uint64_t nbench_instret(void) __attribute__((weak));
#else
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
#endif

#if defined(__x86_64__) || defined(__i386__)
#include <x86intrin.h>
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

// Decimal digits of text as a number; false when there are none or others.
inline bool parse(const char *text, uint64_t &value) {
  value = 0;
  if (*text == '\0') {
    return false;
  }
  for (; *text != '\0'; ++text) {
    if (*text < '0' || *text > '9') {
      return false;
    }
    value = value * 10 + static_cast<uint64_t>(*text - '0');
  }
  return true;
}

#if defined(NBENCH_FREESTANDING)
inline uint64_t now_ns() { return nbench_now_ns(); }
inline void write_all(const char *data, size_t size) {
  while (size > 0) {
    long done = nbench_write(data, size);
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
  return __rdtsc();
#elif defined(__aarch64__)
  uint64_t value;
  asm volatile("mrs %0, cntvct_el0" : "=r"(value));
  return value;
#else
  return now_ns();
#endif
}

#if !defined(NBENCH_FREESTANDING)
// Up to size - 1 bytes of a file, terminated; the length read, or -1.
inline long read_file(const char *path, char *buffer, size_t size) {
  int fd = open(path, O_RDONLY | O_CLOEXEC);
  if (fd < 0) {
    return -1;
  }
  size_t total = 0;
  while (total + 1 < size) {
    ssize_t got = read(fd, buffer + total, size - 1 - total);
    if (got <= 0) {
      break;
    }
    total += static_cast<size_t>(got);
  }
  close(fd);
  buffer[total] = '\0';
  return static_cast<long>(total);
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

// Resident memory of the process now, in KiB; 0 where unknown.
inline uint64_t rss_kb() {
#if defined(NBENCH_FREESTANDING)
  return 0;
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

// The process's peak resident memory (VmHWM), in KiB. Unlike ru_maxrss it
// starts afresh at exec, so it leaves out the process that started this one.
inline uint64_t peak_rss_kb() {
#if defined(NBENCH_FREESTANDING)
  return 0;
#else
  char text[4096];
  if (read_file("/proc/self/status", text, sizeof text) <= 0) {
    return 0;
  }
  return number_after(text, "VmHWM:");
#endif
}

// Minor faults of the calling thread so far.
inline int64_t minor_faults() {
#if defined(NBENCH_FREESTANDING) || !defined(RUSAGE_THREAD)
  return 0;
#else
  rusage usage{};
  getrusage(RUSAGE_THREAD, &usage);
  return static_cast<int64_t>(usage.ru_minflt);
#endif
}

// CPU time of the calling thread so far, in nanoseconds; -1 where unknown.
// Beside wall time it tells a run the host took the CPU from.
inline int64_t thread_cpu_ns() {
#if defined(NBENCH_FREESTANDING) || !defined(CLOCK_THREAD_CPUTIME_ID)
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
  _mm_pause();
#elif defined(__aarch64__)
  asm volatile("yield");
#endif
}

inline void yield() {
#if !defined(NBENCH_FREESTANDING)
  sched_yield();
#endif
}

inline void sleep_ms(unsigned ms) {
#if defined(NBENCH_FREESTANDING)
  const uint64_t end = now_ns() + uint64_t{ms} * 1000000u;
  while (now_ns() < end) {
  }
#else
  timespec ts{static_cast<time_t>(ms / 1000),
              static_cast<long>(ms % 1000) * 1000000L};
  nanosleep(&ts, nullptr);
#endif
}

// Threads: start(entry, argument) and join. None in freestanding builds.
struct Thread {
#if !defined(NBENCH_FREESTANDING)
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

} // namespace platform
} // namespace nbench

#endif
