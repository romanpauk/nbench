// nbench harness: cases registered in static storage, run one per process by
// `nbench run`, or all at once by hand. No heap, no exceptions, no RTTI, no
// C++ library code out of line; C++17.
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
// The nbench protocol, version 3 (nbench::protocol). This comment is its
// specification: nbench (nbench/parsers.py, nbench/suites.py) reads what it
// says, and a program not built with this header may speak it too. nbench
// reads this version only: a program that says another, or none, fails its
// runs with an error that says so.
//
// A program answers
//   --list              the case names, one per line, nothing else on
//                       stdout; exit 0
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
// Lines of --run and --json, a JSON object each:
//   {"protocol": 3}
//       first: the version the program speaks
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

// The version of the protocol this header speaks.
constexpr int protocol = 3;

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
  args arguments;
  threads thread_counts;
  arg_names names;
  bool explicit_threads = false;
  uint64_t fixed = 0;
  Case *next = nullptr;

  template <class... Options>
  Case(Function f, const char *n, const Options &...options)
      : function(f), name(n) {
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
  void link();
};

inline Case *first_case = nullptr;
inline Case *last_case = nullptr;

inline void Case::link() {
  if (last_case != nullptr) {
    last_case->next = this;
  } else {
    first_case = this;
  }
  last_case = this;
}

// What the program reports about itself before a case runs, as
// {"context": key, "value": text}: the variant's identity, for
// Variant.verify. A hook that returns false stops the program, --list too,
// so that a program that cannot run in an environment does not list cases.
class Context {
public:
  enum Mode { quiet, text, json_lines };
  explicit Context(Mode m) : mode(m) {}
  bool put(const char *key, const char *value) {
    if (mode == quiet) {
      return true;
    }
    if (mode == json_lines) {
      Line().str("context", key).str("value", value).emit();
    } else {
      platform::write_error(key, platform::length(key));
      platform::write_error(": ", 2);
      platform::write_error(value, platform::length(value));
      platform::write_error("\n", 1);
    }
    return true;
  }

private:
  Mode mode;
};

using ContextFunction = bool (*)(Context &);

struct ContextHook {
  ContextFunction function;
  ContextHook *next = nullptr;
  explicit ContextHook(ContextFunction f);
};

inline ContextHook *first_hook = nullptr;
inline ContextHook *last_hook = nullptr;

inline ContextHook::ContextHook(ContextFunction f) : function(f) {
  if (last_hook != nullptr) {
    last_hook->next = this;
  } else {
    first_hook = this;
  }
  last_hook = this;
}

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
  void name(char *out) const {
    size_t n = 0;
    auto put = [&](const char *text) {
      for (; *text != '\0' && n + 1 < max_name; ++text) {
        out[n++] = *text;
      }
    };
    auto number = [&](uint64_t value) {
      char digits[21];
      int k = 0;
      do {
        digits[k++] = static_cast<char>('0' + value % 10);
        value /= 10;
      } while (value != 0);
      char text[21];
      for (int i = 0; i < k; ++i) {
        text[i] = digits[k - 1 - i];
      }
      text[k] = '\0';
      put(text);
    };
    put(c->name);
    if (row >= 0) {
      for (int i = 0; i < c->arguments.width[row]; ++i) {
        put("/");
        if (c->names.name[i] != nullptr) {
          put(c->names.name[i]);
          put(":");
        }
        number(c->arguments.row[row][i]);
      }
    }
    if (c->explicit_threads) {
      put("/threads:");
      number(static_cast<uint64_t>(thread_count));
    }
    out[n] = '\0';
  }
};

// Every instance of every case, in order; visit returns false to stop.
template <class Visit> inline void each_instance(Visit visit) {
  for (const Case *c = first_case; c != nullptr; c = c->next) {
    const int rows = c->arguments.rows > 0 ? c->arguments.rows : 1;
    const int counts = c->explicit_threads ? c->thread_counts.n : 1;
    for (int r = 0; r < rows; ++r) {
      for (int t = 0; t < counts; ++t) {
        Instance instance;
        instance.c = c;
        instance.row = c->arguments.rows > 0 ? r : -1;
        instance.thread_count =
            c->explicit_threads ? c->thread_counts.count[t] : 1;
        if (!visit(instance)) {
          return;
        }
      }
    }
  }
}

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
  bool enough(uint64_t measured, uint64_t wall, uint64_t done) {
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

  Run(const Instance *i, uint64_t n, bool count, Policy *within = nullptr)
      : instance(i), iterations(n), policy(within),
        thread_count(i->thread_count), counting(count) {
    arrived.store(0);
    start.store(~uint64_t{0});
    stop.store(0);
    operations.store(0);
    manual.store(0);
    ran.store(0);
    has_manual.store(0);
    faults.store(0);
    cpu_ns.store(0);
    faults_missing.store(0);
    cpu_missing.store(0);
    error.store(nullptr);
    lock.store(0);
    for (int k = 0; k < Counters::N; ++k) {
      uncounted[k].store(count ? 0 : Counters::off);
      share[k].store(1000000);
      totals[k].store(0);
    }
    for (auto &sum : sums) {
      sum.name = nullptr;
      sum.total.store(0);
    }
  }

  void fail(const char *message) {
    const char *none = nullptr;
    while (!error.compare_exchange_weak(none, message) && none == nullptr) {
    }
  }
  void acquire() {
    int open = 0;
    while (!lock.compare_exchange_weak(open, 1)) {
      open = 0;
      platform::pause_briefly();
    }
  }
  void release() { lock.store(0); }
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
  void barrier() {
    arrived.fetch_add(1);
    for (unsigned spins = 0; arrived.load() < thread_count; ++spins) {
      if (spins < 4096) {
        platform::pause_briefly();
      } else {
        platform::yield();
      }
    }
  }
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
    ~Iterator() {
      if (!state->finished) {
        state->finish();
      }
    }
    // begin() started the loop: only whether another iteration runs.
    bool operator!=(End) { return state->more(); }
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
  void add(const char *name, int64_t value) {
    run.acquire();
    int k = 0;
    while (k < run.sum_count && !platform::equal(run.sums[k].name, name)) {
      ++k;
    }
    if (k == run.sum_count && k < max_user) {
      run.sums[k].name = name;
      ++run.sum_count;
    }
    run.release();
    if (k < max_user) {
      run.sums[k].total.fetch_add(value);
    }
  }
  // A value reported as it is (a percentile, a size); the last one set wins.
  void counter(const char *name, double value) {
    counter(nullptr, name, value);
  }
  // A value of a sub-case: the case NAME/SUB in the results, of its own (the
  // malloc and the free of a latency case).
  void counter(const char *sub, const char *name, double value) {
    run.acquire();
    int k = 0;
    while (k < run.value_count &&
           !(platform::equal(run.values[k].name, name) &&
             (run.values[k].sub == sub ||
              (run.values[k].sub != nullptr && sub != nullptr &&
               platform::equal(run.values[k].sub, sub))))) {
      ++k;
    }
    if (k == run.value_count && k < max_user) {
      run.values[k].sub = sub;
      run.values[k].name = name;
      ++run.value_count;
    }
    if (k < max_user) {
      run.values[k].value = value;
    }
    run.release();
  }
  // Counts of threads the case starts itself, each with Counters of its own,
  // and their minor faults (negative: unknown); an event one of them could
  // not count (-1) is left out of the report, which says why.
  void add_counts(const Counts &counts, int64_t more_faults) {
    tally(counts);
    if (more_faults < 0) {
      run.faults_missing.store(1);
    } else {
      run.faults.fetch_add(more_faults);
    }
  }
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
  void pause() {
    if (!started || finished || paused) {
      return;
    }
    paused = true;
    const uint64_t now = platform::now_ns();
    counters.stop();
    measured_ns += now - since;
    collect();
  }
  void resume() {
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

  Iterator begin() {
    start();
    return Iterator(this);
  }
  End end() { return End(); }

  // The loop as a condition: while (s.keep_running()) { ... }
  bool keep_running() { return next(); }

  // Whether another iteration runs: of the iterations of the run, or, as
  // the harness calibrates within the loop, until it ran enough.
  bool next() {
    if (!started) {
      start();
    }
    return more();
  }
  // next() of a loop that started: one loop of fixed iterations and of
  // those it calibrates, the same instructions an iteration, so that counts
  // of the two compare. Fixed iterations check once, at their end.
  bool more() {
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
  void complete() {
    if (!started) {
      if (!failed()) {
        run.fail("the case did not run its loop");
      }
      run.barrier();
      return;
    }
    if (!finished) {
      finish();
    }
    run.operations.fetch_add(has_total ? total_ops : ran * per_iteration_ops);
  }

private:
  // Whether a run that calibrates within its loop ran enough (Policy); if
  // not, when it checks next: as near as the time per iteration so far puts
  // the minimum time, or the wall time per iteration the maximum wall time,
  // at most twice as many iterations as it ran.
  bool enough() {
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

  void start() {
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
  void restart() {
    faults = platform::minor_faults();
    cpu = platform::thread_cpu_ns();
    counters.start();
    since = platform::now_ns();
  }
  // Ends the loop: at its end, where it was left, or after the case.
  void finish() {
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
  void collect() {
    const int64_t cpu_now = platform::thread_cpu_ns();
    const int64_t faults_now = platform::minor_faults();
    if (faults < 0 || faults_now < 0) {
      run.faults_missing.store(1);
    } else {
      run.faults.fetch_add(faults_now - faults);
    }
    if (cpu < 0 || cpu_now < 0) {
      run.cpu_missing.store(1);
    } else {
      run.cpu_ns.fetch_add(cpu_now - cpu);
    }
  }
  // Adds counts to the run's: an event not counted, the first reason why;
  // one counted part of the time, the least share.
  void tally(const Counts &counts) {
    for (int k = 0; k < Counters::size(); ++k) {
      if (counts.value[k] < 0) {
        if (run.uncounted[k].load() == 0) {
          run.uncounted[k].store(counts.error[k] != 0 ? counts.error[k]
                                                      : Counters::unavailable);
        }
      } else {
        run.totals[k].fetch_add(counts.value[k]);
        run.least(run.share[k],
                  static_cast<uint64_t>(counts.share[k] * 1e6 + 0.5));
      }
    }
  }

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

namespace detail {

inline void execute(Run &run, int index) {
  State state(run, index);
  run.instance->c->function(state);
  state.complete();
}

struct Slot {
  Run *run = nullptr;
  int index = 0;
  platform::Thread thread;
};

inline Slot slots[max_threads];

inline void *thread_entry(void *argument) {
  Slot *slot = static_cast<Slot *>(argument);
  execute(*slot->run, slot->index);
  return nullptr;
}

// Runs every thread of an attempt; the calling thread is thread 0.
inline void attempt(Run &run) {
  int started = 1;
  for (; started < run.thread_count; ++started) {
    Slot &slot = slots[started];
    slot.run = &run;
    slot.index = started;
    if (!slot.thread.start(thread_entry, &slot)) {
      run.fail("cannot start a thread");
      run.arrived.fetch_add(run.thread_count - started);
      break;
    }
  }
  execute(run, 0);
  for (int k = 1; k < started; ++k) {
    slots[k].thread.join();
  }
}

inline uint64_t elapsed(const Run &run) {
  if (run.has_manual.load() != 0) {
    return run.manual.load();
  }
  const uint64_t a = run.start.load(), b = run.stop.load();
  return b > a ? b - a : 0;
}

// Text for the table of a run by hand.
class Text {
public:
  Text &add(const char *text) {
    for (; *text != '\0' && size + 1 < sizeof buffer; ++text) {
      buffer[size++] = *text;
    }
    return *this;
  }
  Text &pad(size_t column) {
    while (size < column && size + 1 < sizeof buffer) {
      buffer[size++] = ' ';
    }
    return *this;
  }
  // A number with two decimals below 1000, none above, right-aligned.
  Text &number(double value, size_t width) {
    char digits[32];
    size_t n = 0;
    if (value < 0) {
      value = 0;
    }
    uint64_t scaled = static_cast<uint64_t>(value * 100 + 0.5);
    const bool decimals = value < 1000;
    if (!decimals) {
      scaled /= 100;
    }
    int k = 0;
    do {
      if (decimals && k == 2) {
        digits[n++] = '.';
      }
      digits[n++] = static_cast<char>('0' + scaled % 10);
      scaled /= 10;
      ++k;
    } while (scaled != 0 || (decimals && k < 3));
    while (n < width) {
      digits[n++] = ' ';
    }
    while (n > 0 && size + 1 < sizeof buffer) {
      buffer[size++] = digits[--n];
    }
    return *this;
  }
  void line() {
    buffer[size++] = '\n';
    platform::write_all(buffer, size);
    size = 0;
  }
  // The text so far, terminated.
  const char *chars() {
    buffer[size] = '\0';
    return buffer;
  }

private:
  char buffer[512];
  size_t size = 0;
};

struct Options {
  const char *run = nullptr;
  const char *filter = "";
  const char *cpus = nullptr;
  Limits limits;
  uint64_t iterations = 0, repetitions = 1, stable = 0;
  bool list = false, json = false, counting = true;
  // the specs of --counter, in order
  const char *counters[Counters::N];
  int counter_count = 0;
};

// What a program takes; the comment at the top of this file says what each
// does.
inline void usage(const char *argument) {
  const char take[] = "nbench: cannot take ";
  const char text[] =
      " (protocol 3)\n"
      "usage: [--list] [--run NAME] [--filter TEXT] [--json]\n"
      "       [--min-time-ns N] [--max-wall-ns N] [--min-iterations N]\n"
      "       [--stable-ppm N] [--iterations N]\n"
      "       [--repetitions N] [--no-counters] [--cpus LIST]\n"
      "       [--counter NAME[=TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]]]...\n";
  static_assert(protocol == 3, "the usage says the protocol");
  platform::write_error(take, sizeof take - 1);
  platform::write_error(argument, platform::length(argument));
  platform::write_error(text, sizeof text - 1);
}

// Keys neither a counter nor a case's own metric may take: those the
// harness reports, and those nbench reads a result into.
inline bool harness_key(const char *key) {
  static const char *const keys[] = {
      "minor_faults", "cpu_ns",   "rss_kb",     "peak_rss_kb", "rss_mb",
      "peak_rss_mb",  "ns_per_op", "iterations", "operations",  "threads",
      "off_cpu",      "error",    "context",    "subcases",    "repeated",
      "suite",        "case",     "variant",    "repetition"};
  for (const char *own : keys) {
    if (platform::equal(key, own)) {
      return true;
    }
  }
  return false;
}

// Keys a case's own metric may not take: the counters' names, and the
// harness's (harness_key).
inline bool reserved(const char *key) {
  return Counters::index(key) >= 0 || harness_key(key);
}

// Why a run's own keys are refused, in text: a reserved key, or a key of
// State::add that State::counter gives too; nullptr when none is.
inline const char *refused(const Run &run, char *text, size_t size) {
  const char *key = nullptr, *why = " is a key nbench reports itself";
  for (int k = 0; k < run.sum_count && key == nullptr; ++k) {
    if (reserved(run.sums[k].name)) {
      key = run.sums[k].name;
    }
    for (int j = 0; j < run.value_count && key == nullptr; ++j) {
      if (run.values[j].sub == nullptr &&
          platform::equal(run.values[j].name, run.sums[k].name)) {
        key = run.sums[k].name;
        why = " is both a count (add) and a value (counter)";
      }
    }
  }
  for (int k = 0; k < run.value_count && key == nullptr; ++k) {
    if (reserved(run.values[k].name)) {
      key = run.values[k].name;
    }
  }
  if (key == nullptr) {
    return nullptr;
  }
  size_t n = 0;
  for (const char *part : {"the case's metric \"", key, "\"", why}) {
    for (; *part != '\0' && n + 1 < size; ++part) {
      text[n++] = *part;
    }
  }
  text[n] = '\0';
  return text;
}

// That a run cannot start, as `text` says: a line on stderr, and with --run
// the protocol line and the case's error line.
inline void cannot(const Options &options, Text &text) {
  platform::write_error("nbench: ", 8);
  platform::write_error(text.chars(), platform::length(text.chars()));
  platform::write_error("\n", 1);
  if (options.run != nullptr) {
    Line().num("protocol", protocol).emit();
    Line().str("case", options.run).str("error", text.chars()).emit();
  }
}

inline bool context(Context::Mode mode) {
  Context ctx(mode);
  for (ContextHook *hook = first_hook; hook != nullptr; hook = hook->next) {
    if (!hook->function(ctx)) {
      return false;
    }
  }
  return true;
}

// The counters a run did not count, and why ("uncounted"), unless counting
// was off; those that had a hardware counter part of the time ("scaled").
inline void counter_notes(const Run &run, Line &line) {
  bool open = false;
  for (int k = 0; k < Counters::size(); ++k) {
    const int why = run.uncounted[k].load();
    if (why != 0 && why != Counters::off) {
      if (!open) {
        line.open("uncounted");
        open = true;
      }
      line.str(Counters::name(k), Counters::why(why));
    }
  }
  if (open) {
    line.close();
  }
  open = false;
  for (int k = 0; k < Counters::size(); ++k) {
    const uint64_t share = run.share[k].load();
    if (run.uncounted[k].load() == 0 && share < 1000000) {
      if (!open) {
        line.open("scaled");
        open = true;
      }
      line.real(Counters::name(k), static_cast<double>(share) / 1e6);
    }
  }
  if (open) {
    line.close();
  }
}

// A line for each sub-case of a run, its values in order of first report,
// of repetition `repetition` as its case's line.
inline void emit_subcases(const Run &run, const char *name, int repetition) {
  for (int k = 0; k < run.value_count; ++k) {
    const char *sub = run.values[k].sub;
    bool first = sub != nullptr;
    for (int j = 0; j < k && first; ++j) {
      first = !(run.values[j].sub != nullptr &&
                platform::equal(run.values[j].sub, sub));
    }
    if (!first) {
      continue;
    }
    char full[max_name];
    size_t n = 0;
    for (const char *p = name; *p != '\0' && n + 1 < max_name; ++p) {
      full[n++] = *p;
    }
    if (n + 1 < max_name) {
      full[n++] = '/';
    }
    for (const char *p = sub; *p != '\0' && n + 1 < max_name; ++p) {
      full[n++] = *p;
    }
    full[n] = '\0';
    Line line;
    line.str("case", full).str("parent", name);
    if (repetition >= 0) {
      line.num("repetition", repetition);
    }
    line.open("values");
    for (int j = k; j < run.value_count; ++j) {
      if (run.values[j].sub != nullptr &&
          platform::equal(run.values[j].sub, sub)) {
        line.real(run.values[j].name, run.values[j].value);
      }
    }
    line.close().emit();
  }
}

// Runs one instance and reports it, as repetition `repetition` of a
// process that runs it several times (-1: once). A case of one thread
// without fixed iterations calibrates within its loop, in one attempt; one
// of several threads, whose threads run the same iterations, in attempts of
// more iterations each, until one has run enough (Policy, both), a thread
// left its loop early, or the next would not fit the wall time left; the
// last is reported. Returns false when it failed.
inline bool measure(const Instance &instance, const Options &options,
                    int repetition = -1) {
  char name[max_name];
  instance.name(name);
  const Limits &limits = options.limits;
  Policy policy(limits);
  const uint64_t fixed =
      options.iterations ? options.iterations : instance.c->fixed;
  const bool within = fixed == 0 && instance.thread_count == 1;
  uint64_t n = fixed ? fixed : 1;
  const uint64_t began = platform::now_ns();
  for (;;) {
    Run run(&instance, within ? 0 : n, options.counting,
            within ? &policy : nullptr);
    const uint64_t tried = platform::now_ns();
    attempt(run);
    const uint64_t ran = run.ran.load();
    const uint64_t ns = elapsed(run);
    char why[256];
    const char *error = run.error.load();
    if (error == nullptr) {
      error = refused(run, why, sizeof why);
    }
    const uint64_t now = platform::now_ns();
    const uint64_t spent = now - began, took = now - tried;
    bool enough = within || fixed != 0 || error != nullptr || ran < n ||
                  n >= 1000000000000u || policy.attempt(ns, spent, n);
    double multiplier = 10.0;
    if (!enough) {
      if (ns > 0 && 1.4 * static_cast<double>(limits.min_time_ns) <
                        multiplier * static_cast<double>(ns)) {
        multiplier = 1.4 * static_cast<double>(limits.min_time_ns) /
                     static_cast<double>(ns);
      }
      // At most what fits the wall time left (not enough, so some is left);
      // when not even an attempt as long as this one fits, this one is the
      // last.
      if (limits.max_wall_ns != 0 && took > 0) {
        const double fits = static_cast<double>(limits.max_wall_ns - spent) /
                            static_cast<double>(took);
        enough = fits < 1;
        multiplier = fits < multiplier ? fits : multiplier;
      }
    }
    if (!enough) {
      uint64_t next =
          static_cast<uint64_t>(static_cast<double>(n) * multiplier);
      n = next > n ? next : n + 1;
      continue;
    }
    const uint64_t rss = platform::rss_kb(), peak = platform::peak_rss_kb();
    uint64_t operations = run.operations.load();
    if (operations == 0) {
      operations = 1;
    }
    if (options.json) {
      Line line;
      line.str("case", name);
      if (repetition >= 0) {
        line.num("repetition", repetition);
      }
      if (error != nullptr) {
        line.str("error", error).emit();
        return false;
      }
      line.num("threads", run.thread_count)
          .num("iterations", static_cast<int64_t>(ran))
          .num("operations", static_cast<int64_t>(operations))
          .num("ns", static_cast<int64_t>(ns))
          .open("per_op");
      for (int k = 0; k < Counters::size(); ++k) {
        if (run.uncounted[k].load() == 0) {
          line.num(Counters::name(k), run.totals[k].load());
        }
      }
      if (run.faults_missing.load() == 0) {
        line.num("minor_faults", run.faults.load());
      }
      if (run.cpu_missing.load() == 0) {
        // the CPU time of the case's own threads, each from its loop's start
        // to its end
        line.num("cpu_ns", run.cpu_ns.load());
      }
      for (int k = 0; k < run.sum_count; ++k) {
        line.num(run.sums[k].name, run.sums[k].total.load());
      }
      line.close().open("values");
      if (rss != 0) {
        line.num("rss_kb", static_cast<int64_t>(rss));
      }
      if (peak != 0) {
        line.num("peak_rss_kb", static_cast<int64_t>(peak));
      }
      for (int k = 0; k < run.value_count; ++k) {
        if (run.values[k].sub == nullptr) {
          line.real(run.values[k].name, run.values[k].value);
        }
      }
      line.close();
      counter_notes(run, line);
      line.emit();
      emit_subcases(run, name, repetition);
      return true;
    }
    Text text;
    text.add(name).pad(48);
    if (error != nullptr) {
      text.add("  error: ").add(error).line();
      return false;
    }
    const double ops = static_cast<double>(operations);
    text.number(static_cast<double>(ns) / ops, 12).add(" ns/op");
    // cycles and instructions, where there are such counters and counted
    const int cycles = Counters::index("cycles"),
              instructions = Counters::index("instructions");
    if (cycles >= 0 && run.uncounted[cycles].load() == 0) {
      text.number(static_cast<double>(run.totals[cycles].load()) / ops, 10)
          .add(" cycles");
    }
    if (instructions >= 0 && run.uncounted[instructions].load() == 0) {
      text.number(static_cast<double>(run.totals[instructions].load()) / ops,
                  10)
          .add(" instr");
    }
    text.number(static_cast<double>(ran), 14).add(" it").line();
    return true;
  }
}

} // namespace detail

inline int main(int argc, char **argv) {
  detail::Options options;
  for (int i = 1; i < argc; ++i) {
    const char *a = argv[i];
    const bool more = i + 1 < argc;
    if (platform::equal(a, "--list")) {
      options.list = true;
    } else if (platform::equal(a, "--json")) {
      options.json = true;
    } else if (platform::equal(a, "--no-counters")) {
      options.counting = false;
    } else if (platform::equal(a, "--run") && more) {
      options.run = argv[++i];
      options.json = true;
    } else if (platform::equal(a, "--filter") && more) {
      options.filter = argv[++i];
    } else if (platform::equal(a, "--min-time-ns") && more &&
               platform::parse(argv[i + 1], options.limits.min_time_ns)) {
      ++i;
    } else if (platform::equal(a, "--max-wall-ns") && more &&
               platform::parse(argv[i + 1], options.limits.max_wall_ns)) {
      ++i;
    } else if (platform::equal(a, "--min-iterations") && more &&
               platform::parse(argv[i + 1], options.limits.min_iterations)) {
      ++i;
    } else if (platform::equal(a, "--stable-ppm") && more &&
               platform::parse(argv[i + 1], options.stable)) {
      options.limits.stable = static_cast<double>(options.stable) / 1e6;
      ++i;
    } else if (platform::equal(a, "--repetitions") && more &&
               platform::parse(argv[i + 1], options.repetitions) &&
               options.repetitions != 0) {
      ++i;
    } else if (platform::equal(a, "--iterations") && more &&
               platform::parse(argv[i + 1], options.iterations)) {
      ++i;
    } else if (platform::equal(a, "--cpus") && more &&
               platform::each_cpu(argv[i + 1], [](uint64_t) { return true; })) {
      options.cpus = argv[++i];
    } else if (platform::equal(a, "--counter") && more) {
      // each spec as it comes, so that the line names the one refused
      const char *spec = argv[++i];
      const char *why = options.counter_count == Counters::N
                            ? "more than 16 events"
                            : nullptr;
      if (why == nullptr) {
        options.counters[options.counter_count++] = spec;
        why = Counters::configure(options.counters, options.counter_count);
      }
      const int named = Counters::size();
      if (why == nullptr && detail::harness_key(Counters::name(named - 1))) {
        why = "a key the harness reports itself";
      }
      if (why != nullptr) {
        detail::Text text;
        text.add("--counter ").add(spec).add(": ").add(why);
        detail::usage(text.chars());
        return 2;
      }
    } else {
      detail::usage(a);
      return 2;
    }
  }
  if (options.counter_count != 0 && !options.counting) {
    detail::usage("--counter with --no-counters");
    return 2;
  }
  if (options.cpus != nullptr) {
    if (const char *why = platform::pin(options.cpus)) {
      detail::Text text;
      text.add("cannot run on CPUs ").add(options.cpus).add(": ").add(why);
      detail::cannot(options, text);
      return 1;
    }
  }
#if defined(NBENCH_WINDOWS)
  // the counter's rate thread_cpu_ns() reads, found before any case runs
  platform::thread_cpu_ns();
#endif
  if (options.list) {
    if (!detail::context(Context::quiet)) {
      return 1;
    }
    each_instance([](const Instance &instance) {
      char name[max_name];
      instance.name(name);
      platform::write_all(name, platform::length(name));
      platform::write_all("\n", 1);
      return true;
    });
    return 0;
  }
  if (options.json) {
    Line().num("protocol", protocol).emit();
  }
  if (!detail::context(options.json ? Context::json_lines : Context::text)) {
    return 1;
  }
  bool found = false, ok = true;
  each_instance([&](const Instance &instance) {
    char name[max_name];
    instance.name(name);
    const bool chosen = options.run != nullptr
                            ? platform::equal(name, options.run)
                            : platform::contains(name, options.filter);
    if (chosen) {
      found = true;
      if (options.repetitions == 1) {
        ok = detail::measure(instance, options) && ok;
      }
      for (uint64_t k = 0; options.repetitions > 1 && k < options.repetitions;
           ++k) {
        ok = detail::measure(instance, options, static_cast<int>(k)) && ok;
      }
    }
    return !(chosen && options.run != nullptr);
  });
  if (!found) {
    const char text[] = "no such case\n";
    platform::write_error(text, sizeof text - 1);
    if (options.run != nullptr) {
      Line().str("case", options.run).str("error", "no such case").emit();
    }
    return 1;
  }
  return ok ? 0 : 1;
}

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
  uint64_t quantile(double q) const {
    const auto rank = static_cast<uint64_t>(q * static_cast<double>(count));
    uint64_t seen = 0;
    for (size_t b = 0; b < size; ++b) {
      seen += buckets[b];
      if (seen > rank) {
        return upper(b) < max ? upper(b) : max;
      }
    }
    return max;
  }
  uint64_t maximum() const { return max; }
  uint64_t samples() const { return count; }

  // p50, p99, p99.9, p99.99 and the maximum, in nanoseconds (ticks over
  // ticks_per_ns), as the values p50_ns ... max_ns of the sub-case `sub` of
  // the case: latency/malloc. sub must live as long as the program.
  void report(State &state, const char *sub, double ticks_per_ns) const {
    static const char *const names[] = {"p50_ns", "p99_ns", "p999_ns",
                                        "p9999_ns", "max_ns"};
    static const double quantiles[] = {0.5, 0.99, 0.999, 0.9999, 1.0};
    for (int i = 0; i < 5; ++i) {
      const uint64_t ticks = i == 4 ? max : quantile(quantiles[i]);
      state.counter(sub, names[i], static_cast<double>(ticks) / ticks_per_ns);
    }
  }

private:
  static constexpr size_t size = 512;
  static size_t bucket(uint64_t value) {
    if (value < 8) {
      return static_cast<size_t>(value);
    }
    const unsigned top = 63U - static_cast<unsigned>(__builtin_clzll(value));
    return (top - 2) * 8 + static_cast<size_t>((value >> (top - 3)) & 7);
  }
  // In 64 bits: a size_t of 32 overflows from bucket 240 on (2^32 ticks).
  // That of the last bucket a value reaches, 495, wraps to the maximum.
  static uint64_t upper(size_t b) {
    if (b < 8) {
      return b;
    }
    const unsigned top = static_cast<unsigned>(b / 8) + 2;
    return ((uint64_t{8} + (b & 7) + 1) << (top - 3)) - 1;
  }
  uint64_t buckets[size] = {};
  uint64_t max = 0, count = 0;
};

// platform::ticks() per nanosecond, measured once over 20 ms (by each of
// threads that ask at once, all of which store about the same). Atomic and
// constant-initialized, not a static initialized on first use, whose guard
// is C++ library code.
inline double ticks_per_ns() {
  static Atomic<double> rate;
  double known = rate.load();
  if (known == 0) {
    const uint64_t t0 = platform::now_ns(), k0 = platform::ticks();
    platform::sleep_ms(20);
    const uint64_t t1 = platform::now_ns(), k1 = platform::ticks();
    known = t1 > t0 && k1 > k0 ? static_cast<double>(k1 - k0) /
                                     static_cast<double>(t1 - t0)
                               : 1.0;
    rate.store(known);
  }
  return known;
}

using platform::ticks;

} // namespace nbench

#define NBENCH_CONCAT2(a, b) a##b
#define NBENCH_CONCAT(a, b) NBENCH_CONCAT2(a, b)
// NBENCH(function, "name", options...): a template with commas goes in
// parentheses, NBENCH((f<int, long>), "f<int, long>").
namespace nbench {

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
inline int entry(int argc, char **argv) {
  char here = 0;
  const uintptr_t at = reinterpret_cast<uintptr_t>(&here);
  const uintptr_t room = (at - stack_offset) % stack_page;
  volatile char *made =
      static_cast<volatile char *>(__builtin_alloca(room + 1));
  made[0] = here;
  int (*volatile run)(int, char **) = main;
  return run(argc, argv);
}

} // namespace nbench

#define NBENCH(function, ...)                                                  \
  static ::nbench::Case NBENCH_CONCAT(nbench_case_, __LINE__)(function,        \
                                                              __VA_ARGS__)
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

#endif
