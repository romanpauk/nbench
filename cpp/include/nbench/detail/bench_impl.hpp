//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// nbench harness: the definitions of what bench.hpp declares, which it
// includes (header-only) or the library compiles once (NBENCH_LINKED): the
// cases and context hooks registered, the runner, its arguments and its
// lines.
#ifndef NBENCH_DETAIL_BENCH_IMPL_HPP
#define NBENCH_DETAIL_BENCH_IMPL_HPP

#include "../bench.hpp"

namespace nbench {
inline namespace NBENCH_ABI {

// The cases and context hooks, in the order registered: of static storage,
// constant-initialized, one of the program (inline variables header-only).
NBENCH_IMPL Case *first_case = nullptr;
NBENCH_IMPL Case *last_case = nullptr;
NBENCH_IMPL ContextHook *first_hook = nullptr;
NBENCH_IMPL ContextHook *last_hook = nullptr;

NBENCH_OUTLINE void Case::link() {
  if (last_case != nullptr) {
    last_case->next = this;
  } else {
    first_case = this;
  }
  last_case = this;
}

NBENCH_OUTLINE bool Context::put(const char *key, const char *value) {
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

NBENCH_OUTLINE ContextHook::ContextHook(ContextFunction f) : function(f) {
  if (last_hook != nullptr) {
    last_hook->next = this;
  } else {
    first_hook = this;
  }
  last_hook = this;
}

NBENCH_OUTLINE void Instance::name(char *out) const {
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

NBENCH_OUTLINE Run::Run(const Instance *i, uint64_t n, bool count,
                        Policy *within)
    : instance(i), iterations(n), policy(within), thread_count(i->thread_count),
      counting(count) {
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

NBENCH_OUTLINE void Run::fail(const char *message) {
  const char *none = nullptr;
  while (!error.compare_exchange_weak(none, message) && none == nullptr) {
  }
}
NBENCH_OUTLINE void Run::acquire() {
  int open = 0;
  while (!lock.compare_exchange_weak(open, 1)) {
    open = 0;
    platform::pause_briefly();
  }
}
NBENCH_OUTLINE void Run::release() { lock.store(0); }
NBENCH_OUTLINE void Run::barrier() {
  arrived.fetch_add(1);
  for (unsigned spins = 0; arrived.load() < thread_count; ++spins) {
    if (spins < 4096) {
      platform::pause_briefly();
    } else {
      platform::yield();
    }
  }
}

NBENCH_OUTLINE void State::add(const char *name, int64_t value) {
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
NBENCH_OUTLINE void State::counter(const char *sub, const char *name,
                                   double value) {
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
NBENCH_OUTLINE void State::add_counts(const Counts &counts,
                                      int64_t more_faults) {
  tally(counts);
  if (more_faults < 0) {
    run.faults_missing.store(1);
  } else {
    run.faults.fetch_add(more_faults);
  }
}
NBENCH_OUTLINE void State::complete() {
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
NBENCH_OUTLINE void State::collect() {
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
NBENCH_OUTLINE void State::tally(const Counts &counts) {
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

namespace detail {

NBENCH_IMPL void execute(Run &run, int index) {
  State state(run, index);
  run.instance->c->function(state);
  state.complete();
}

struct Slot {
  Run *run = nullptr;
  int index = 0;
  platform::Thread thread;
};

NBENCH_IMPL Slot slots[max_threads];

NBENCH_IMPL void *thread_entry(void *argument) {
  Slot *slot = static_cast<Slot *>(argument);
  execute(*slot->run, slot->index);
  return nullptr;
}

// Runs every thread of an attempt; the calling thread is thread 0.
NBENCH_IMPL void attempt(Run &run) {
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

NBENCH_IMPL uint64_t elapsed(const Run &run) {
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
NBENCH_IMPL void usage(const char *argument) {
  const char take[] = "nbench: cannot take ";
  const char text[] =
      " (protocol 4)\n"
      "usage: [--list] [--run NAME] [--filter TEXT] [--json]\n"
      "       [--min-time-ns N] [--max-wall-ns N] [--min-iterations N]\n"
      "       [--stable-ppm N] [--iterations N]\n"
      "       [--repetitions N] [--no-counters] [--cpus LIST]\n"
      "       [--counter NAME[=TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]]]...\n";
  static_assert(protocol == 4, "the usage says the protocol");
  platform::write_error(take, sizeof take - 1);
  platform::write_error(argument, platform::length(argument));
  platform::write_error(text, sizeof text - 1);
}

// Keys neither a counter nor a case's own metric may take: those the
// harness reports, and those nbench reads a result into.
NBENCH_IMPL bool harness_key(const char *key) {
  static const char *const keys[] = {
      "minor_faults", "cpu_ns",    "rss_kb",     "peak_rss_kb", "rss_mb",
      "peak_rss_mb",  "ns_per_op", "iterations", "operations",  "threads",
      "off_cpu",      "error",     "context",    "subcases",    "repeated",
      "suite",        "case",      "variant",    "repetition"};
  for (const char *own : keys) {
    if (platform::equal(key, own)) {
      return true;
    }
  }
  return false;
}

// Keys a case's own metric may not take: the counters' names, and the
// harness's (harness_key).
NBENCH_IMPL bool reserved(const char *key) {
  return Counters::index(key) >= 0 || harness_key(key);
}

// Why a run's own keys are refused, in text: a reserved key, or a key of
// State::add that State::counter gives too; nullptr when none is.
NBENCH_IMPL const char *refused(const Run &run, char *text, size_t size) {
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
NBENCH_IMPL void cannot(const Options &options, Text &text) {
  platform::write_error("nbench: ", 8);
  platform::write_error(text.chars(), platform::length(text.chars()));
  platform::write_error("\n", 1);
  if (options.run != nullptr) {
    Line().num("protocol", protocol).emit();
    Line().str("case", options.run).str("error", text.chars()).emit();
  }
}

NBENCH_IMPL bool context(Context::Mode mode) {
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
NBENCH_IMPL void counter_notes(const Run &run, Line &line) {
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
NBENCH_IMPL void emit_subcases(const Run &run, const char *name,
                               int repetition) {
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
NBENCH_IMPL bool measure(const Instance &instance, const Options &options,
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

NBENCH_OUTLINE int main(int argc, char **argv) {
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
    Line().num("protocol", protocol).emit();
    each_instance([](const Instance &instance) {
      char name[max_name];
      instance.name(name);
      Line()
          .str("case", name)
          .str("file", instance.c->file)
          .num("line", instance.c->line)
          .emit();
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

NBENCH_OUTLINE uint64_t Histogram::quantile(double q) const {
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
NBENCH_OUTLINE void Histogram::report(State &state, const char *sub,
                                      double ticks_per_ns) const {
  static const char *const names[] = {"p50_ns", "p99_ns", "p999_ns", "p9999_ns",
                                      "max_ns"};
  static const double quantiles[] = {0.5, 0.99, 0.999, 0.9999, 1.0};
  for (int i = 0; i < 5; ++i) {
    const uint64_t ticks = i == 4 ? max : quantile(quantiles[i]);
    state.counter(sub, names[i], static_cast<double>(ticks) / ticks_per_ns);
  }
}
NBENCH_IMPL uint64_t Histogram::upper(size_t b) {
  if (b < 8) {
    return b;
  }
  const unsigned top = static_cast<unsigned>(b / 8) + 2;
  return ((uint64_t{8} + (b & 7) + 1) << (top - 3)) - 1;
}

// Its rate: Atomic and constant-initialized, not a static initialized on
// first use, whose guard is C++ library code.
NBENCH_OUTLINE double ticks_per_ns() {
  static Atomic<double> rate;
  double known = rate.load();
  if (known == 0) {
    const uint64_t t0 = platform::now_ns(), k0 = platform::ticks();
    platform::sleep_ms(20);
    const uint64_t t1 = platform::now_ns(), k1 = platform::ticks();
    known = t1 > t0 && k1 > k0
                ? static_cast<double>(k1 - k0) / static_cast<double>(t1 - t0)
                : 1.0;
    rate.store(known);
  }
  return known;
}

NBENCH_OUTLINE int entry(int argc, char **argv) {
  char here = 0;
  const uintptr_t at = reinterpret_cast<uintptr_t>(&here);
  const uintptr_t room = (at - stack_offset) % stack_page;
  volatile char *made =
      static_cast<volatile char *>(__builtin_alloca(room + 1));
  made[0] = here;
  int (*volatile run)(int, char **) = main;
  return run(argc, argv);
}

} // namespace NBENCH_ABI
} // namespace nbench

#endif
