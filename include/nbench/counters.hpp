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
#include <errno.h>
#include <linux/perf_event.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#define NBENCH_PERF 1
#endif

namespace nbench {

// What the intervals between start and stop counted.
struct Counts {
  // Each event's count; -1 where it was not counted.
  int64_t value[6];
  // Of an event not counted, why (Counters::why); else 0.
  int error[6];
  // Of an event counted, the share of the time it had a hardware counter: 1,
  // or less when the kernel multiplexed it and its count is scaled from that
  // share.
  double share[6];
};

// Six events of the calling thread, in user mode; they fit the core's
// counters without multiplexing (cache misses are L2 misses on Zen).
//
// They count from the moment they are made: start and stop only read them,
// all in one read (PERF_FORMAT_GROUP), so a pause costs one system call
// rather than enabling and disabling each, which reprograms the PMU (in a VM
// a trap for each register: in a Hyper-V guest about 120 us a pause and
// resume) and in which the events enabled first counted the rest.
//
// The events are one group, which the kernel puts on the core's counters all
// at once or not at all, so each counts the same instructions. A group the
// PMU cannot hold is refused by perf_event_open, and one that cannot get its
// counters (the NMI watchdog or another program holds one; a VM's PMU has
// fewer) is never scheduled, its time running 0: then its last events leave
// it, one at a time, and count each on its own, multiplexed and scaled
// (Counts::share). An event the host does not count is left out
// (Counts::error) and the others count. There are no software events: faults
// and CPU time come from getrusage and the thread's CPU clock. A thread holds
// a file descriptor for each event, as the kernel closes an event with its
// descriptor. Counters(false) counts nothing.
//
// On Windows it counts cycles only, as the time-stamp counter ticks the
// thread ran (QueryThreadCycleTime: kernel mode too); freestanding, what
// the program's hooks count.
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
  // Why an event is not counted, besides the errno of opening it: it never
  // had a counter, the build counts nothing, counting is off.
  static constexpr int unscheduled = -1, unavailable = -2, off = -3;

  static const char *name(int event) {
    static const char *const names[N] = {"instructions",  "cycles",
                                         "branch_misses", "l1d_misses",
                                         "l2_misses",     "dtlb_misses"};
    return names[event];
  }
  // Counts::error in words: the C library's for an errno.
  static const char *why(int error) {
    switch (error) {
    case 0:
      return "";
    case unscheduled:
      return "it never had a hardware counter (others held the core's)";
    case unavailable:
#if defined(NBENCH_WINDOWS)
      return "not counted on Windows";
#else
      return "this build has no counter for it";
#endif
    case off:
      return "counting is off";
    default:
#if defined(NBENCH_PERF)
      return strerror(error);
#else
      return "error";
#endif
    }
  }

  explicit Counters(bool enabled = true) {
    for (int k = 0; k < N; ++k) {
      error[k] = enabled ? unavailable : off;
      total[k] = enabled_ns[k] = running_ns[k] = 0;
    }
#if defined(NBENCH_PERF)
    groups = 0;
    for (int &f : fd) {
      f = -1;
    }
    if (enabled) {
      open_events();
    }
#elif defined(NBENCH_FREESTANDING)
    if (enabled && nbench_cycles) {
      error[cycles] = 0;
    }
    if (enabled && nbench_instret) {
      error[instructions] = 0;
    }
#elif defined(NBENCH_WINDOWS)
    if (enabled) {
      error[cycles] = 0;
    }
#endif
  }
  ~Counters() {
#if defined(NBENCH_PERF)
    close_events();
#endif
  }
  Counters(const Counters &) = delete;
  Counters &operator=(const Counters &) = delete;

  // Starts an interval: reads the counts, and nothing after.
  void start() {
#if defined(NBENCH_PERF)
    for (int g = 0; g < groups; ++g) {
      began[g] = read_group(g, at_start[g]) ? 1 : -1;
    }
#elif defined(NBENCH_FREESTANDING)
    began = true;
    if (nbench_instret) {
      at_start[instructions] = nbench_instret();
    }
    if (nbench_cycles) {
      at_start[cycles] = nbench_cycles();
    }
#elif defined(NBENCH_WINDOWS)
    began = true;
    at_start = platform::thread_cycles();
#endif
  }

  // Ends the interval: reads the counts first. Returns those of every
  // interval so far (counts()); without an interval started, it adds none.
  Counts stop() {
#if defined(NBENCH_PERF)
    uint64_t at_stop[N][3 + N];
    bool ok[N];
    for (int g = 0; g < groups; ++g) {
      ok[g] = began[g] == 1 && read_group(g, at_stop[g]);
    }
    for (int k = 0; k < N; ++k) {
      if (error[k] != 0) {
        continue;
      }
      const int g = group[k];
      if (began[g] == 0) {
        continue;
      }
      if (!ok[g]) {
        error[k] = failure;
        continue;
      }
      // the group's times, and the event's count, in its place
      total[k] += at_stop[g][3 + slot[k]] - at_start[g][3 + slot[k]];
      enabled_ns[k] += at_stop[g][1] - at_start[g][1];
      running_ns[k] += at_stop[g][2] - at_start[g][2];
    }
    for (int g = 0; g < groups; ++g) {
      began[g] = 0;
    }
#elif defined(NBENCH_FREESTANDING)
    const uint64_t c = nbench_cycles ? nbench_cycles() : 0;
    const uint64_t i = nbench_instret ? nbench_instret() : 0;
    if (began) {
      total[cycles] += c - at_start[cycles];
      total[instructions] += i - at_start[instructions];
    }
    began = false;
#elif defined(NBENCH_WINDOWS)
    const uint64_t c = platform::thread_cycles();
    if (began) {
      total[cycles] += c - at_start;
    }
    began = false;
#endif
    return counts();
  }

  // The counts of every interval so far: of an event that ran part of the
  // time, its count over the time it ran times the time it was enabled (the
  // intervals' times, not the event's whole life, as PERF_EVENT_IOC_RESET
  // would leave them).
  Counts counts() const {
    Counts counts;
    for (int k = 0; k < N; ++k) {
      counts.value[k] = -1;
      counts.error[k] = error[k];
      counts.share[k] = 0;
      if (error[k] != 0) {
        continue;
      }
      if (running_ns[k] == enabled_ns[k]) {
        counts.value[k] = static_cast<int64_t>(total[k]);
        counts.share[k] = 1;
      } else if (running_ns[k] == 0) {
        counts.error[k] = unscheduled;
      } else {
        counts.share[k] = static_cast<double>(running_ns[k]) /
                          static_cast<double>(enabled_ns[k]);
        counts.value[k] = static_cast<int64_t>(
            static_cast<double>(total[k]) / counts.share[k]);
      }
    }
    return counts;
  }

private:
#if defined(NBENCH_PERF)
  // Event k into the group whose leader is `leader` (-1: a group of its
  // own, enabled later); its descriptor, or -1 with errno.
  static int open_event(int k, int leader) {
    constexpr uint64_t read_miss =
        uint64_t{PERF_COUNT_HW_CACHE_OP_READ} << 8 |
        uint64_t{PERF_COUNT_HW_CACHE_RESULT_MISS} << 16;
    static const uint32_t types[N] = {PERF_TYPE_HARDWARE, PERF_TYPE_HARDWARE,
                                      PERF_TYPE_HARDWARE, PERF_TYPE_HW_CACHE,
                                      PERF_TYPE_HARDWARE, PERF_TYPE_HW_CACHE};
    static const uint64_t configs[N] = {
        PERF_COUNT_HW_INSTRUCTIONS,         PERF_COUNT_HW_CPU_CYCLES,
        PERF_COUNT_HW_BRANCH_MISSES,        PERF_COUNT_HW_CACHE_L1D | read_miss,
        PERF_COUNT_HW_CACHE_MISSES,         PERF_COUNT_HW_CACHE_DTLB | read_miss};
    perf_event_attr attr{};
    attr.size = sizeof attr;
    attr.type = types[k];
    attr.config = configs[k];
    if (leader < 0) {
      attr.disabled = 1;
    }
    attr.exclude_kernel = 1;
    attr.exclude_hv = 1;
    attr.read_format = PERF_FORMAT_GROUP | PERF_FORMAT_TOTAL_TIME_ENABLED |
                       PERF_FORMAT_TOTAL_TIME_RUNNING;
    errno = 0;
    return static_cast<int>(syscall(SYS_perf_event_open, &attr, 0, -1, leader,
                                    PERF_FLAG_FD_CLOEXEC));
  }

  // The events in one group, as many as it holds and the core schedules,
  // the rest each in a group of its own; each enabled.
  void open_events() {
    for (int size = N;; --size) {
      groups = 0;
      for (int k = 0; k < N; ++k) {
        error[k] = 0;
        if (groups > 0 && members[0] < size) {
          fd[k] = open_event(k, fd[leader[0]]);
          if (fd[k] >= 0) {
            group[k] = 0;
            slot[k] = members[0]++;
            continue;
          }
        }
        // alone: an event the group does not take, or the first
        fd[k] = open_event(k, -1);
        if (fd[k] < 0) {
          error[k] = errno != 0 ? errno : EINVAL;
          continue;
        }
        group[k] = groups;
        slot[k] = 0;
        leader[groups] = k;
        members[groups++] = 1;
      }
      bool fits = true;
      for (int g = 0; g < groups && fits; ++g) {
        ioctl(fd[leader[g]], PERF_EVENT_IOC_ENABLE, PERF_IOC_FLAG_GROUP);
        // enabled first, the group has the core's counters to itself
        fits = g != 0 || members[0] == 1 || scheduled();
      }
      if (fits) {
        return;
      }
      size = members[0];
      close_events();
    }
  }
  // Whether the first group was on the core's counters since it was
  // enabled: one that cannot be ran no time at all.
  bool scheduled() {
    uint64_t values[3 + N];
    return !read_group(0, values) || values[1] == 0 || values[2] != 0;
  }
  void close_events() {
    for (int &f : fd) {
      if (f >= 0) {
        close(f);
      }
      f = -1;
    }
    groups = 0;
  }
  // A read of group g: {its events, time enabled, time running, counts}.
  bool read_group(int g, uint64_t *into) {
    const auto size = sizeof(uint64_t) * static_cast<size_t>(3 + members[g]);
    const long done = read_events(fd[leader[g]], into, size);
    if (done == static_cast<long>(size)) {
      return true;
    }
    failure = done < 0 ? static_cast<int>(-done) : EIO;
    return false;
  }
  // read(2) by the system call itself: what it runs in user mode is counted,
  // and the C library's read (a cancellation point) or syscall runs tens of
  // instructions more. The bytes read, or -errno.
  static long read_events(int f, void *into, size_t size) {
#if defined(__x86_64__)
    long result;
    asm volatile("syscall"
                 : "=a"(result)
                 : "0"(long{SYS_read}), "D"(long{f}), "S"(into), "d"(size)
                 : "rcx", "r11", "memory");
    return result;
#elif defined(__aarch64__)
    register long x8 asm("x8") = SYS_read;
    register long x0 asm("x0") = f;
    register void *x1 asm("x1") = into;
    register size_t x2 asm("x2") = size;
    asm volatile("svc 0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2) : "memory");
    return x0;
#else
    const ssize_t done = read(f, into, size);
    return done < 0 ? -static_cast<long>(errno) : static_cast<long>(done);
#endif
  }

  int fd[N];
  // Of each event: its group, and its place in the group's counts.
  int group[N] = {}, slot[N] = {};
  // Of each group: its first event, and how many it has.
  int leader[N], members[N];
  int groups;
  // the errno of the last read that failed
  int failure = 0;
  // Of each group, its interval: 0 none, 1 started, -1 its read failed.
  int began[N] = {};
  uint64_t at_start[N][3 + N];
#elif defined(NBENCH_FREESTANDING)
  bool began = false;
  uint64_t at_start[N] = {};
#elif defined(NBENCH_WINDOWS)
  bool began = false;
  uint64_t at_start = 0;
#endif
  int error[N];
  // Of the intervals so far: each event's count, and the time it was
  // enabled and ran.
  uint64_t total[N], enabled_ns[N], running_ns[N];
};

// One JSON object on one line, written to stdout by emit(). Keys and
// strings are escaped; a line longer than its buffer is written in pieces
// of 4 KiB, so has no limit.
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
    if (size == capacity) {
      platform::write_all(buffer, size);
      size = 0;
    }
    buffer[size++] = c;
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
  // value times 10^n, in steps that neither overflow nor lose it.
  static double scaled(double value, int n) {
    for (; n > 256; n -= 256) {
      value *= 1e256;
    }
    for (; n < -256; n += 256) {
      value /= 1e256;
    }
    double power = 1, base = 10;
    for (int k = n < 0 ? -n : n; k != 0; k >>= 1) {
      if ((k & 1) != 0) {
        power *= base;
      }
      base = k > 1 ? base * base : base;
    }
    return n < 0 ? value / power : value * power;
  }
  // 15 significant digits, trailing zeros dropped: plain from 1e-5 to 1e15,
  // else with an exponent; null for what is not a number.
  void decimal(double value) {
    if (value != value || value > 1.7976931348623157e308 ||
        value < -1.7976931348623157e308) {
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
    if (value == 0) {
      put('0');
      return;
    }
    // value = d.ddd... * 10^exponent: a first guess, then the 15 digits of
    // value itself, the guess put right where it was off.
    int exponent = 0;
    for (double v = value; v >= 10; v /= 10) {
      ++exponent;
    }
    for (double v = value; v < 1 && exponent > -400; v *= 10) {
      --exponent;
    }
    constexpr uint64_t low = 100000000000000u, high = 1000000000000000u;
    double mantissa = scaled(value, 14 - exponent);
    if (mantissa < static_cast<double>(low)) {
      mantissa = scaled(value, 14 - --exponent);
    } else if (mantissa >= static_cast<double>(high)) {
      mantissa = scaled(value, 14 - ++exponent);
    }
    uint64_t whole = static_cast<uint64_t>(mantissa + 0.5);
    if (whole >= high) {
      whole /= 10;
      ++exponent;
    }
    char digits[15];
    for (int i = 14; i >= 0; --i) {
      digits[i] = static_cast<char>('0' + whole % 10);
      whole /= 10;
    }
    int last = 14;
    while (last > 0 && digits[last] == '0') {
      --last;
    }
    if (exponent >= -5 && exponent < 15) {
      if (exponent < 0) {
        put('0');
        put('.');
        for (int i = -1; i > exponent; --i) {
          put('0');
        }
      }
      for (int i = 0; i <= (last > exponent ? last : exponent); ++i) {
        if (exponent >= 0 && i == exponent + 1) {
          put('.');
        }
        put(i <= last ? digits[i] : '0');
      }
      return;
    }
    put(digits[0]);
    if (last > 0) {
      put('.');
      for (int i = 1; i <= last; ++i) {
        put(digits[i]);
      }
    }
    put('e');
    integer(exponent);
  }

  char buffer[capacity];
  size_t size = 0;
  int depth = 0;
  bool first[max_depth] = {true, true, true, true};
};

} // namespace nbench

#endif
