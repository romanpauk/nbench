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
//       .num("instructions",
//            counts.value[nbench::Counters::index("instructions")])
//       .emit();
//
// It counts six counters (Counters), or those Counters::configure sets.
//
// Nothing here allocates, throws or uses RTTI.
#ifndef NBENCH_COUNTERS_HPP
#define NBENCH_COUNTERS_HPP

#include "platform.hpp"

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
#include <linux/perf_event.h>
#if defined(NBENCH_FREESTANDING)
#include <linux/errno.h>
#else
#include <errno.h>
#include <string.h>
#if !defined(NBENCH_RAW_SYSCALLS)
#include <sys/ioctl.h>
#include <sys/syscall.h>
#endif
#endif
#define NBENCH_PERF 1
#endif

namespace nbench {

// The most perf events Counters counts, and so the most counters.
constexpr int max_events = 16;

// What the intervals between start and stop counted, of each counter
// (Counters::name), the first Counters::size() of these.
struct Counts {
  // Each counter's count; -1 where it was not counted.
  int64_t value[max_events];
  // Of a counter not counted, why (Counters::why); else 0.
  int error[max_events];
  // Of a counter counted, the share of the time it had a hardware counter:
  // 1, or less when the kernel multiplexed it and its count is scaled from
  // that share.
  double share[max_events];
};

// Counters of the calling thread: by default six, each one event, in user
// mode, which fit the core's counters without multiplexing (cache misses
// are L2 misses on Zen): instructions, cycles, branch_misses, l1d_misses,
// l2_misses, dtlb_misses. configure() sets others: a counter is named, and
// counts one perf event or the sum of several (one of each core's PMU of a
// hybrid CPU), up to max_events in all.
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
// (Counts::error) and the others count; a counter one of whose events is
// left out is not counted, with that event's error, and one whose events
// were multiplexed has the least share of theirs. There are no software
// events: faults and CPU time come from getrusage and the thread's CPU
// clock. A thread holds a file descriptor for each event, as the kernel
// closes an event with its descriptor. Counters(false) counts nothing.
//
// On Windows it counts cycles only, as the time-stamp counter ticks the
// thread ran (QueryThreadCycleTime: kernel mode too); freestanding, perf's
// events where it has perf (NBENCH_PERF: Linux, by system calls of its own),
// else what the program's hooks count. Windows and the hooks count by name,
// a counter's events aside: the counter named cycles, and the hooks the one
// named instructions; no other.
class Counters {
public:
  // The most events, and counters.
  static constexpr int N = max_events;
  // Why a counter is not counted, besides the errno of opening its event:
  // it never had a counter, the build counts nothing, counting is off.
  static constexpr int unscheduled = -1, unavailable = -2, off = -3;
  // The longest name of a counter.
  static constexpr int max_name = 63;

  // How many counters there are, their names in order, and the index of
  // one by its name (-1: none is).
  static int size() { return table().counters; }
  static const char *name(int counter) { return table().names[counter]; }
  static int index(const char *name) {
    const Table &t = table();
    for (int c = 0; c < t.counters; ++c) {
      if (platform::equal(t.names[c], name)) {
        return c;
      }
    }
    return -1;
  }

  // Sets the counters of the process, before any Counters is made and any
  // thread started: each of `count` specs adds an event, as
  //   NAME             the default event of that name (above)
  //   NAME=TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]
  //                    the perf event of those perf_event_attr fields
  //                    (numbers decimal or 0x hex; TYPE of 32 bits) in the
  //                    modes MODES, some of u (user), k (kernel) and h
  //                    (hypervisor); u when not given
  // to the counter NAME (a-z, 0-9 and _, max_name of them at most), which
  // is there once, in the order of its first spec, and counts the sum of
  // its events. No specs: the defaults. Returns nullptr, or why the specs
  // are refused, the counters left as they were. The specs are copied.
  static const char *configure(const char *const *specs, int count) {
    Table t{};
    if (count > N) {
      return "more than 16 events";
    }
    for (int k = 0; k < count; ++k) {
      if (const char *why = add(t, specs[k])) {
        return why;
      }
    }
    configured() = t;
    return nullptr;
  }
  // Counts::error in words: the C library's for an errno; freestanding,
  // the same words for the errors perf_event_open and read give, else
  // "error N" (in a buffer of its own, the last such).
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
#if defined(NBENCH_PERF) && !defined(NBENCH_FREESTANDING)
      return strerror(error);
#elif defined(NBENCH_PERF)
      return words(error);
#else
      return "error";
#endif
    }
  }

  explicit Counters(bool enabled = true) {
    const Table &t = table();
    named = t.counters;
#if defined(NBENCH_PERF)
    events = t.events;
#else
    // one event of each counter, by its name
    events = named;
#endif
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
    cycles = nbench_cycles ? index("cycles") : -1;
    instructions = nbench_instret ? index("instructions") : -1;
    if (enabled && cycles >= 0) {
      error[cycles] = 0;
    }
    if (enabled && instructions >= 0) {
      error[instructions] = 0;
    }
#elif defined(NBENCH_WINDOWS)
    cycles = index("cycles");
    if (enabled && cycles >= 0) {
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
    if (instructions >= 0) {
      instret_at_start = nbench_instret();
    }
    if (cycles >= 0) {
      at_start = nbench_cycles();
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
    for (int k = 0; k < events; ++k) {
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
    const uint64_t c = cycles >= 0 ? nbench_cycles() : 0;
    const uint64_t i = instructions >= 0 ? nbench_instret() : 0;
    if (began && cycles >= 0) {
      total[cycles] += c - at_start;
    }
    if (began && instructions >= 0) {
      total[instructions] += i - instret_at_start;
    }
    began = false;
#elif defined(NBENCH_WINDOWS)
    const uint64_t c = platform::thread_cycles();
    if (began && cycles >= 0) {
      total[cycles] += c - at_start;
    }
    began = false;
#endif
    return counts();
  }

  // The counts of every interval so far: of an event that ran part of the
  // time, its count over the time it ran times the time it was enabled (the
  // intervals' times, not the event's whole life, as PERF_EVENT_IOC_RESET
  // would leave them); of a counter, the sum of its events', the least
  // share, or the error of the first not counted.
  Counts counts() const {
    Counts counts;
    for (int c = 0; c < N; ++c) {
      counts.value[c] = 0;
      counts.error[c] = c < named ? 0 : unavailable;
      counts.share[c] = 1;
    }
    for (int k = 0; k < events; ++k) {
      const int c = counter_of(k);
      if (counts.error[c] != 0) {
        continue;
      }
      if (error[k] != 0) {
        counts.error[c] = error[k];
      } else if (running_ns[k] == enabled_ns[k]) {
        counts.value[c] += static_cast<int64_t>(total[k]);
      } else if (running_ns[k] == 0) {
        counts.error[c] = unscheduled;
      } else {
        const double share = static_cast<double>(running_ns[k]) /
                             static_cast<double>(enabled_ns[k]);
        counts.value[c] +=
            static_cast<int64_t>(static_cast<double>(total[k]) / share);
        counts.share[c] = share < counts.share[c] ? share : counts.share[c];
      }
    }
    for (int c = 0; c < N; ++c) {
      if (counts.error[c] != 0) {
        counts.value[c] = -1;
        counts.share[c] = 0;
      }
    }
    return counts;
  }

private:
  // One perf event: the perf_event_attr fields it is, the modes it counts
  // (of user, kernel, hypervisor), and the counter it adds to.
  static constexpr unsigned user = 1, kernel = 2, hypervisor = 4;
  struct Event {
    uint32_t type;
    uint64_t config, config1, config2;
    unsigned modes;
    int counter;
  };
  // The counters and their events. Of static storage and no constructor,
  // so that it is there, zero, before any code runs.
  struct Table {
    int counters, events;
    char names[N][max_name + 1];
    Event event[N];
  };

  // The defaults, with the numbers linux/perf_event.h gives them (they are
  // the kernel's interface): of PERF_TYPE_HARDWARE (0), INSTRUCTIONS 1,
  // CPU_CYCLES 0, BRANCH_MISSES 5, CACHE_MISSES 3; of PERF_TYPE_HW_CACHE
  // (3), CACHE_L1D 0 and CACHE_DTLB 3, each with OP_READ (0) << 8 and
  // RESULT_MISS (1) << 16.
  static const Table &defaults() {
    constexpr uint64_t read_miss = uint64_t{1} << 16;
    static constexpr Table t = {
        6,
        6,
        {"instructions", "cycles", "branch_misses", "l1d_misses", "l2_misses",
         "dtlb_misses"},
        {{0, 1, 0, 0, user, 0},
         {0, 0, 0, 0, user, 1},
         {0, 5, 0, 0, user, 2},
         {3, 0 | read_miss, 0, 0, user, 3},
         {0, 3, 0, 0, user, 4},
         {3, 3 | read_miss, 0, 0, user, 5}}};
    return t;
  }
  // What configure set; no counters until it does.
  static Table &configured() {
    static Table t;
    return t;
  }
  static const Table &table() {
    return configured().counters != 0 ? configured() : defaults();
  }
  int counter_of(int k) const {
#if defined(NBENCH_PERF)
    return table().event[k].counter;
#else
    return k;
#endif
  }

  // A decimal number, or 0x and a hexadecimal one, of 64 bits at most, at
  // text, which it moves past it; false when there is none.
  static bool number(const char *&text, uint64_t &value) {
    const bool hex = text[0] == '0' && (text[1] == 'x' || text[1] == 'X');
    const uint64_t base = hex ? 16 : 10;
    text += hex ? 2 : 0;
    const char *const first = text;
    value = 0;
    for (;; ++text) {
      const char c = *text;
      uint64_t digit;
      if (c >= '0' && c <= '9') {
        digit = static_cast<uint64_t>(c - '0');
      } else if (hex && c >= 'a' && c <= 'f') {
        digit = static_cast<uint64_t>(c - 'a' + 10);
      } else if (hex && c >= 'A' && c <= 'F') {
        digit = static_cast<uint64_t>(c - 'A' + 10);
      } else {
        break;
      }
      if (value > (~uint64_t{0} - digit) / base) {
        return false;
      }
      value = value * base + digit;
    }
    return text != first;
  }
  // The event of spec into t, and its counter if it has none yet; nullptr,
  // or why not.
  static const char *add(Table &t, const char *spec) {
    char name[max_name + 1];
    int length = 0;
    const char *p = spec;
    for (; *p != '\0' && *p != '='; ++p) {
      const char c = *p;
      if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_') ||
          length == max_name) {
        return "a counter's name is of a-z, 0-9 and _, 63 at most";
      }
      name[length++] = c;
    }
    name[length] = '\0';
    if (length == 0) {
      return "a counter's name is of a-z, 0-9 and _, 63 at most";
    }
    Event event{};
    if (*p == '\0') {
      const Table &d = defaults();
      int k = 0;
      while (k < d.events && !platform::equal(d.names[k], name)) {
        ++k;
      }
      if (k == d.events) {
        return "no default event has that name: give it as NAME=TYPE:CONFIG";
      }
      event = d.event[k];
    } else {
      ++p;
      uint64_t fields[4] = {};
      int n = 0;
      while (n < 4 && number(p, fields[n])) {
        ++n;
        if (*p != ':' || n == 4) {
          break;
        }
        ++p;
      }
      const char *const form =
          "an event is TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]: numbers "
          "decimal or 0x hex, TYPE of 32 bits, MODES of u, k, h";
      if (n < 2 || fields[0] > 0xffffffffu || (*p != '\0' && *p != '/')) {
        return form;
      }
      event.type = static_cast<uint32_t>(fields[0]);
      event.config = fields[1];
      event.config1 = fields[2];
      event.config2 = fields[3];
      event.modes = *p == '/' ? 0 : user;
      if (*p == '/' && *++p == '\0') {
        return form;
      }
      for (; *p != '\0'; ++p) {
        if (*p == 'u') {
          event.modes |= user;
        } else if (*p == 'k') {
          event.modes |= kernel;
        } else if (*p == 'h') {
          event.modes |= hypervisor;
        } else {
          return form;
        }
      }
    }
    if (t.events == N) {
      return "more than 16 events";
    }
    int c = 0;
    while (c < t.counters && !platform::equal(t.names[c], name)) {
      ++c;
    }
    if (c == t.counters) {
      for (int i = 0; i <= length; ++i) {
        t.names[c][i] = name[i];
      }
      ++t.counters;
    }
    event.counter = c;
    t.event[t.events++] = event;
    return nullptr;
  }

#if defined(NBENCH_PERF) && defined(NBENCH_FREESTANDING)
  // glibc's strerror of the errors perf_event_open, ioctl and read give
  // (ENOSYS: a kernel without perf events, or an emulator's).
  static const char *words(int error) {
    switch (error) {
    case EPERM:
      return "Operation not permitted";
    case ENOENT:
      return "No such file or directory";
    case EIO:
      return "Input/output error";
    case E2BIG:
      return "Argument list too long";
    case EBADF:
      return "Bad file descriptor";
    case EACCES:
      return "Permission denied";
    case EBUSY:
      return "Device or resource busy";
    case ENODEV:
      return "No such device";
    case EINVAL:
      return "Invalid argument";
    case EMFILE:
      return "Too many open files";
    case ENOSPC:
      return "No space left on device";
    case ENOSYS:
      return "Function not implemented";
    case EOPNOTSUPP:
      return "Operation not supported";
    default:
      break;
    }
    static char text[] = "error -2147483648";
    char *at = text + 6;
    uint64_t value = static_cast<uint64_t>(error < 0 ? -int64_t{error} : error);
    if (error < 0) {
      *at++ = '-';
    }
    char digits[10];
    int n = 0;
    do {
      digits[n++] = static_cast<char>('0' + value % 10);
      value /= 10;
    } while (value != 0);
    while (n > 0) {
      *at++ = digits[--n];
    }
    *at = '\0';
    return text;
  }
#endif

#if defined(NBENCH_PERF)
  static_assert(PERF_TYPE_HARDWARE == 0 && PERF_TYPE_HW_CACHE == 3 &&
                    PERF_COUNT_HW_INSTRUCTIONS == 1 &&
                    PERF_COUNT_HW_CPU_CYCLES == 0 &&
                    PERF_COUNT_HW_BRANCH_MISSES == 5 &&
                    PERF_COUNT_HW_CACHE_MISSES == 3 &&
                    PERF_COUNT_HW_CACHE_L1D == 0 &&
                    PERF_COUNT_HW_CACHE_DTLB == 3 &&
                    PERF_COUNT_HW_CACHE_OP_READ == 0 &&
                    PERF_COUNT_HW_CACHE_RESULT_MISS == 1,
                "the defaults' numbers are perf's");

  // Event k into the group whose leader is `leader` (-1: a group of its
  // own, enabled later); its descriptor, or -errno.
  static int open_event(int k, int leader) {
    const Event &event = table().event[k];
    perf_event_attr attr{};
    attr.size = sizeof attr;
    attr.type = event.type;
    attr.config = event.config;
    attr.config1 = event.config1;
    attr.config2 = event.config2;
    if (leader < 0) {
      attr.disabled = 1;
    }
    if ((event.modes & user) == 0) {
      attr.exclude_user = 1;
    }
    if ((event.modes & kernel) == 0) {
      attr.exclude_kernel = 1;
    }
    if ((event.modes & hypervisor) == 0) {
      attr.exclude_hv = 1;
    }
    attr.read_format = PERF_FORMAT_GROUP | PERF_FORMAT_TOTAL_TIME_ENABLED |
                       PERF_FORMAT_TOTAL_TIME_RUNNING;
#if defined(NBENCH_RAW_SYSCALLS)
    return static_cast<int>(
        platform::system_call(__NR_perf_event_open, platform::address(&attr), 0,
                              -1, leader, PERF_FLAG_FD_CLOEXEC));
#else
    errno = 0;
    const int f = static_cast<int>(syscall(SYS_perf_event_open, &attr, 0, -1,
                                           leader, PERF_FLAG_FD_CLOEXEC));
    return f >= 0 ? f : -(errno != 0 ? errno : EINVAL);
#endif
  }
  static void enable(int f) {
#if defined(NBENCH_RAW_SYSCALLS)
    platform::system_call(__NR_ioctl, f, PERF_EVENT_IOC_ENABLE,
                          PERF_IOC_FLAG_GROUP);
#else
    ioctl(f, PERF_EVENT_IOC_ENABLE, PERF_IOC_FLAG_GROUP);
#endif
  }
  static void close_event(int f) {
#if defined(NBENCH_RAW_SYSCALLS)
    platform::system_call(__NR_close, f);
#else
    close(f);
#endif
  }

  // The events in one group, as many as it holds and the core schedules,
  // the rest each in a group of its own; each enabled.
  void open_events() {
    for (int most = events;; --most) {
      groups = 0;
      for (int k = 0; k < events; ++k) {
        error[k] = 0;
        if (groups > 0 && members[0] < most) {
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
          error[k] = -fd[k];
          continue;
        }
        group[k] = groups;
        slot[k] = 0;
        leader[groups] = k;
        members[groups++] = 1;
      }
      bool fits = true;
      for (int g = 0; g < groups && fits; ++g) {
        enable(fd[leader[g]]);
        // enabled first, the group has the core's counters to itself
        fits = g != 0 || members[0] == 1 || scheduled();
      }
      if (fits) {
        return;
      }
      most = members[0];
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
        close_event(f);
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
#if defined(NBENCH_RAW_SYSCALLS)
    return platform::system_call(__NR_read, f, platform::address(into),
                                 static_cast<long>(size));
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
  // the counters the hooks count, -1 for none
  int cycles, instructions;
  uint64_t at_start = 0, instret_at_start = 0;
#elif defined(NBENCH_WINDOWS)
  bool began = false;
  // the counter of cycles, -1 for none
  int cycles;
  uint64_t at_start = 0;
#endif
  // How many counters and events there are (table()).
  int named, events;
  // Of each event (on Windows and freestanding, each counter): the error it
  // was not counted with, or 0.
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
