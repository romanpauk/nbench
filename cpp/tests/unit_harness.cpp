//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// The harness in this process: cases registered and named, a run's state
// (its loop, operations, counts and values, failures), and nbench::main,
// the protocol, of the cases below, its output captured.
#include "unit.hpp"

namespace {

void plain(nbench::State &s) {
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    x = x * 3 + 1;
    nbench::keep(x);
  }
}

// The case's own counts and values, of it and of two sub-cases.
void own(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.add("hits", 6);
  s.counter("ratio", 0.25);
  s.counter("call", "p50_ns", 1.5);
  s.counter("other", "x", 1);
  s.counter("call", "p99_ns", 2.5);
}

void count_clash(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.add("cycles", 1);
}

void value_clash(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.counter("iterations", 1);
}

void both_clash(nbench::State &s) {
  for ([[maybe_unused]] auto _ : s) {
  }
  s.add("bytes", 1);
  s.counter("bytes", 1);
}

void fails(nbench::State &s) { s.fail("failed on purpose"); }

void idle(nbench::State &) {}

// A name of 300 bytes, of which a case's name keeps 255.
struct LongName {
  char text[301];
  constexpr LongName() : text() {
    const char head[] = "unit/long/";
    for (int i = 0; i < 300; ++i) {
      text[i] = i < 10 ? head[i] : 'x';
    }
  }
};
constexpr LongName long_name;

// The cases, in this order: the only ones of the program; registered at
// lines of a file of their own, but for those of NBENCH, at its line here.
nbench::Case plain_case("unit.cpp", 1, plain, "unit/plain");
nbench::Case args_case("unit.cpp", 2, plain, "unit/args",
                       nbench::args{{1, 2}, {3}}, nbench::arg_names{"size"});
nbench::Case threads_case("unit.cpp", 3, plain, "unit/threads",
                          nbench::threads{1, 2});
nbench::Case fixed_case("unit.cpp", 4, plain, "unit/fixed",
                        nbench::iterations{7});
nbench::Case own_case("unit.cpp", 5, own, "unit/own");
nbench::Case count_clash_case("unit.cpp", 6, count_clash, "unit/clash/count");
nbench::Case value_clash_case("unit.cpp", 7, value_clash, "unit/clash/value");
nbench::Case both_clash_case("unit.cpp", 8, both_clash, "unit/clash/both");
nbench::Case fails_case("unit.cpp", 9, fails, "unit/fails");
nbench::Case idle_case("unit.cpp", 10, idle, "unit/idle");
nbench::Case big_case("unit.cpp", 11, plain, "unit/big",
                      nbench::args{{~uint64_t{0}}});
nbench::Case long_case("unit.cpp", 12, plain, long_name.text,
                       nbench::iterations{1});
// a name and a file to escape
nbench::Case quoted_case("dir\\\"x\".cpp", 13, plain, "unit/\"quoted\"\\name");
// a template's cases of arguments and threads, of NBENCH
template <class A, class B> void pair(nbench::State &s) {
  plain(s);
  nbench::keep(sizeof(A) + sizeof(B));
}
constexpr int pair_line = __LINE__ + 1;
NBENCH((pair<int, long>), "unit/pair<int, long>", nbench::args{{1}, {2}},
       nbench::threads{1, 2});

// What the program says of itself; false to stop it.
bool refuse_context = false;
bool context(nbench::Context &c) {
  return !refuse_context && c.put("unit", "in process");
}
NBENCH_CONTEXT(context);

const char *const context_line = "{\"context\":\"unit\",\"value\":\"in "
                                 "process\"}\n";

// An instance of a case, and a run of it.
nbench::Instance instance_of(const nbench::Case &c, int row = -1,
                             int thread_count = 1) {
  nbench::Instance instance;
  instance.c = &c;
  instance.row = row;
  instance.thread_count = thread_count;
  return instance;
}

// The process as nbench::main leaves it: the counters, the context hook.
struct Process {
  Process() { reset(); }
  ~Process() { reset(); }
  static void reset() {
    nbench::Counters::configure(nullptr, 0);
    refuse_context = false;
  }
};

} // namespace

NTEST("instance/name") {
  char name[nbench::max_name];
  instance_of(plain_case).name(name);
  NTEST_CHECK_STR_EQ(name, "unit/plain");
  instance_of(args_case, 0).name(name);
  NTEST_CHECK_STR_EQ(name, "unit/args/size:1/2");
  instance_of(args_case, 1).name(name);
  NTEST_CHECK_STR_EQ(name, "unit/args/size:3");
  // threads:N when the case gives threads
  instance_of(threads_case, -1, 4).name(name);
  NTEST_CHECK_STR_EQ(name, "unit/threads/threads:4");
  instance_of(big_case, 0).name(name);
  NTEST_CHECK_STR_EQ(name, "unit/big/18446744073709551615");
  // max_name - 1 bytes at most
  instance_of(long_case).name(name);
  NTEST_CHECK_EQ(nbench::platform::length(name), nbench::max_name - 1);
  NTEST_CHECK(unit::begins(long_name.text, name));
}

NTEST("instance/arg") {
  const nbench::Instance first = instance_of(args_case, 0);
  NTEST_CHECK_EQ(first.arg(0), 1u);
  NTEST_CHECK_EQ(first.arg(1), 2u);
  // past the row's width, or of none: 0
  NTEST_CHECK_EQ(first.arg(2), 0u);
  NTEST_CHECK_EQ(first.arg(-1), 0u);
  const nbench::Instance second = instance_of(args_case, 1);
  NTEST_CHECK_EQ(second.arg(0), 3u);
  NTEST_CHECK_EQ(second.arg(1), 0u);
  NTEST_CHECK_EQ(instance_of(plain_case).arg(0), 0u);
}

NTEST("state/fixed") {
  // exactly the iterations of the run, known before the loop
  const nbench::Instance instance = instance_of(args_case, 1);
  nbench::Run run(&instance, 5, false);
  {
    nbench::State s(run, 0);
    NTEST_CHECK_EQ(s.iterations(), 5u);
    NTEST_CHECK_EQ(s.arg(0), 3u);
    NTEST_CHECK_EQ(s.threads(), 1);
    NTEST_CHECK_EQ(s.thread_index(), 0);
    int n = 0;
    for ([[maybe_unused]] auto _ : s) {
      ++n;
    }
    s.complete();
    NTEST_CHECK_EQ(n, 5);
    NTEST_CHECK_EQ(s.iterations(), 5u);
    NTEST_CHECK(!s.failed());
  }
  NTEST_CHECK_EQ(run.ran.load(), 5u);
  NTEST_CHECK_EQ(run.operations.load(), 5u);
  NTEST_CHECK_EQ(run.error.load(), nullptr);
  NTEST_CHECK_LE(run.start.load(), run.stop.load());
  NTEST_CHECK_EQ(run.has_manual.load(), 0);
}

NTEST("state/no_iterations") {
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 0, false);
  nbench::State s(run, 0);
  int n = 0;
  for ([[maybe_unused]] auto _ : s) {
    ++n;
  }
  s.complete();
  NTEST_CHECK_EQ(n, 0);
  NTEST_CHECK_EQ(run.ran.load(), 0u);
  NTEST_CHECK_EQ(run.error.load(), nullptr);
}

NTEST("state/keep_running") {
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 4, false);
  nbench::State s(run, 0);
  int n = 0;
  while (s.keep_running()) {
    ++n;
  }
  s.complete();
  NTEST_CHECK_EQ(n, 4);
  NTEST_CHECK_EQ(run.operations.load(), 4u);
}

NTEST("state/operations") {
  // per iteration, or in all
  const nbench::Instance instance = instance_of(plain_case);
  {
    nbench::Run run(&instance, 5, false);
    nbench::State s(run, 0);
    for ([[maybe_unused]] auto _ : s) {
    }
    s.operations(3);
    s.complete();
    NTEST_CHECK_EQ(run.operations.load(), 15u);
  }
  {
    nbench::Run run(&instance, 5, false);
    nbench::State s(run, 0);
    for ([[maybe_unused]] auto _ : s) {
    }
    s.operations(3);
    s.total_operations(7);
    s.complete();
    NTEST_CHECK_EQ(run.operations.load(), 7u);
  }
}

NTEST("state/left_early") {
  // a loop left early ends there: the iterations this thread ran
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 10, false);
  nbench::State s(run, 0);
  int n = 0;
  for ([[maybe_unused]] auto _ : s) {
    if (++n == 3) {
      break;
    }
  }
  NTEST_CHECK_EQ(s.iterations(), 3u);
  s.complete();
  NTEST_CHECK_EQ(run.ran.load(), 3u);
  NTEST_CHECK_EQ(run.operations.load(), 3u);
}

NTEST("state/calibrates") {
  // within the loop, until it ran enough (here the minimum iterations), at
  // most twice as many; known once the loop ended
  nbench::Limits limits;
  limits.min_time_ns = 1000000000000u;
  limits.min_iterations = 1000;
  nbench::Policy policy(limits);
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 0, false, &policy);
  nbench::State s(run, 0);
  NTEST_CHECK_EQ(s.iterations(), 0u);
  uint64_t n = 0;
  for ([[maybe_unused]] auto _ : s) {
    ++n;
  }
  s.complete();
  NTEST_CHECK_GE(n, 1000u);
  NTEST_CHECK_LE(n, 2000u);
  NTEST_CHECK_EQ(s.iterations(), n);
  NTEST_CHECK_EQ(run.iterations, n);
  NTEST_CHECK_EQ(run.ran.load(), n);
}

NTEST("state/min_time") {
  // until it ran a millisecond: its run took that at least
  nbench::Limits limits;
  limits.min_time_ns = 1000000;
  nbench::Policy policy(limits);
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 0, false, &policy);
  nbench::State s(run, 0);
  for ([[maybe_unused]] auto _ : s) {
    nbench::clobber();
  }
  s.complete();
  NTEST_CHECK_GT(run.ran.load(), 0u);
  NTEST_CHECK_GE(run.stop.load() - run.start.load(), 1000000u);
}

NTEST("state/pause") {
  // a case that pauses is timed by the time it ran unpaused, ended paused
  // or not
  const nbench::Instance instance = instance_of(plain_case);
  for (bool resumes : {true, false}) {
    NTEST_INFO("resumes ", resumes);
    nbench::Run run(&instance, 10, false);
    nbench::State s(run, 0);
    for ([[maybe_unused]] auto _ : s) {
      s.pause();
      s.pause();
      if (resumes) {
        s.resume();
      }
    }
    s.complete();
    NTEST_CHECK_EQ(run.ran.load(), 10u);
    NTEST_CHECK_EQ(run.has_manual.load(), 1);
    NTEST_CHECK_LE(run.manual.load(), run.stop.load() - run.start.load());
  }
}

NTEST("state/set_ns") {
  // the longest any thread set
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 1, false);
  nbench::State s(run, 0);
  NTEST_CHECK_EQ(run.has_manual.load(), 0);
  s.set_ns(5);
  s.set_ns(3);
  NTEST_CHECK_EQ(run.has_manual.load(), 1);
  NTEST_CHECK_EQ(run.manual.load(), 5u);
}

NTEST("state/fail") {
  // the first message stays; a loop after it does not run
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 5, false);
  nbench::State s(run, 0);
  NTEST_CHECK(!s.failed());
  s.fail("first");
  s.fail("second");
  NTEST_CHECK(s.failed());
  int n = 0;
  for ([[maybe_unused]] auto _ : s) {
    ++n;
  }
  s.complete();
  NTEST_CHECK_EQ(n, 0);
  NTEST_CHECK_STR_EQ(run.error.load(), "first");
}

NTEST("state/no_loop") {
  // a case that never ran its loop fails, and arrives at the barrier
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 5, false);
  nbench::State s(run, 0);
  s.complete();
  NTEST_CHECK_STR_EQ(run.error.load(), "the case did not run its loop");
  NTEST_CHECK_EQ(run.arrived.load(), 1);
  NTEST_CHECK_EQ(run.operations.load(), 0u);
}

NTEST("state/add") {
  // summed by name, in order of first report; max_user names at most
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 1, false);
  nbench::State s(run, 0);
  char again[] = "hits";
  s.add("hits", 2);
  s.add("misses", -1);
  s.add(again, 3);
  NTEST_REQUIRE_EQ(run.sum_count, 2);
  NTEST_CHECK_STR_EQ(run.sums[0].name, "hits");
  NTEST_CHECK_EQ(run.sums[0].total.load(), 5);
  NTEST_CHECK_STR_EQ(run.sums[1].name, "misses");
  NTEST_CHECK_EQ(run.sums[1].total.load(), -1);
  static char names[nbench::max_user + 1][4];
  for (int k = 0; k <= nbench::max_user; ++k) {
    names[k][0] = 'k';
    names[k][1] = static_cast<char>('0' + k / 10);
    names[k][2] = static_cast<char>('0' + k % 10);
    s.add(names[k], k);
  }
  NTEST_CHECK_EQ(run.sum_count, nbench::max_user);
  NTEST_CHECK_STR_EQ(run.sums[nbench::max_user - 1].name, "k29");
  NTEST_CHECK_EQ(run.sums[0].total.load(), 5);
}

NTEST("state/counter") {
  // the last value set of a name wins; a sub-case's are its own, its name
  // compared by text
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 1, false);
  nbench::State s(run, 0);
  char sub[] = "call";
  s.counter("v", 1.5);
  s.counter("call", "v", 3.0);
  s.counter("v", 2.5);
  s.counter(sub, "v", 4.0);
  s.counter(sub, "w", 5.0);
  NTEST_REQUIRE_EQ(run.value_count, 3);
  NTEST_CHECK_EQ(run.values[0].sub, nullptr);
  NTEST_CHECK_STR_EQ(run.values[0].name, "v");
  NTEST_CHECK_EQ(run.values[0].value, 2.5);
  NTEST_CHECK_STR_EQ(run.values[1].sub, "call");
  NTEST_CHECK_STR_EQ(run.values[1].name, "v");
  NTEST_CHECK_EQ(run.values[1].value, 4.0);
  NTEST_CHECK_STR_EQ(run.values[2].name, "w");
  NTEST_CHECK_EQ(run.values[2].value, 5.0);
  static char names[nbench::max_user + 1][4];
  for (int k = 0; k <= nbench::max_user; ++k) {
    names[k][0] = 'k';
    names[k][1] = static_cast<char>('0' + k / 10);
    names[k][2] = static_cast<char>('0' + k % 10);
    s.counter(names[k], k);
  }
  NTEST_CHECK_EQ(run.value_count, nbench::max_user);
  NTEST_CHECK_EQ(run.values[0].value, 2.5);
}

NTEST_F(Process, "state/add_counts") {
  // counts of threads of the case's own: an event not counted, the first
  // reason why; one counted part of the time, the least share
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 1, true);
  nbench::State s(run, 0);
  nbench::Counts counts{};
  for (int k = 0; k < nbench::Counters::N; ++k) {
    counts.value[k] = 0;
    counts.error[k] = 0;
    counts.share[k] = 1;
  }
  counts.value[0] = 10;
  counts.value[1] = -1;
  counts.error[1] = 13;
  counts.value[2] = 5;
  counts.share[2] = 0.5;
  counts.value[3] = -1;
  // past the counters (6): not looked at
  counts.value[6] = -1;
  counts.error[6] = 13;
  s.add_counts(counts, 3);
  counts.value[0] = 20;
  counts.error[1] = 1;
  counts.share[2] = 0.25;
  s.add_counts(counts, -1);
  NTEST_CHECK_EQ(run.totals[0].load(), 30);
  NTEST_CHECK_EQ(run.uncounted[0].load(), 0);
  NTEST_CHECK_EQ(run.share[0].load(), 1000000u);
  NTEST_CHECK_EQ(run.uncounted[1].load(), 13);
  NTEST_CHECK_EQ(run.totals[2].load(), 10);
  NTEST_CHECK_EQ(run.share[2].load(), 250000u);
  NTEST_CHECK_EQ(run.uncounted[3].load(), nbench::Counters::unavailable);
  NTEST_CHECK_EQ(run.uncounted[6].load(), 0);
  NTEST_CHECK_EQ(run.faults.load(), 3);
  NTEST_CHECK_EQ(run.faults_missing.load(), 1);
}

NTEST("state/counting_off") {
  // a run without counting: every counter off, which the report leaves out
  const nbench::Instance instance = instance_of(plain_case);
  nbench::Run run(&instance, 3, false);
  nbench::State s(run, 0);
  for ([[maybe_unused]] auto _ : s) {
  }
  s.complete();
  for (int k = 0; k < nbench::Counters::N; ++k) {
    NTEST_CHECK_EQ(run.uncounted[k].load(), nbench::Counters::off);
  }
}

// Appends text to a line being made.
struct Text {
  char text[4096];
  size_t n = 0;
  Text &add(const char *part) {
    for (; *part != '\0' && n + 1 < sizeof text; ++part) {
      text[n++] = *part;
    }
    text[n] = '\0';
    return *this;
  }
  Text &add(int64_t value) {
    char digits[24];
    int k = 0;
    do {
      digits[k++] = static_cast<char>('0' + value % 10);
      value /= 10;
    } while (value != 0);
    while (k > 0) {
      const char digit[2] = {digits[--k], '\0'};
      add(digit);
    }
    return *this;
  }
};

NTEST_F(Process, "main/list") {
  // the protocol line, then a line of each case in order registered: its
  // name and where it is registered, which every instance of a case has
  // (escaped as JSON); nothing else
  Text expected;
  expected.add("{\"protocol\":4}\n");
  struct Listed {
    const char *name;
    int line;
  };
  static const Listed listed[] = {
      {"unit/plain", 1},
      {"unit/args/size:1/2", 2},
      {"unit/args/size:3", 2},
      {"unit/threads/threads:1", 3},
      {"unit/threads/threads:2", 3},
      {"unit/fixed", 4},
      {"unit/own", 5},
      {"unit/clash/count", 6},
      {"unit/clash/value", 7},
      {"unit/clash/both", 8},
      {"unit/fails", 9},
      {"unit/idle", 10},
      {"unit/big/18446744073709551615", 11},
  };
  for (const Listed &l : listed) {
    expected.add("{\"case\":\"").add(l.name).add("\",\"file\":\"unit.cpp\",");
    expected.add("\"line\":").add(l.line).add("}\n");
  }
  // a name of max_name - 1 bytes at most
  char cut[nbench::max_name] = {};
  for (size_t i = 0; i + 1 < nbench::max_name; ++i) {
    cut[i] = long_name.text[i];
  }
  expected.add("{\"case\":\"").add(cut);
  expected.add("\",\"file\":\"unit.cpp\",\"line\":12}\n");
  expected.add("{\"case\":\"unit/"
               "\\\"quoted\\\"\\\\name\",\"file\":\"dir\\\\\\\"x\\\".cpp\",");
  expected.add("\"line\":13}\n");
  unit::Capture capture;
  const int status = unit::run_main(capture, {"--list"});
  NTEST_INFO("output ", capture.out());
  NTEST_CHECK_EQ(status, 0);
  NTEST_CHECK(unit::begins(capture.out(), expected.text));
  NTEST_CHECK_EQ(unit::lines(capture.out()), 20);
  NTEST_CHECK_STR_EQ(capture.err(), "");
  // of NBENCH: this file, the line of its NBENCH (of one over two lines, the
  // first with GCC, the last with Clang)
  for (const char *name :
       {"unit/pair<int, long>/1/threads:1", "unit/pair<int, long>/1/threads:2",
        "unit/pair<int, long>/2/threads:1",
        "unit/pair<int, long>/2/threads:2"}) {
    bool found = false;
    for (int line : {pair_line, pair_line + 1}) {
      Text one;
      one.add("{\"case\":\"").add(name).add("\",\"file\":\"").add(__FILE__);
      one.add("\",\"line\":").add(line).add("}\n");
      found = found || unit::has(capture.out(), one.text);
    }
    NTEST_INFO("case ", name);
    NTEST_CHECK(found);
  }
}

NTEST_F(Process, "main/context_refuses") {
  // a hook that returns false stops the program, --list too
  refuse_context = true;
  {
    unit::Capture capture;
    NTEST_CHECK_EQ(unit::run_main(capture, {"--list"}), 1);
    NTEST_CHECK_STR_EQ(capture.out(), "");
  }
  {
    unit::Capture capture;
    NTEST_CHECK_EQ(unit::run_main(capture, {"--run", "unit/plain"}), 1);
    NTEST_CHECK_STR_EQ(capture.out(), "{\"protocol\":4}\n");
  }
}

NTEST_F(Process, "main/run") {
  // the protocol line, the context, the result
  unit::Capture capture;
  const int status = unit::run_main(
      capture, {"--run", "unit/plain", "--iterations", "3", "--no-counters"});
  NTEST_INFO("output ", capture.out());
  NTEST_CHECK_EQ(status, 0);
  const char *out = capture.out();
  NTEST_REQUIRE(unit::begins(out, "{\"protocol\":4}\n"));
  out += sizeof "{\"protocol\":4}\n" - 1;
  NTEST_REQUIRE(unit::begins(out, context_line));
  out += nbench::platform::length(context_line);
  NTEST_CHECK(unit::begins(out, "{\"case\":\"unit/plain\",\"threads\":1,"
                                "\"iterations\":3,\"operations\":3,\"ns\":"));
  NTEST_CHECK(unit::has(out, ",\"per_op\":{"));
  NTEST_CHECK(unit::has(out, "},\"values\":{"));
  // counting off: no counter, and none said uncounted
  NTEST_CHECK(!unit::has(out, "instructions"));
  NTEST_CHECK(!unit::has(out, "uncounted"));
  NTEST_CHECK(unit::ends(out, "}}\n"));
  NTEST_CHECK_EQ(unit::lines(capture.out()), 3);
  NTEST_CHECK_STR_EQ(capture.err(), "");
}

NTEST_F(Process, "main/iterations") {
  // the case's own, or --iterations in its place
  {
    unit::Capture capture;
    NTEST_CHECK_EQ(
        unit::run_main(capture, {"--run", "unit/fixed", "--no-counters"}), 0);
    NTEST_CHECK(unit::has(capture.out(), "\"iterations\":7,"));
  }
  {
    unit::Capture capture;
    NTEST_CHECK_EQ(
        unit::run_main(capture, {"--run", "unit/fixed", "--iterations", "2",
                                 "--no-counters"}),
        0);
    NTEST_CHECK(unit::has(capture.out(), "\"iterations\":2,"));
  }
}

NTEST_F(Process, "main/calibrates") {
  // to the minimum iterations, at most twice as many
  unit::Capture capture;
  const int status = unit::run_main(
      capture, {"--run", "unit/plain", "--min-iterations", "100",
                "--min-time-ns", "1000000000000", "--no-counters"});
  NTEST_INFO("output ", capture.out());
  NTEST_CHECK_EQ(status, 0);
  const int64_t n = unit::number_after(capture.out(), "\"iterations\":");
  NTEST_CHECK_GE(n, 100);
  NTEST_CHECK_LE(n, 200);
  NTEST_CHECK_EQ(unit::number_after(capture.out(), "\"operations\":"), n);
}

NTEST_F(Process, "main/repetitions") {
  unit::Capture capture;
  const int status = unit::run_main(
      capture, {"--run", "unit/fixed", "--repetitions", "2", "--no-counters"});
  NTEST_INFO("output ", capture.out());
  NTEST_CHECK_EQ(status, 0);
  NTEST_CHECK_EQ(unit::lines(capture.out()), 4);
  NTEST_CHECK(unit::has(capture.out(),
                        "\n{\"case\":\"unit/fixed\",\"repetition\":0,"
                        "\"threads\":1,\"iterations\":7,"));
  NTEST_CHECK(unit::has(capture.out(),
                        "\n{\"case\":\"unit/fixed\",\"repetition\":1,"
                        "\"threads\":1,\"iterations\":7,"));
}

NTEST_F(Process, "main/own") {
  // the case's counts per operation, its values, a line of each sub-case
  // after it, their values in order of first report
  unit::Capture capture;
  const int status = unit::run_main(
      capture, {"--run", "unit/own", "--iterations", "4", "--no-counters"});
  NTEST_INFO("output ", capture.out());
  NTEST_CHECK_EQ(status, 0);
  NTEST_CHECK_EQ(unit::lines(capture.out()), 5);
  NTEST_CHECK(unit::has(capture.out(), "\"hits\":6},\"values\":{"));
  NTEST_CHECK(unit::has(capture.out(), "\"ratio\":0.25}}\n"));
  NTEST_CHECK(unit::ends(capture.out(),
                         "}}\n"
                         "{\"case\":\"unit/own/call\",\"parent\":\"unit/own\","
                         "\"values\":{\"p50_ns\":1.5,\"p99_ns\":2.5}}\n"
                         "{\"case\":\"unit/own/other\",\"parent\":\"unit/"
                         "own\",\"values\":{\"x\":1}}\n"));
}

NTEST_F(Process, "main/refused_keys") {
  // a case whose own key is the harness's, or both a count and a value,
  // fails with an error naming the key
  struct Refused {
    const char *name, *line;
  };
  static const Refused refused[] = {
      {"unit/clash/count",
       "{\"case\":\"unit/clash/count\",\"error\":\"the case's metric "
       "\\\"cycles\\\" is a key nbench reports itself\"}\n"},
      {"unit/clash/value",
       "{\"case\":\"unit/clash/value\",\"error\":\"the case's metric "
       "\\\"iterations\\\" is a key nbench reports itself\"}\n"},
      {"unit/clash/both",
       "{\"case\":\"unit/clash/both\",\"error\":\"the case's metric "
       "\\\"bytes\\\" is both a count (add) and a value (counter)\"}\n"},
      {"unit/fails",
       "{\"case\":\"unit/fails\",\"error\":\"failed on purpose\"}\n"},
      {"unit/idle", "{\"case\":\"unit/idle\",\"error\":\"the case did not run "
                    "its loop\"}\n"},
  };
  for (const Refused &r : refused) {
    NTEST_INFO("case ", r.name);
    unit::Capture capture;
    const int status = unit::run_main(
        capture, {"--run", r.name, "--iterations", "2", "--no-counters"});
    NTEST_INFO("output ", capture.out());
    NTEST_CHECK_EQ(status, 1);
    NTEST_CHECK_EQ(unit::lines(capture.out()), 3);
    NTEST_CHECK(unit::ends(capture.out(), r.line));
  }
}

NTEST_F(Process, "main/no_such_case") {
  {
    unit::Capture capture;
    NTEST_CHECK_EQ(unit::run_main(capture, {"--run", "unit/none"}), 1);
    NTEST_CHECK(
        unit::ends(capture.out(),
                   "{\"case\":\"unit/none\",\"error\":\"no such case\"}\n"));
    NTEST_CHECK_STR_EQ(capture.err(), "no such case\n");
  }
  {
    // by hand: the context on stderr, then why
    unit::Capture capture;
    NTEST_CHECK_EQ(unit::run_main(capture, {"--filter", "unit/none"}), 1);
    NTEST_CHECK_STR_EQ(capture.out(), "");
    NTEST_CHECK_STR_EQ(capture.err(), "unit: in process\nno such case\n");
  }
}

NTEST_F(Process, "main/threads") {
  // a case of several threads, each running the iterations
  unit::Capture capture;
  const int status =
      unit::run_main(capture, {"--run", "unit/threads/threads:2",
                               "--iterations", "100", "--no-counters"});
  NTEST_INFO("output ", capture.out());
#if defined(NBENCH_FREESTANDING)
  // freestanding: no threads
  NTEST_CHECK_EQ(status, 1);
  NTEST_CHECK(unit::ends(capture.out(),
                         "{\"case\":\"unit/threads/threads:2\",\"error\":"
                         "\"cannot start a thread\"}\n"));
#else
  NTEST_CHECK_EQ(status, 0);
  NTEST_CHECK(unit::has(capture.out(),
                        "{\"case\":\"unit/threads/threads:2\",\"threads\":2,"
                        "\"iterations\":100,\"operations\":200,"));
#endif
}

NTEST_F(Process, "main/filter") {
  // every case whose name has the text, as JSON lines
  unit::Capture capture;
  const int status =
      unit::run_main(capture, {"--json", "--filter", "unit/args",
                               "--iterations", "1", "--no-counters"});
  NTEST_INFO("output ", capture.out());
  NTEST_CHECK_EQ(status, 0);
  NTEST_CHECK_EQ(unit::lines(capture.out()), 4);
  NTEST_CHECK(unit::begins(capture.out(), "{\"protocol\":4}\n"));
  NTEST_CHECK(unit::has(capture.out(),
                        "}\n{\"case\":\"unit/args/size:1/2\",\"threads\":1,"));
  NTEST_CHECK(unit::has(capture.out(),
                        "}\n{\"case\":\"unit/args/size:3\",\"threads\":1,"));
}

NTEST_F(Process, "main/table") {
  // by hand: a line of each case, its name in 48 columns, its time per
  // operation and iterations; the context on stderr
  unit::Capture capture;
  const int status =
      unit::run_main(capture, {"--filter", "unit/plain", "--iterations", "10",
                               "--no-counters"});
  NTEST_INFO("output ", capture.out());
  NTEST_CHECK_EQ(status, 0);
  NTEST_CHECK(unit::begins(capture.out(),
                           "unit/plain                                      "));
  NTEST_CHECK(unit::has(capture.out(), " ns/op"));
  NTEST_CHECK(!unit::has(capture.out(), "cycles"));
  NTEST_CHECK(unit::ends(capture.out(), " ns/op         10.00 it\n"));
  NTEST_CHECK_EQ(capture.out_size(), 48u + 12 + 6 + 14 + 3 + 1);
  NTEST_CHECK_STR_EQ(capture.err(), "unit: in process\n");
}

NTEST_F(Process, "main/counter") {
  // --counter: the counter counted, or said why not; no other
  unit::Capture capture;
  const int status =
      unit::run_main(capture, {"--run", "unit/plain", "--iterations", "10",
                               "--counter", "cycles"});
  NTEST_INFO("output ", capture.out());
  NTEST_CHECK_EQ(status, 0);
  const bool counted = unit::has(capture.out(), "\"per_op\":{\"cycles\":");
  const bool uncounted = unit::has(capture.out(), "\"uncounted\":{\"cycles\":");
  NTEST_CHECK(counted != uncounted);
  NTEST_CHECK(!unit::has(capture.out(), "instructions"));
#if !defined(NBENCH_PERF)
  NTEST_CHECK(unit::has(capture.out(),
                        "\"uncounted\":{\"cycles\":\"this build has no "
                        "counter for it\"}"));
#endif
  NTEST_CHECK_EQ(nbench::Counters::size(), 1);
}

NTEST_F(Process, "main/counter_configures") {
  // --counter sets the process's counters, in the order first given
  unit::Capture capture;
  const int status = unit::run_main(
      capture, {"--counter", "instructions", "--counter", "raw=4:0x3c/uk",
                "--counter", "instructions=0:1/k", "--list"});
  NTEST_CHECK_EQ(status, 0);
  NTEST_CHECK_STR_EQ(capture.err(), "");
  NTEST_REQUIRE_EQ(nbench::Counters::size(), 2);
  NTEST_CHECK_STR_EQ(nbench::Counters::name(0), "instructions");
  NTEST_CHECK_STR_EQ(nbench::Counters::name(1), "raw");
}

NTEST_F(Process, "main/accepted") {
  // every option with its value; --list lists
  unit::Capture capture;
  const int status = unit::run_main(
      capture, {"--min-time-ns", "18446744073709551615", "--max-wall-ns", "0",
                "--min-iterations", "5", "--stable-ppm", "100", "--repetitions",
                "3", "--iterations", "9", "--no-counters", "--json", "--filter",
                "x", "--run", "unit/plain", "--list"});
  NTEST_CHECK_EQ(status, 0);
  NTEST_CHECK(unit::begins(capture.out(), "{\"protocol\":4}\n"
                                          "{\"case\":\"unit/plain\","));
  NTEST_CHECK_STR_EQ(capture.err(), "");
}

NTEST_F(Process, "main/usage") {
  // a line naming the argument (and why), the usage on stderr, exit 2
  struct Usage {
    const char *arguments[20];
    const char *taken;
  };
  static const Usage usages[] = {
      {{"--bogus"}, "--bogus"},
      {{"--list", "extra"}, "extra"},
      {{"--run"}, "--run"},
      {{"--filter"}, "--filter"},
      {{"--min-time-ns", "abc"}, "--min-time-ns"},
      {{"--min-time-ns", "18446744073709551616"}, "--min-time-ns"},
      {{"--max-wall-ns", "-1"}, "--max-wall-ns"},
      {{"--min-iterations"}, "--min-iterations"},
      {{"--stable-ppm", "1.5"}, "--stable-ppm"},
      {{"--iterations", "0x10"}, "--iterations"},
      {{"--repetitions", "0"}, "--repetitions"},
      {{"--cpus", "3-1"}, "--cpus"},
      {{"--cpus", "x"}, "--cpus"},
      {{"--counter"}, "--counter"},
      {{"--counter", "Bad"},
       "--counter Bad: a counter's name is of a-z, 0-9 and _, 63 at most"},
      {{"--counter", "cpu_ns"},
       "--counter cpu_ns: no default event has that name: give it as "
       "NAME=TYPE:CONFIG"},
      {{"--counter", "cpu_ns=0:1"},
       "--counter cpu_ns=0:1: a key the harness reports itself"},
      {{"--counter", "cycles", "--counter", "iterations=0:0"},
       "--counter iterations=0:0: a key the harness reports itself"},
      {{"--counter", "x=0:1:"},
       "--counter x=0:1:: an event is TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]: "
       "numbers decimal or 0x hex, TYPE of 32 bits, MODES of u, k, h"},
      {{"--counter", "cycles", "--no-counters"},
       "--counter with --no-counters"},
      {{"--no-counters", "--counter", "cycles", "--list"},
       "--counter with --no-counters"},
  };
  for (const Usage &u : usages) {
    NTEST_INFO("taken ", u.taken);
    int count = 0;
    while (count < 20 && u.arguments[count] != nullptr) {
      ++count;
    }
    unit::Capture capture;
    const int status = unit::run_main(capture, u.arguments, count);
    Process::reset();
    NTEST_CHECK_EQ(status, 2);
    NTEST_CHECK_STR_EQ(capture.out(), "");
    char line[256] = "nbench: cannot take ";
    size_t n = nbench::platform::length(line);
    for (const char *p = u.taken; *p != '\0'; ++p) {
      line[n++] = *p;
    }
    for (const char *p = " (protocol 4)\nusage: "; *p != '\0'; ++p) {
      line[n++] = *p;
    }
    line[n] = '\0';
    NTEST_CHECK(unit::begins(capture.err(), line));
    NTEST_INFO("stderr ", capture.err());
    NTEST_CHECK_EQ(unit::lines(capture.err()), 6);
  }
  {
    // 16 events at most
    const char *arguments[34];
    for (int k = 0; k < 34; k += 2) {
      arguments[k] = "--counter";
      arguments[k + 1] = "cycles";
    }
    unit::Capture capture;
    NTEST_CHECK_EQ(unit::run_main(capture, arguments, 34), 2);
    NTEST_CHECK(unit::begins(
        capture.err(),
        "nbench: cannot take --counter cycles: more than 16 events "
        "(protocol 4)\n"));
  }
}

NTEST_MAIN();
