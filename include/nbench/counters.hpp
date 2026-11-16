// nbench counters: user-mode hardware counters of the calling thread, and
// JSON lines in the nbench protocol. Usable without the harness, by a
// program that measures its own operations:
//
//   nbench::Counters counters;
//   counters.start();
//   work();
//   nbench::Counts counts = counters.stop();
//   nbench::Line()
//       .str("operation", "resolve")
//       .num("instructions", counts.value[nbench::Counters::instructions])
//       .emit();
//
// Nothing here allocates, throws or uses RTTI.
#ifndef NBENCH_COUNTERS_HPP
#define NBENCH_COUNTERS_HPP

#include "platform.hpp"

#if !defined(NBENCH_FREESTANDING) && defined(__linux__)
#include <linux/perf_event.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#define NBENCH_PERF 1
#endif

namespace nbench {

// Counts since start; -1 where the host does not count an event.
struct Counts {
  int64_t value[6];
};

// Six events fit the core's counters without multiplexing; cache misses are
// L2 misses on Zen. Counters(false) counts nothing.
class Counters {
public:
  enum Event {
    instructions,
    cycles,
    branch_misses,
    l1d_misses,
    l2_misses,
    dtlb_misses
  };
  static constexpr int N = 6;
  static const char *name(int event) {
    static const char *const names[N] = {"instructions",  "cycles",
                                         "branch_misses", "l1d_misses",
                                         "l2_misses",     "dtlb_misses"};
    return names[event];
  }

  explicit Counters(bool enabled = true) {
    for (int i = 0; i < N; ++i) {
      fd[i] = -1;
    }
#if defined(NBENCH_PERF)
    if (!enabled) {
      return;
    }
    constexpr uint64_t read_miss =
        uint64_t{PERF_COUNT_HW_CACHE_OP_READ} << 8 |
        uint64_t{PERF_COUNT_HW_CACHE_RESULT_MISS} << 16;
    const uint32_t types[N] = {PERF_TYPE_HARDWARE, PERF_TYPE_HARDWARE,
                               PERF_TYPE_HARDWARE, PERF_TYPE_HW_CACHE,
                               PERF_TYPE_HARDWARE, PERF_TYPE_HW_CACHE};
    const uint64_t configs[N] = {
        PERF_COUNT_HW_INSTRUCTIONS,         PERF_COUNT_HW_CPU_CYCLES,
        PERF_COUNT_HW_BRANCH_MISSES,        PERF_COUNT_HW_CACHE_L1D | read_miss,
        PERF_COUNT_HW_CACHE_MISSES,         PERF_COUNT_HW_CACHE_DTLB | read_miss};
    for (int i = 0; i < N; ++i) {
      perf_event_attr attr{};
      attr.size = sizeof attr;
      attr.type = types[i];
      attr.config = configs[i];
      attr.disabled = 1;
      attr.exclude_kernel = 1;
      attr.exclude_hv = 1;
      attr.read_format =
          PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING;
      fd[i] =
          static_cast<int>(syscall(SYS_perf_event_open, &attr, 0, -1, -1, 0));
    }
#else
    (void)enabled;
#endif
  }
  ~Counters() {
#if defined(NBENCH_PERF)
    for (int f : fd) {
      if (f >= 0) {
        close(f);
      }
    }
#endif
  }
  Counters(const Counters &) = delete;
  Counters &operator=(const Counters &) = delete;

  void start() {
#if defined(NBENCH_PERF)
    for (int f : fd) {
      if (f >= 0) {
        ioctl(f, PERF_EVENT_IOC_RESET, 0);
        ioctl(f, PERF_EVENT_IOC_ENABLE, 0);
      }
    }
#elif defined(NBENCH_FREESTANDING)
    cycles0 = nbench_cycles ? nbench_cycles() : 0;
    instret0 = nbench_instret ? nbench_instret() : 0;
#endif
  }

  // Counts since start, scaled when the kernel multiplexed an event.
  Counts stop() {
    Counts counts;
    for (int i = 0; i < N; ++i) {
      counts.value[i] = -1;
    }
#if defined(NBENCH_PERF)
    for (int i = 0; i < N; ++i) {
      if (fd[i] >= 0) {
        ioctl(fd[i], PERF_EVENT_IOC_DISABLE, 0);
      }
    }
    for (int i = 0; i < N; ++i) {
      uint64_t value[3] = {};
      if (fd[i] >= 0 &&
          read(fd[i], value, sizeof value) == static_cast<ssize_t>(sizeof value) &&
          value[2] != 0) {
        counts.value[i] = static_cast<int64_t>(
            static_cast<double>(value[0]) * static_cast<double>(value[1]) /
            static_cast<double>(value[2]));
      }
    }
#elif defined(NBENCH_FREESTANDING)
    if (nbench_cycles) {
      counts.value[cycles] = static_cast<int64_t>(nbench_cycles() - cycles0);
    }
    if (nbench_instret) {
      counts.value[instructions] =
          static_cast<int64_t>(nbench_instret() - instret0);
    }
#endif
    return counts;
  }

private:
  int fd[N];
#if defined(NBENCH_FREESTANDING)
  uint64_t cycles0 = 0, instret0 = 0;
#endif
};

// One JSON object on one line, written to stdout by emit(). Keys and
// strings are escaped; text past 4 KiB is dropped, so keep lines short.
class Line {
public:
  Line() { put('{'); }

  Line &str(const char *key, const char *value) {
    field(key);
    quoted(value);
    return *this;
  }
  Line &num(const char *key, int64_t value) {
    field(key);
    integer(value);
    return *this;
  }
  Line &real(const char *key, double value) {
    field(key);
    decimal(value);
    return *this;
  }
  // A nested object; close() ends it.
  Line &open(const char *key) {
    field(key);
    put('{');
    if (depth + 1 < max_depth) {
      first[++depth] = true;
    }
    return *this;
  }
  Line &close() {
    put('}');
    if (depth > 0) {
      --depth;
    }
    return *this;
  }
  void emit() {
    while (depth > 0) {
      close();
    }
    put('}');
    put('\n');
    platform::write_all(buffer, size);
    size = 0;
  }

private:
  static constexpr size_t capacity = 4096;
  static constexpr int max_depth = 4;

  void put(char c) {
    if (size < capacity) {
      buffer[size++] = c;
    }
  }
  void field(const char *key) {
    if (!first[depth]) {
      put(',');
    }
    first[depth] = false;
    quoted(key);
    put(':');
  }
  void quoted(const char *text) {
    put('"');
    for (; *text != '\0'; ++text) {
      const unsigned char c = static_cast<unsigned char>(*text);
      if (c == '"' || c == '\\') {
        put('\\');
        put(static_cast<char>(c));
      } else if (c < 0x20) {
        const char hex[] = "0123456789abcdef";
        put('\\');
        put('u');
        put('0');
        put('0');
        put(hex[c >> 4]);
        put(hex[c & 15]);
      } else {
        put(static_cast<char>(c));
      }
    }
    put('"');
  }
  void unsigned_integer(uint64_t value) {
    char digits[20];
    int n = 0;
    do {
      digits[n++] = static_cast<char>('0' + value % 10);
      value /= 10;
    } while (value != 0);
    while (n > 0) {
      put(digits[--n]);
    }
  }
  void integer(int64_t value) {
    if (value < 0) {
      put('-');
      unsigned_integer(0 - static_cast<uint64_t>(value));
    } else {
      unsigned_integer(static_cast<uint64_t>(value));
    }
  }
  // Up to six decimals, trailing zeros dropped; an exponent past 1e15.
  void decimal(double value) {
    if (value != value || value > 1.7e308 || value < -1.7e308) {
      put('n');
      put('u');
      put('l');
      put('l');
      return;
    }
    if (value < 0) {
      put('-');
      value = -value;
    }
    int exponent = 0;
    while (value >= 1e15) {
      value /= 10;
      ++exponent;
    }
    uint64_t whole = static_cast<uint64_t>(value);
    uint64_t fraction = static_cast<uint64_t>(
        (value - static_cast<double>(whole)) * 1e6 + 0.5);
    if (fraction >= 1000000) {
      ++whole;
      fraction -= 1000000;
    }
    unsigned_integer(whole);
    if (fraction != 0) {
      char digits[6];
      for (int i = 5; i >= 0; --i) {
        digits[i] = static_cast<char>('0' + fraction % 10);
        fraction /= 10;
      }
      int last = 5;
      while (digits[last] == '0') {
        --last;
      }
      put('.');
      for (int i = 0; i <= last; ++i) {
        put(digits[i]);
      }
    }
    if (exponent != 0) {
      put('e');
      integer(exponent);
    }
  }

  char buffer[capacity];
  size_t size = 0;
  int depth = 0;
  bool first[max_depth] = {true, true, true, true};
};

} // namespace nbench

#endif
