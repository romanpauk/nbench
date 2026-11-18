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
// A program answers
//   --list                     the case names, one per line
//   --run NAME                 that case, as JSON lines (the nbench protocol)
//   --min-time-ns N            run at least this long (default 100 ms)
//   --iterations N             exactly this many iterations
//   --no-counters              no hardware counters
//   [--filter TEXT] [--json]   every case whose name contains TEXT, in this
//                              process, as a table (or JSON lines)
//
// Case names are NAME/ARG.../threads:N, as Google Benchmark forms them;
// threads:N only when the case gives threads.
#ifndef NBENCH_BENCH_HPP
#define NBENCH_BENCH_HPP

#include "counters.hpp"

#include <initializer_list>
#include <type_traits>
#if !defined(NBENCH_FREESTANDING)
#include <atomic>
#endif

namespace nbench {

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

// When a run of one thread, which calibrates within its loop, has run
// enough: once it ran min_time_ns unpaused, or max_wall_ns of wall time (by
// default ten times min_time_ns), or min_iterations; or, with stable, once
// two spans in a row of at least a millisecond agree on the time of an
// iteration within that fraction.
struct Limits {
  uint64_t min_time_ns = 100000000;
  uint64_t max_wall_ns = 0;
  uint64_t min_iterations = 0;
  double stable = 0;

  uint64_t max_wall() const {
    return max_wall_ns != 0 ? max_wall_ns : 10 * min_time_ns;
  }
};

// One attempt at a case: every thread's share of it.
struct Run {
  const Instance *instance;
  // The iterations every thread runs; of a run that calibrates within its
  // loop (limits), those it ran, once it ran them.
  uint64_t iterations;
  const Limits *limits;
  int thread_count;
  bool counting;
  Atomic<int> arrived;
  Atomic<uint64_t> start, stop, operations, manual;
  Atomic<int> has_manual, missing[Counters::N];
  Atomic<int64_t> totals[Counters::N], faults, cpu_ns;
  Atomic<int> cpu_missing;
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

  Run(const Instance *i, uint64_t n, bool count, const Limits *within = nullptr)
      : instance(i), iterations(n), limits(within),
        thread_count(i->thread_count), counting(count) {
    arrived.store(0);
    start.store(~uint64_t{0});
    stop.store(0);
    operations.store(0);
    manual.store(0);
    has_manual.store(0);
    faults.store(0);
    cpu_ns.store(0);
    cpu_missing.store(0);
    error.store(nullptr);
    lock.store(0);
    for (int k = 0; k < Counters::N; ++k) {
      missing[k].store(count ? 0 : 1);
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
    bool operator!=(End) { return state->next(); }
    void operator++() {}
    Value operator*() const { return Value(); }

  private:
    State *state;
  };

  State(Run &r, int i) : run(r), index(i), counters(r.counting) {}
  State(const State &) = delete;
  State &operator=(const State &) = delete;

  // The case's arguments, threads and iterations.
  uint64_t arg(int i) const { return run.instance->arg(i); }
  int threads() const { return run.thread_count; }
  int thread_index() const { return index; }
  // Known before the loop when the case has fixed iterations or several
  // threads; else, as the harness calibrates within the loop, once the loop
  // ended.
  uint64_t iterations() const { return run.iterations; }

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
  // and their minor faults; an event one of them could not count (-1) is
  // left out of the report.
  void add_counts(const Counts &counts, int64_t more_faults) {
    for (int k = 0; k < Counters::N; ++k) {
      if (counts.value[k] < 0) {
        run.missing[k].store(1);
      } else {
        run.totals[k].fetch_add(counts.value[k]);
      }
    }
    run.faults.fetch_add(more_faults);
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
  // ran unpaused, as set_ns times it. Each pause costs a few system calls,
  // so a case pauses once for a batch of operations, not for each.
  void pause() {
    if (!started || finished || paused) {
      return;
    }
    paused = true;
    const uint64_t now = platform::now_ns();
    collect();
    measured_ns += now - since;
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
    if (run.limits == nullptr) {
      if (left != 0) {
        --left;
        return true;
      }
    } else if (done != check || !enough()) {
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
    run.operations.fetch_add(has_total ? total_ops
                                       : run.iterations * per_iteration_ops);
  }

private:
  // Whether a run that calibrates within its loop ran enough (Limits); if
  // not, when it checks next: as near as the time per iteration so far puts
  // the minimum time, at most twice as many iterations as it ran.
  bool enough() {
    if (failed()) {
      return true;
    }
    const Limits &limits = *run.limits;
    const uint64_t now = platform::now_ns();
    const uint64_t measured = measured_ns + (paused ? 0 : now - since);
    if (done != 0) {
      if (measured >= limits.min_time_ns ||
          now - wall_start >= limits.max_wall() ||
          (limits.min_iterations != 0 && done >= limits.min_iterations)) {
        return true;
      }
      if (limits.stable > 0 && measured - span_ns >= steady_span(limits)) {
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
    }
    uint64_t step = done != 0 ? done : 1;
    if (done != 0 && measured != 0) {
      const double rest = static_cast<double>(limits.min_time_ns - measured) *
                          static_cast<double>(done) /
                          static_cast<double>(measured);
      if (rest < static_cast<double>(step)) {
        step = rest < 1 ? 1 : static_cast<uint64_t>(rest);
      }
    }
    check = done + step;
    return false;
  }
  // The least time of a span whose time per iteration a stable run compares:
  // a millisecond, or a quarter of a shorter minimum time.
  static uint64_t steady_span(const Limits &limits) {
    const uint64_t quarter = limits.min_time_ns / 4;
    return quarter < 1000000 ? quarter : 1000000;
  }

  void start() {
    started = true;
    left = failed() ? 0 : run.iterations;
    wall_start = platform::now_ns();
    run.barrier();
    if (failed()) {
      left = 0;
    }
    restart();
    run.least(run.start, since);
  }
  // Starts this thread's counters and clock. The processor time is read
  // within the counters, so that it is not of starting and stopping them,
  // which a case that pauses does often.
  void restart() {
    faults = platform::minor_faults();
    counters.start();
    cpu = platform::thread_cpu_ns();
    since = platform::now_ns();
  }
  void finish() {
    if (paused) {
      // A case that ends paused measured nothing since.
      finished = true;
      run.most(run.stop, platform::now_ns());
      set_ns(measured_ns);
      if (run.limits != nullptr) {
        run.iterations = done;
      }
      return;
    }
    const uint64_t now = platform::now_ns();
    collect();
    finished = true;
    run.most(run.stop, now);
    if (has_paused) {
      set_ns(measured_ns + (now - since));
    }
    if (run.limits != nullptr) {
      run.iterations = done;
    }
  }
  // Adds what this thread counted since it last started counting.
  void collect() {
    const int64_t cpu_now = platform::thread_cpu_ns();
    const Counts counts = counters.stop();
    const int64_t more = platform::minor_faults() - faults;
    for (int k = 0; k < Counters::N; ++k) {
      if (counts.value[k] < 0) {
        run.missing[k].store(1);
      } else {
        run.totals[k].fetch_add(counts.value[k]);
      }
    }
    run.faults.fetch_add(more);
    if (cpu < 0 || cpu_now < 0) {
      run.cpu_missing.store(1);
    } else {
      run.cpu_ns.fetch_add(cpu_now - cpu);
    }
  }

  Run &run;
  int index;
  Counters counters;
  uint64_t left = 0;
  uint64_t per_iteration_ops = 1, total_ops = 0;
  uint64_t since = 0, measured_ns = 0, wall_start = 0;
  // Of a run that calibrates within its loop: the iterations it ran, the
  // one it checks at next, and the span it compares the time of.
  uint64_t done = 0, check = 0, span_ns = 0, span_start = 0;
  double rate_before = 0;
  int64_t faults = 0, cpu = 0;
  bool started = false, finished = false, has_total = false;
  bool paused = false, has_paused = false;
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

private:
  char buffer[512];
  size_t size = 0;
};

struct Options {
  const char *run = nullptr;
  const char *filter = "";
  Limits limits;
  uint64_t iterations = 0, repetitions = 1, stable_pct = 0;
  bool list = false, json = false, counting = true;
};

inline void usage() {
  const char text[] =
      "usage: [--list] [--run NAME] [--filter TEXT] [--json]\n"
      "       [--min-time-ns N] [--max-wall-ns N] [--min-iterations N]\n"
      "       [--stable-pct N] [--iterations N] [--repetitions N]\n"
      "       [--no-counters]\n";
  platform::write_error(text, sizeof text - 1);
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

// A line for each sub-case of a run, its values in order of first report.
inline void emit_subcases(const Run &run, const char *name) {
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
    line.str("case", full).str("parent", name).open("values");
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
// without fixed iterations calibrates within its loop, in one attempt
// (Limits); one of several threads, whose threads run the same iterations,
// in attempts of more iterations each, until one reaches the minimum time,
// the wall time or the iterations of the limits; the last is reported.
// Returns false when it failed.
inline bool measure(const Instance &instance, const Options &options,
                    int repetition = -1) {
  char name[max_name];
  instance.name(name);
  const Limits &limits = options.limits;
  const uint64_t fixed =
      options.iterations ? options.iterations : instance.c->fixed;
  const bool within = fixed == 0 && instance.thread_count == 1;
  uint64_t n = fixed ? fixed : 1;
  const uint64_t began = platform::now_ns();
  for (;;) {
    Run run(&instance, within ? 0 : n, options.counting,
            within ? &limits : nullptr);
    attempt(run);
    n = run.iterations;
    const uint64_t ns = elapsed(run);
    const char *error = run.error.load();
    const bool enough =
        within || fixed != 0 || error != nullptr || ns >= limits.min_time_ns ||
        n >= 1000000000000u ||
        platform::now_ns() - began >= limits.max_wall() ||
        (limits.min_iterations != 0 && n >= limits.min_iterations);
    if (!enough) {
      double multiplier = ns > 0
                              ? 1.4 * static_cast<double>(limits.min_time_ns) /
                                    static_cast<double>(ns)
                              : 10.0;
      if (multiplier > 10.0) {
        multiplier = 10.0;
      }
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
          .num("iterations", static_cast<int64_t>(n))
          .num("operations", static_cast<int64_t>(operations))
          .num("ns", static_cast<int64_t>(ns))
          .open("per_op");
      for (int k = 0; k < Counters::N; ++k) {
        if (run.missing[k].load() == 0) {
          line.num(Counters::name(k), run.totals[k].load());
        }
      }
      line.num("minor_faults", run.faults.load());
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
      line.close().emit();
      emit_subcases(run, name);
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
    if (run.missing[Counters::cycles].load() == 0) {
      text.number(static_cast<double>(run.totals[Counters::cycles].load()) /
                      ops,
                  10)
          .add(" cycles");
    }
    if (run.missing[Counters::instructions].load() == 0) {
      text.number(
              static_cast<double>(run.totals[Counters::instructions].load()) /
                  ops,
              10)
          .add(" instr");
    }
    text.number(static_cast<double>(n), 14).add(" it").line();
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
    } else if (platform::equal(a, "--stable-pct") && more &&
               platform::parse(argv[i + 1], options.stable_pct)) {
      options.limits.stable = static_cast<double>(options.stable_pct) / 100;
      ++i;
    } else if (platform::equal(a, "--repetitions") && more &&
               platform::parse(argv[i + 1], options.repetitions) &&
               options.repetitions != 0) {
      ++i;
    } else if (platform::equal(a, "--iterations") && more &&
               platform::parse(argv[i + 1], options.iterations)) {
      ++i;
    } else {
      detail::usage();
      return 2;
    }
  }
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
  static uint64_t upper(size_t b) {
    if (b < 8) {
      return b;
    }
    const unsigned top = static_cast<unsigned>(b / 8) + 2;
    return ((8 + (b & 7) + 1) << (top - 3)) - 1;
  }
  uint64_t buckets[size] = {};
  uint64_t max = 0, count = 0;
};

// platform::ticks() per nanosecond, measured once over 20 ms.
inline double ticks_per_ns() {
  static double rate = 0;
  if (rate == 0) {
    const uint64_t t0 = platform::now_ns(), k0 = platform::ticks();
    platform::sleep_ms(20);
    const uint64_t t1 = platform::now_ns(), k1 = platform::ticks();
    rate = t1 > t0 ? static_cast<double>(k1 - k0) / static_cast<double>(t1 - t0)
                   : 1.0;
  }
  return rate;
}

using platform::ticks;

} // namespace nbench

#define NBENCH_CONCAT2(a, b) a##b
#define NBENCH_CONCAT(a, b) NBENCH_CONCAT2(a, b)
// NBENCH(function, "name", options...): a template with commas goes in
// parentheses, NBENCH((f<int, long>), "f<int, long>").
#define NBENCH(function, ...)                                                  \
  static ::nbench::Case NBENCH_CONCAT(nbench_case_, __LINE__)(function,        \
                                                              __VA_ARGS__)
// NBENCH_CONTEXT(+[](nbench::Context &c) { return c.put("key", "value"); });
#define NBENCH_CONTEXT(function)                                               \
  static ::nbench::ContextHook NBENCH_CONCAT(nbench_context_, __LINE__)(       \
      function)
#define NBENCH_MAIN()                                                          \
  int main(int argc, char **argv) { return ::nbench::main(argc, argv); }      \
  static_assert(true, "")

#endif
