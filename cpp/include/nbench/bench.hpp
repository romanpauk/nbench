//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// nbench harness: cases registered in static storage, run one per process by
// `nbench run`, or all at once by hand. No heap, no exceptions, no RTTI, no
// C++ library code out of line; C++17. Header-only, or a static or shared
// library (NBENCH_LINKED: platform.hpp says what each holds).
//
//   #include <nbench/bench.hpp>
//
//   static void local(nbench::State &s) {
//     const auto size = s.arg(0), batch = s.arg(1);
//     void *objects[1024];
//     for (auto _ : s) {
//       for (uint64_t i = 0; i < batch; ++i) objects[i] = malloc(size);
//       for (uint64_t i = 0; i < batch; ++i) free(objects[i]);
//       nbench::keep(objects);
//     }
//     s.operations(batch); // per iteration; reports divide by the total
//   }
//   NBENCH(local, "allocation/local", nbench::args{{16, 64}, {176, 64}},
//          nbench::threads{1, 4});
//   NBENCH_MAIN();
//
// The nbench protocol, version 4 (nbench::protocol). This comment is its
// specification: nbench (python/nbench/parsers.py, python/nbench/suites.py)
// reads what it says, and a program not built with this header may speak it
// too. nbench reads this version only: a program that says another, or none,
// is not listed and fails its runs, with an error that says so.
//
// A program answers
//   --list              the protocol line, then a line of each case (below),
//                       nothing else on stdout; exit 0
//   --run NAME          that case, as JSON lines on stdout; exit 0 when it
//                       ran, 1 when it failed or there is no such case
//   --min-time-ns N     a case has run enough once it ran N ns unpaused
//                       (default 100 ms),
//   --max-wall-ns N     or N ns of wall time, paused or not (default: no
//                       limit; nbench passes ten times the minimum time),
//   --min-iterations N  or N iterations, whatever its time,
//   --stable-ppm N      or once two spans in a row of a millisecond or more
//                       (a quarter of a shorter minimum time) agree on the
//                       time of an iteration within N parts per million: of
//                       one thread, spans of its loop; of several, attempts
//   --iterations N      exactly N iterations, not calibrated, as a case's
//                       nbench::iterations: the four above mean nothing then
//   --repetitions N     the case N times in this process, one after another
//   --no-counters       no hardware counters
//   --counter NAME[=EVENT]
//                       the counter NAME, in place of the default six
//                       (instructions, cycles, branch_misses, l1d_misses,
//                       l2_misses, dtlb_misses); once for each counter,
//                       which are reported in the order first given. NAME
//                       alone is the default of that name; EVENT is
//                       TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES], the perf
//                       event of those perf_event_attr fields (numbers
//                       decimal or 0x hex, TYPE of 32 bits) counting the
//                       modes MODES, some of u (user), k (kernel) and h
//                       (hypervisor), u when not given. A NAME given again
//                       adds an event to it, which counts their sum (one
//                       for each core's PMU of a hybrid CPU). NAME is of
//                       a-z, 0-9 and _, 63 at most, and not a key the
//                       harness reports itself; 16 events at most; not
//                       with --no-counters. On Windows and freestanding
//                       without perf (but on Linux by system calls of its
//                       own) EVENT means nothing: the counter named cycles
//                       is counted as the default (Windows: below), and
//                       freestanding instructions too; no other
//   --cpus LIST         the process runs on these CPUs only (N or N-M, by
//                       commas: 0-3,8), pinned before any case runs; on
//                       Windows of one processor group (a system of several
//                       is refused). When it cannot be: a line saying why on
//                       stderr, with --run the protocol line and the case's
//                       error line, exit 1. nbench passes it to a program
//                       taskset does not reach (a Windows program run from
//                       WSL)
//   --filter TEXT       without --run: every case whose name contains TEXT,
//                       in this process, as a table on stdout,
//   --json              or as JSON lines
// Any other argument, one without its value, a number of more than 64 bits
// or a --counter it cannot take: a line naming it (and why) and the usage
// on stderr, exit 2. A case of one
// thread calibrates within its loop, in one attempt; one of several threads,
// whose threads run the same iterations, in attempts of more iterations each
// until one has run enough, or the next would not fit the wall time left,
// which is reported.
//
// Case names are NAME/ARG.../threads:N, as Google Benchmark forms them;
// threads:N only when the case gives threads.
//
// Lines of --list, --run and --json, a JSON object each:
//   {"protocol": 4}
//       first: the version the program speaks
//   {"case": NAME, "file": FILE, "line": N}
//       of --list, a case, in the order registered: the file and line of its
//       registration, __FILE__ and __LINE__ of its NBENCH (of one over
//       several lines, GCC's first line, Clang's last), which every
//       instance of it has
//   {"context": KEY, "value": TEXT}
//       what the NBENCH_CONTEXT hooks report (the variant's identity), before
//       any case
//   {"case": NAME, "repetition": K, "threads": N, "iterations": N,
//    "operations": N, "ns": N, "per_op": {KEY: TOTAL}, "values": {KEY: X},
//    "uncounted": {EVENT: TEXT}, "scaled": {EVENT: X}}
//       a result. repetition: 0, 1 ... of --repetitions over 1, else none.
//       iterations: the most any thread ran (fewer than planned when it left
//       its loop early); operations: of every thread; ns: wall time from the
//       first thread's start to the last one's finish, or the longest
//       State::set_ns. per_op: totals of every thread, which nbench divides
//       by operations: the counters (--counter) that every thread counted,
//       minor_faults and cpu_ns where known, and the case's own (State::add).
//       On Windows the counters are cycles only, the time-stamp counter's
//       ticks while the thread ran, kernel mode included; cpu_ns is those
//       ticks at the counter's rate; minor_faults are not known (Windows
//       counts a process's faults, hard ones among them, not a thread's).
//       values, kept as they are: rss_kb and peak_rss_kb where known, and
//       the case's own (State::counter). uncounted, when a counter was not
//       counted (but not of --no-counters): why, of the first thread that did
//       not count it (the C library's words for the errno of opening it,
//       which a freestanding build has of its own, that it never had a
//       hardware counter, or that the platform does not count it; of a
//       counter of several events, of the first not counted), once.
//       scaled, when a counter had a hardware counter only part of the time
//       (the kernel multiplexed it): that share of the time, of the thread
//       and event that had least, its count scaled from it.
//   {"case": NAME/SUB, "parent": NAME, "repetition": K, "values": {KEY: X}}
//       the values of a sub-case (State::counter(sub, ...)), a case of its
//       own, right after its case's result; repetition as there
//   {"case": NAME, "repetition": K, "error": TEXT}
//       the case failed, or there is no such case; repetition as above
// Integers are integers; a value is a decimal of up to 15 significant
// digits, null when it is not a number.
// A case's own key is none of the harness's keys above, nor of those nbench
// reads a result into (detail::reserved); nor is a key of State::add one of
// State::counter. A case whose key is fails with an error naming the key.
#ifndef NBENCH_BENCH_HPP
#define NBENCH_BENCH_HPP

#include "counters.hpp"

#include <initializer_list>
#include <type_traits>
#if !defined(NBENCH_FREESTANDING)
#include <atomic>
#endif

namespace nbench {
inline namespace NBENCH_ABI {

// The version of the protocol this header speaks.
constexpr int protocol = NBENCH_PROTOCOL;

constexpr int max_args = 4;
constexpr int max_rows = 64;
constexpr int max_thread_counts = 16;
constexpr int max_threads = 1024;
constexpr int max_user = 32;
constexpr size_t max_name = 256;

#if defined(NBENCH_FREESTANDING)
// One thread: plain values with the interface the harness uses.
template <class T> struct Atomic {
  T v{};
  T load() const { return v; }
  void store(T x) { v = x; }
  T fetch_add(T x) {
    T old = v;
    v = static_cast<T>(v + x);
    return old;
  }
  bool compare_exchange_weak(T &expected, T desired) {
    if (v == expected) {
      v = desired;
      return true;
    }
    expected = v;
    return false;
  }
};
#else
template <class T> using Atomic = std::atomic<T>;
#endif

// Keeps the compiler from dropping a value or the work that made it.
template <class T> inline void keep(T &value) {
  if constexpr (std::is_trivially_copyable<T>::value &&
                sizeof(T) <= sizeof(void *)) {
    asm volatile("" : "+r,m"(value) : : "memory");
  } else {
    asm volatile("" : "+m"(value) : : "memory");
  }
}
template <class T> inline void keep(const T &value) {
  if constexpr (std::is_trivially_copyable<T>::value &&
                sizeof(T) <= sizeof(void *)) {
    asm volatile("" : : "r,m"(value) : "memory");
  } else {
    asm volatile("" : : "m"(value) : "memory");
  }
}
// Makes every write so far visible to the compiler as used.
inline void clobber() { asm volatile("" : : : "memory"); }

// Case options.
struct args {
  uint64_t row[max_rows][max_args] = {};
  int width[max_rows] = {};
  int rows = 0;
  args() = default;
  args(std::initializer_list<std::initializer_list<uint64_t>> list) {
    for (const auto &values : list) {
      if (rows == max_rows) {
        break;
      }
      for (uint64_t v : values) {
        if (width[rows] < max_args) {
          row[rows][width[rows]++] = v;
        }
      }
      ++rows;
    }
  }
};

struct threads {
  int count[max_thread_counts] = {};
  int n = 0;
  threads() = default;
  threads(std::initializer_list<int> list) {
    for (int t : list) {
      if (n < max_thread_counts && t > 0 && t <= max_threads) {
        count[n++] = t;
      }
    }
  }
};

// Exactly this many iterations, without calibration (long single runs).
struct iterations {
  uint64_t n;
};

// Names of the arguments, in order: a named one shows as NAME:VALUE in the
// case's name. A case that starts its own threads names their count
// "threads", so that nbench places it on enough cores.
struct arg_names {
  const char *name[max_args] = {};
  arg_names() = default;
  arg_names(std::initializer_list<const char *> list) {
    int n = 0;
    for (const char *s : list) {
      if (n < max_args) {
        name[n++] = s;
      }
    }
  }
};

class State;
using Function = void (*)(State &);

struct Case {
  Function function;
  const char *name;
  // where it is registered: NBENCH's __FILE__ and __LINE__
  const char *file;
  int line;
  args arguments;
  threads thread_counts;
  arg_names names;
  bool explicit_threads = false;
  uint64_t fixed = 0;
  Case *next = nullptr;

  template <class... Options>
  Case(const char *at, int line_at, Function f, const char *n,
       const Options &...options)
      : function(f), name(n), file(at), line(line_at) {
    (apply(options), ...);
    link();
  }

private:
  void apply(const args &a) { arguments = a; }
  void apply(const threads &t) {
    thread_counts = t;
    explicit_threads = true;
  }
  void apply(const iterations &i) { fixed = i.n; }
  void apply(const arg_names &n) { names = n; }
  NBENCH_API void link();
};

// What the program reports about itself before a case runs, as
// {"context": key, "value": text}: the variant's identity, for
// Variant.verify. A hook that returns false stops the program, --list too,
// so that a program that cannot run in an environment does not list cases.
class Context {
public:
  enum Mode { quiet, text, json_lines };
  explicit Context(Mode m) : mode(m) {}
  NBENCH_API bool put(const char *key, const char *value);

private:
  Mode mode;
};

using ContextFunction = bool (*)(Context &);

struct ContextHook {
  ContextFunction function;
  ContextHook *next = nullptr;
  NBENCH_API explicit ContextHook(ContextFunction f);
};

// One case with one row of arguments and one thread count.
struct Instance {
  const Case *c = nullptr;
  int row = -1;
  int thread_count = 1;

  uint64_t arg(int i) const {
    return row >= 0 && i >= 0 && i < c->arguments.width[row]
               ? c->arguments.row[row][i]
               : 0;
  }
  NBENCH_API void name(char *out) const;
};

// When a case has run enough: once it ran min_time_ns unpaused, or
// max_wall_ns of wall time (0: no limit), or min_iterations; or, with
// stable, once two spans in a row of at least a millisecond agree on the
// time of an iteration within that fraction.
struct Limits {
  uint64_t min_time_ns = 100000000;
  uint64_t max_wall_ns = 0;
  uint64_t min_iterations = 0;
  double stable = 0;
};

// The one policy of both ways a case runs (Limits): a case of one thread
// asks it at points of its loop, of what it ran so far, its spans the parts
// between the points stable compares; a case of several threads after each
// attempt, of that attempt, a span of its own.
class Policy {
public:
  explicit Policy(const Limits &l) : limits(l) {}

  // Of what ran so far: its unpaused time, its wall time, its iterations.
  NBENCH_NOINLINE bool enough(uint64_t measured, uint64_t wall,
                              uint64_t done) {
    if (measured >= limits.min_time_ns ||
        (limits.max_wall_ns != 0 && wall >= limits.max_wall_ns) ||
        (limits.min_iterations != 0 && done >= limits.min_iterations)) {
      return true;
    }
    if (limits.stable > 0 && done > span_start &&
        measured - span_ns >= steady_span()) {
      const double rate = static_cast<double>(measured - span_ns) /
                          static_cast<double>(done - span_start);
      const double change =
          rate > rate_before ? rate - rate_before : rate_before - rate;
      if (rate_before > 0 && change <= limits.stable * rate_before) {
        return true;
      }
      rate_before = rate;
      span_ns = measured;
      span_start = done;
    }
    return false;
  }
  // Of an attempt, which starts from nothing: its time, the wall time since
  // the first attempt, its iterations.
  bool attempt(uint64_t ns, uint64_t wall, uint64_t iterations) {
    span_ns = 0;
    span_start = 0;
    return enough(ns, wall, iterations);
  }

  const Limits &limits;

private:
  // The least time of a span whose time per iteration stable compares: a
  // millisecond, or a quarter of a shorter minimum time.
  uint64_t steady_span() const {
    const uint64_t quarter = limits.min_time_ns / 4;
    return quarter < 1000000 ? quarter : 1000000;
  }

  // The span stable compares the time of starts here.
  uint64_t span_ns = 0, span_start = 0;
  double rate_before = 0;
};

// One attempt at a case: every thread's share of it.
struct Run {
  const Instance *instance;
  // The iterations every thread runs; of a run that calibrates within its
  // loop (policy), those it ran, once it ran them.
  uint64_t iterations;
  Policy *policy;
  int thread_count;
  bool counting;
  Atomic<int> arrived;
  // ran: the most iterations a thread ran.
  Atomic<uint64_t> start, stop, operations, manual, ran;
  Atomic<int> has_manual;
  // Of each counter: 0 when every thread counted it, else why one did not
  // (Counters::why); the least share of the time a thread's had a counter,
  // in millionths.
  Atomic<int> uncounted[Counters::N];
  Atomic<uint64_t> share[Counters::N];
  Atomic<int64_t> totals[Counters::N], faults, cpu_ns;
  Atomic<int> faults_missing, cpu_missing;
  Atomic<const char *> error;
  Atomic<int> lock;
  struct Sum {
    const char *name;
    Atomic<int64_t> total;
  } sums[max_user];
  struct Value {
    const char *sub;
    const char *name;
    double value;
  } values[max_user];
  int sum_count = 0, value_count = 0;

  NBENCH_API Run(const Instance *i, uint64_t n, bool count,
                 Policy *within = nullptr);

  NBENCH_API void fail(const char *message);
  NBENCH_API void acquire();
  NBENCH_API void release();
  void least(Atomic<uint64_t> &cell, uint64_t value) {
    uint64_t seen = cell.load();
    while (value < seen && !cell.compare_exchange_weak(seen, value)) {
    }
  }
  void most(Atomic<uint64_t> &cell, uint64_t value) {
    uint64_t seen = cell.load();
    while (value > seen && !cell.compare_exchange_weak(seen, value)) {
    }
  }
  // Waits until every thread has arrived. A thread that fails before its
  // loop still arrives (State::complete), and threads that never started
  // are counted in by attempt().
  NBENCH_API void barrier();
};

class State {
public:
  struct End {};
  class Iterator {
  public:
    struct Value {};
    explicit Iterator(State *s) : state(s) {}
    Iterator(const Iterator &) = delete;
    Iterator &operator=(const Iterator &) = delete;
    // A loop left early (break) ends here, so that what the case does after
    // it is not measured.
    NBENCH_ALWAYS_INLINE ~Iterator() {
      if (!state->finished) {
        state->finish();
      }
    }
    // begin() started the loop: only whether another iteration runs.
    NBENCH_ALWAYS_INLINE bool operator!=(End) { return state->more(); }
    void operator++() {}
    Value operator*() const { return Value(); }

  private:
    State *state;
  };

  State(Run &r, int i)
      : run(r), index(i), within(r.policy != nullptr), counters(r.counting) {}
  State(const State &) = delete;
  State &operator=(const State &) = delete;

  // The case's arguments, threads and iterations.
  uint64_t arg(int i) const { return run.instance->arg(i); }
  int threads() const { return run.thread_count; }
  int thread_index() const { return index; }
  // Known before the loop when the case has fixed iterations or several
  // threads; else, as the harness calibrates within the loop, once the loop
  // ended. After the loop, those this thread ran: fewer when it left the
  // loop early.
  uint64_t iterations() const { return finished ? ran : run.iterations; }

  // Operations per iteration of this thread (1 by default); reports give
  // time and counters per operation over all threads.
  void operations(uint64_t per_iteration) { per_iteration_ops = per_iteration; }
  // This thread's operations in all, in place of per iteration.
  void total_operations(uint64_t total) {
    total_ops = total;
    has_total = true;
  }
  // A count summed over threads and reported per operation.
  NBENCH_API void add(const char *name, int64_t value);
  // A value reported as it is (a percentile, a size); the last one set wins.
  void counter(const char *name, double value) {
    counter(nullptr, name, value);
  }
  // A value of a sub-case: the case NAME/SUB in the results, of its own (the
  // malloc and the free of a latency case).
  NBENCH_API void counter(const char *sub, const char *name, double value);
  // Counts of threads the case starts itself, each with Counters of its own,
  // and their minor faults (negative: unknown); an event one of them could
  // not count (-1) is left out of the report, which says why.
  NBENCH_API void add_counts(const Counts &counts, int64_t more_faults);
  // This thread's own measure of its time; the run's time is then the
  // longest any thread set.
  void set_ns(uint64_t ns) {
    run.most(run.manual, ns);
    run.has_manual.store(1);
  }
  // Stops this thread's clock and counters, for work of an iteration the
  // case does not measure (making the objects the measured part uses up);
  // resume() starts them again. A case that pauses is timed by the time it
  // ran unpaused, as set_ns times it. A pause and resume cost a few system
  // calls (reading the counters, the thread's CPU time and faults: a few
  // microseconds, not measured), and the counters count their two clock
  // reads (restart), so a case pauses once for a batch of operations, not
  // for each.
  NBENCH_NOINLINE void pause() {
    if (!started || finished || paused) {
      return;
    }
    paused = true;
    const uint64_t now = platform::now_ns();
    counters.stop();
    measured_ns += now - since;
    collect();
  }
  NBENCH_NOINLINE void resume() {
    if (!paused) {
      return;
    }
    paused = false;
    has_paused = true;
    restart();
  }
  // Fails the case with a message that lives as long as the program (a
  // literal); return from the case after it.
  void fail(const char *message) { run.fail(message); }
  bool failed() const { return run.error.load() != nullptr; }

  NBENCH_ALWAYS_INLINE Iterator begin() {
    start();
    return Iterator(this);
  }
  End end() { return End(); }

  // The loop as a condition: while (s.keep_running()) { ... }
  NBENCH_ALWAYS_INLINE bool keep_running() { return next(); }

  // Whether another iteration runs: of the iterations of the run, or, as
  // the harness calibrates within the loop, until it ran enough.
  NBENCH_ALWAYS_INLINE bool next() {
    if (!started) {
      start();
    }
    return more();
  }
  // next() of a loop that started: one loop of fixed iterations and of
  // those it calibrates, the same instructions an iteration, so that counts
  // of the two compare. Fixed iterations check once, at their end.
  NBENCH_ALWAYS_INLINE bool more() {
    if (done != check || !enough()) {
      ++done;
      return true;
    }
    if (!finished) {
      finish();
    }
    return false;
  }

  // After the case returns: its operations, and a barrier for a case that
  // never ran its loop, so the other threads are not left waiting.
  NBENCH_API void complete();

private:
  // Whether a run that calibrates within its loop ran enough (Policy); if
  // not, when it checks next: as near as the time per iteration so far puts
  // the minimum time, or the wall time per iteration the maximum wall time,
  // at most twice as many iterations as it ran.
  NBENCH_ALWAYS_INLINE bool enough() {
    if (!within || failed()) {
      return true;
    }
    const uint64_t now = platform::now_ns();
    const uint64_t measured = measured_ns + (paused ? 0 : now - since);
    const uint64_t wall = now - wall_start;
    const Limits &limits = run.policy->limits;
    if (done != 0 && run.policy->enough(measured, wall, done)) {
      return true;
    }
    uint64_t step = done != 0 ? done : 1;
    // Not yet enough, so measured is below the minimum time and wall below
    // the maximum.
    auto nearer = [&](uint64_t limit, uint64_t so_far) {
      if (done == 0 || so_far == 0) {
        return;
      }
      const double rest = static_cast<double>(limit - so_far) *
                          static_cast<double>(done) /
                          static_cast<double>(so_far);
      if (rest < static_cast<double>(step)) {
        step = rest < 1 ? 1 : static_cast<uint64_t>(rest);
      }
    };
    nearer(limits.min_time_ns, measured);
    if (limits.max_wall_ns != 0) {
      nearer(limits.max_wall_ns, wall);
    }
    check = done + step;
    return false;
  }

  NBENCH_NOINLINE void start() {
    started = true;
    // fixed iterations end at their count; a calibrating loop checks at
    // its first iteration
    check = within || failed() ? 0 : run.iterations;
    wall_start = platform::now_ns();
    run.barrier();
    if (failed()) {
      check = 0;
    }
    restart();
    run.least(run.start, since);
  }
  // Starts this thread's counters and clock, the clock last, as pause()
  // reads it first: the time is of the case and the clock reads, not of
  // the system call that reads the counters (a microsecond or more); the
  // counters count the clock reads (some 80 instructions each, in user
  // mode), as one has to be within the other. That is not subtracted: it is
  // the host's, and small but for a case that pauses for each operation.
  // The faults and processor time, system calls themselves, are read
  // outside both.
  NBENCH_NOINLINE void restart() {
    faults = platform::minor_faults();
    cpu = platform::thread_cpu_ns();
    counters.start();
    since = platform::now_ns();
  }
  // Ends the loop: at its end, where it was left, or after the case.
  NBENCH_NOINLINE void finish() {
    const uint64_t now = platform::now_ns();
    if (!paused) {
      counters.stop();
      collect();
    }
    tally(counters.counts());
    finished = true;
    run.most(run.stop, now);
    if (paused) {
      // A case that ends paused measured nothing since.
      set_ns(measured_ns);
    } else if (has_paused) {
      set_ns(measured_ns + (now - since));
    }
    ran = done;
    if (run.policy != nullptr) {
      run.iterations = done;
    }
    run.most(run.ran, ran);
  }
  // Adds this thread's processor time and faults since it last restarted.
  NBENCH_API void collect();
  // Adds counts to the run's: an event not counted, the first reason why;
  // one counted part of the time, the least share.
  NBENCH_API void tally(const Counts &counts);

  Run &run;
  int index;
  // Whether the run calibrates within the loop (run.policy), kept here so
  // that its check reads one byte for it, not two pointers.
  bool within;
  // The iterations this thread ran, once its loop ended.
  uint64_t ran = 0;
  uint64_t per_iteration_ops = 1, total_ops = 0;
  uint64_t since = 0, measured_ns = 0, wall_start = 0;
  // The iterations it ran and the one it checks at next: of fixed
  // iterations, their count.
  uint64_t done = 0, check = 0;
  int64_t faults = 0, cpu = 0;
  bool started = false, finished = false, has_total = false;
  bool paused = false, has_paused = false;
  // Last, so that what the loop reads (done, check, started) is near
  // the start of the State and its loop's instructions short.
  Counters counters;
};

// Runs the cases as the arguments say (the protocol, above): NBENCH_MAIN's
// main calls it, by entry.
NBENCH_API int main(int argc, char **argv);

// Latency of single calls: buckets of eight per power of two, so a quantile
// is within 12.5% of the value; the maximum is exact. 4 KiB, no heap.
class Histogram {
public:
  void add(uint64_t value) {
    ++buckets[bucket(value)];
    max = value > max ? value : max;
    ++count;
  }
  // The upper bound of the bucket that holds quantile q, at most the
  // maximum.
  NBENCH_API uint64_t quantile(double q) const;
  uint64_t maximum() const { return max; }
  uint64_t samples() const { return count; }

  // p50, p99, p99.9, p99.99 and the maximum, in nanoseconds (ticks over
  // ticks_per_ns), as the values p50_ns ... max_ns of the sub-case `sub` of
  // the case: latency/malloc. sub must live as long as the program.
  NBENCH_API void report(State &state, const char *sub,
                         double ticks_per_ns) const;

private:
  static constexpr size_t size = 512;
  static size_t bucket(uint64_t value) {
    if (value < 8) {
      return static_cast<size_t>(value);
    }
    const unsigned top = 63U - static_cast<unsigned>(__builtin_clzll(value));
    return (top - 2) * 8 + static_cast<size_t>((value >> (top - 3)) & 7);
  }
  static uint64_t upper(size_t b);
  uint64_t buckets[size] = {};
  uint64_t max = 0, count = 0;
};

// platform::ticks() per nanosecond, measured once over 20 ms (by each of
// threads that ask at once, all of which store about the same).
NBENCH_API double ticks_per_ns();

using platform::ticks;

} // namespace NBENCH_ABI
} // namespace nbench

#define NBENCH_CONCAT2(a, b) a##b
#define NBENCH_CONCAT(a, b) NBENCH_CONCAT2(a, b)
// NBENCH(function, "name", options...): a Case of this file and line; a
// template with commas goes in parentheses, NBENCH((f<int, long>),
// "f<int, long>").
namespace nbench {
inline namespace NBENCH_ABI {

// Where main's frame is placed in a page of the stack: the environment, the
// program's path and its arguments are on the stack above main's frame (on
// Linux; address randomization off, nothing else moves it), so a byte more
// of any would move every frame of the main thread, and a case whose work
// follows where its stack is in a cache line or a page (a buffer aligned on
// the way, an access 4 KiB from another) would count other instructions.
constexpr uintptr_t stack_page = 4096;
constexpr uintptr_t stack_offset = 0x100;

// The program's entry (NBENCH_MAIN): main's frame moved down to stack_offset
// in a page, whatever is above it, then main called through a pointer, so
// that it is not inlined into this frame, whose locals stay above the room
// made. Threads the harness or a case starts have stacks of their own, which
// nothing of the process's size moves.
NBENCH_API int entry(int argc, char **argv);

} // namespace NBENCH_ABI
} // namespace nbench

#define NBENCH(function, ...)                                                  \
  static ::nbench::Case NBENCH_CONCAT(nbench_case_, __LINE__)(                 \
      __FILE__, __LINE__, function, __VA_ARGS__)
// NBENCH_CONTEXT(+[](nbench::Context &c) { return c.put("key", "value"); });
#define NBENCH_CONTEXT(function)                                               \
  static ::nbench::ContextHook NBENCH_CONCAT(nbench_context_, __LINE__)(       \
      function)
// A freestanding program's main is a function like any other, which Clang
// names as C++ does: C linkage keeps its name main.
#if defined(NBENCH_FREESTANDING)
#define NBENCH_MAIN_LINKAGE extern "C"
#else
#define NBENCH_MAIN_LINKAGE
#endif
#define NBENCH_MAIN()                                                          \
  NBENCH_MAIN_LINKAGE int main(int argc, char **argv) {                        \
    return ::nbench::entry(argc, argv);                                        \
  }                                                                            \
  static_assert(true, "")

#if !defined(NBENCH_LINKED)
#include "detail/bench_impl.hpp"
#endif

#endif
