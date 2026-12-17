//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// nbench platform layer: the definitions of what platform.hpp declares, which
// it includes (header-only) or the library compiles once (NBENCH_LINKED).
#ifndef NBENCH_DETAIL_PLATFORM_IMPL_HPP
#define NBENCH_DETAIL_PLATFORM_IMPL_HPP

#include "../platform.hpp"

namespace nbench {
inline namespace NBENCH_ABI {
namespace platform {

#if defined(NBENCH_WINDOWS)
namespace win {
// The time-stamp counter's ticks per nanosecond, found once (by each of
// threads that ask at once, all of which store about the same): a plain
// variable, constant-initialized, read and written atomically.
NBENCH_IMPL double tsc_per_ns = 0;
} // namespace win
#endif

#if defined(NBENCH_FREESTANDING_LINUX)
// To 1 (output) or 2 (error), or the program's nbench_write, which takes
// both.
NBENCH_IMPL void write_fd(int fd, const char *data, size_t size) {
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
NBENCH_OUTLINE void write_all(const char *data, size_t size) {
  write_fd(1, data, size);
}
NBENCH_OUTLINE void write_error(const char *data, size_t size) {
  write_fd(2, data, size);
}
#elif defined(NBENCH_FREESTANDING)
NBENCH_OUTLINE void write_all(const char *data, size_t size) {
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
NBENCH_OUTLINE void write_error(const char *data, size_t size) {
  write_all(data, size);
}
#elif defined(NBENCH_WINDOWS)
// To a handle of the standard ones (-11 output, -12 error): bytes as they
// are, to a pipe, a file or a console.
NBENCH_IMPL void write_handle(unsigned long which, const char *data,
                              size_t size) {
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
NBENCH_OUTLINE void write_all(const char *data, size_t size) {
  write_handle(static_cast<unsigned long>(-11), data, size);
}
NBENCH_OUTLINE void write_error(const char *data, size_t size) {
  write_handle(static_cast<unsigned long>(-12), data, size);
}
#else
NBENCH_IMPL void write_fd(int fd, const char *data, size_t size) {
  while (size > 0) {
    ssize_t done = write(fd, data, size);
    if (done <= 0) {
      return;
    }
    data += done;
    size -= static_cast<size_t>(done);
  }
}
NBENCH_OUTLINE void write_all(const char *data, size_t size) {
  write_fd(1, data, size);
}
NBENCH_OUTLINE void write_error(const char *data, size_t size) {
  write_fd(2, data, size);
}
#endif

#if defined(NBENCH_FREESTANDING_LINUX) ||                                      \
    (!defined(NBENCH_FREESTANDING) && !defined(NBENCH_WINDOWS))
// Up to size - 1 bytes of a file, terminated; the length read, or -1.
NBENCH_IMPL int64_t read_file(const char *path, char *buffer, size_t size) {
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
NBENCH_IMPL uint64_t number_after(const char *text, const char *key) {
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
NBENCH_IMPL bool memory(win::MemoryCounters &counters) {
  counters = win::MemoryCounters{};
  counters.size = sizeof counters;
  return win::K32GetProcessMemoryInfo(
             win::GetCurrentProcess(),
             reinterpret_cast<_PROCESS_MEMORY_COUNTERS *>(&counters),
             sizeof counters) != 0;
}
#endif

NBENCH_OUTLINE uint64_t rss_kb() {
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

NBENCH_OUTLINE uint64_t peak_rss_kb() {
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

NBENCH_OUTLINE int64_t minor_faults() {
#if defined(NBENCH_FREESTANDING_LINUX)
  long usage[18] = {};
  if (system_call(__NR_getrusage, sys::rusage_thread, address(usage)) != 0) {
    return -1;
  }
  return static_cast<int64_t>(usage[sys::minor_faults_at]);
#elif defined(NBENCH_FREESTANDING) || defined(NBENCH_WINDOWS) ||               \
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

NBENCH_OUTLINE int64_t thread_cpu_ns() {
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

NBENCH_OUTLINE void yield() {
#if defined(NBENCH_FREESTANDING_LINUX)
  system_call(__NR_sched_yield);
#elif defined(NBENCH_WINDOWS)
  win::SwitchToThread();
#elif !defined(NBENCH_FREESTANDING)
  sched_yield();
#endif
}

NBENCH_OUTLINE void sleep_ms(unsigned ms) {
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

#if defined(NBENCH_WINDOWS)
NBENCH_OUTLINE bool Thread::start(void *(*function)(void *), void *with) {
  entry = function;
  argument = with;
  handle = win::CreateThread(nullptr, 0, run, this, 0, nullptr);
  return handle != nullptr;
}
NBENCH_OUTLINE void Thread::join() {
  win::WaitForSingleObject(handle, 0xffffffffu);
  win::CloseHandle(handle);
  handle = nullptr;
}
NBENCH_IMPL unsigned long __stdcall Thread::run(void *self) {
  Thread *thread = static_cast<Thread *>(self);
  thread->entry(thread->argument);
  return 0;
}
#elif !defined(NBENCH_FREESTANDING)
NBENCH_OUTLINE bool Thread::start(void *(*function)(void *), void *with) {
  return pthread_create(&handle, nullptr, function, with) == 0;
}
NBENCH_OUTLINE void Thread::join() { pthread_join(handle, nullptr); }
#else
NBENCH_OUTLINE bool Thread::start(void *(*)(void *), void *) { return false; }
NBENCH_OUTLINE void Thread::join() {}
#endif

NBENCH_OUTLINE const char *pin(const char *list) {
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
} // namespace NBENCH_ABI
} // namespace nbench

#endif
