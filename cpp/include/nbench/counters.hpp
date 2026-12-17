//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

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

// The headers of perf_event_open (NBENCH_PERF, platform.hpp).
#if defined(NBENCH_PERF)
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
#endif

namespace nbench {
inline namespace NBENCH_ABI {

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
  NBENCH_API static int size();
  NBENCH_API static const char *name(int counter);
  NBENCH_API static int index(const char *name);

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
  NBENCH_API static const char *configure(const char *const *specs,
                                          int count);
  // Counts::error in words: the C library's for an errno; freestanding,
  // the same words for the errors perf_event_open and read give, else
  // "error N" (in a buffer of its own, the last such).
  NBENCH_API static const char *why(int error);

  NBENCH_API explicit Counters(bool enabled = true);
  NBENCH_API ~Counters();
  Counters(const Counters &) = delete;
  Counters &operator=(const Counters &) = delete;

  // Starts an interval: reads the counts, and nothing after.
  NBENCH_NOINLINE void start() {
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
  NBENCH_NOINLINE Counts stop() {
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
  NBENCH_API Counts counts() const;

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

  // The defaults (above).
  static const Table &defaults();
  // What configure set; no counters until it does.
  static Table &configured();
  static const Table &table();
  int counter_of(int k) const;

  // A decimal number, or 0x and a hexadecimal one, of 64 bits at most, at
  // text, which it moves past it; false when there is none.
  static bool number(const char *&text, uint64_t &value);
  // The event of spec into t, and its counter if it has none yet; nullptr,
  // or why not.
  static const char *add(Table &t, const char *spec);

#if defined(NBENCH_PERF) && defined(NBENCH_FREESTANDING)
  // glibc's strerror of the errors perf_event_open, ioctl and read give
  // (ENOSYS: a kernel without perf events, or an emulator's).
  static const char *words(int error);
#endif

#if defined(NBENCH_PERF)
  // Event k into the group whose leader is `leader` (-1: a group of its
  // own, enabled later); its descriptor, or -errno.
  static int open_event(int k, int leader);
  static void enable(int f);
  static void close_event(int f);

  // The events in one group, as many as it holds and the core schedules,
  // the rest each in a group of its own; each enabled.
  void open_events();
  // Whether the first group was on the core's counters since it was
  // enabled: one that cannot be ran no time at all.
  bool scheduled();
  void close_events();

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
  NBENCH_API Line();

  NBENCH_API Line &str(const char *key, const char *value);
  NBENCH_API Line &num(const char *key, int64_t value);
  NBENCH_API Line &real(const char *key, double value);
  // A nested object; close() ends it.
  NBENCH_API Line &open(const char *key);
  NBENCH_API Line &close();
  NBENCH_API void emit();

private:
  static constexpr size_t capacity = 4096;
  static constexpr int max_depth = 4;

  void put(char c);
  void field(const char *key);
  void quoted(const char *text);
  void unsigned_integer(uint64_t value);
  void integer(int64_t value);
  // value times 10^n, in steps that neither overflow nor lose it.
  static double scaled(double value, int n);
  // 15 significant digits, trailing zeros dropped: plain from 1e-5 to 1e15,
  // else with an exponent; null for what is not a number.
  void decimal(double value);

  char buffer[capacity];
  size_t size = 0;
  int depth = 0;
  bool first[max_depth] = {true, true, true, true};
};

} // namespace NBENCH_ABI
} // namespace nbench

#if !defined(NBENCH_LINKED)
#include "detail/counters_impl.hpp"
#endif

#endif
