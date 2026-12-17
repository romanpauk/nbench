//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// The platform's text helpers and CPU lists, the clocks, a case's options
// (args, threads, arg_names) and Policy, when a case has run enough.
#include "unit.hpp"

namespace platform = nbench::platform;

NTEST("platform/text") {
  NTEST_CHECK_EQ(platform::length(""), 0u);
  NTEST_CHECK_EQ(platform::length("abc"), 3u);
  NTEST_CHECK(platform::equal("", ""));
  NTEST_CHECK(platform::equal("abc", "abc"));
  NTEST_CHECK(!platform::equal("abc", "ab"));
  NTEST_CHECK(!platform::equal("ab", "abc"));
  NTEST_CHECK(!platform::equal("abc", "abd"));
  NTEST_CHECK(!platform::equal("", "a"));
  // contains: anywhere; the empty part, everywhere
  NTEST_CHECK(platform::contains("sum/4096", "sum"));
  NTEST_CHECK(platform::contains("sum/4096", "4096"));
  NTEST_CHECK(platform::contains("sum/4096", "m/4"));
  NTEST_CHECK(platform::contains("sum/4096", ""));
  NTEST_CHECK(platform::contains("", ""));
  NTEST_CHECK(platform::contains("aab", "ab"));
  NTEST_CHECK(!platform::contains("sum/4096", "4097"));
  NTEST_CHECK(!platform::contains("sum", "sum/"));
  NTEST_CHECK(!platform::contains("", "a"));
}

NTEST("platform/parse") {
  // decimal digits only, of 64 bits
  uint64_t v = 7;
  NTEST_CHECK(platform::parse("0", v));
  NTEST_CHECK_EQ(v, 0u);
  NTEST_CHECK(platform::parse("00123", v));
  NTEST_CHECK_EQ(v, 123u);
  NTEST_CHECK(platform::parse("18446744073709551615", v));
  NTEST_CHECK_EQ(v, ~uint64_t{0});
  NTEST_CHECK(!platform::parse("18446744073709551616", v));
  NTEST_CHECK(!platform::parse("99999999999999999999", v));
  NTEST_CHECK(!platform::parse("", v));
  NTEST_CHECK(!platform::parse("-1", v));
  NTEST_CHECK(!platform::parse("+1", v));
  NTEST_CHECK(!platform::parse("12a", v));
  NTEST_CHECK(!platform::parse(" 1", v));
  NTEST_CHECK(!platform::parse("0x10", v));
  NTEST_CHECK(!platform::parse("1.5", v));
}

namespace {

// The CPUs of a list, as each_cpu gives them, and whether it took it.
struct Cpus {
  uint64_t cpu[64];
  int n = 0;
  bool ok = false;
  explicit Cpus(const char *list, uint64_t refuse = ~uint64_t{0}) {
    ok = platform::each_cpu(list, [this, refuse](uint64_t c) {
      if (c == refuse || n == 64) {
        return false;
      }
      cpu[n++] = c;
      return true;
    });
  }
};

} // namespace

NTEST("platform/each_cpu") {
  {
    Cpus c("0-3,8");
    NTEST_CHECK(c.ok);
    static const uint64_t expected[] = {0, 1, 2, 3, 8};
    NTEST_REQUIRE_EQ(c.n, 5);
    for (int i = 0; i < 5; ++i) {
      NTEST_CHECK_EQ(c.cpu[i], expected[i]);
    }
  }
  {
    Cpus c("5");
    NTEST_CHECK(c.ok);
    NTEST_REQUIRE_EQ(c.n, 1);
    NTEST_CHECK_EQ(c.cpu[0], 5u);
  }
  {
    // a range of one, and the same CPU again
    Cpus c("2-2,2");
    NTEST_CHECK(c.ok);
    NTEST_CHECK_EQ(c.n, 2);
  }
  {
    Cpus c("999999");
    NTEST_CHECK(c.ok);
    NTEST_CHECK_EQ(c.cpu[0], 999999u);
  }
  static const char *const refused[] = {
      "",    "3-1", "1,", ",1",  "1,,2", "a",       "1-",       "-1",
      "1-a", "1 ",  " 1", "1;2", "0x1",  "1000000", "0-1000000"};
  for (const char *list : refused) {
    NTEST_INFO("list \"", list, "\"");
    NTEST_CHECK(!Cpus(list).ok);
  }
  // take refuses one: the list is refused
  NTEST_CHECK(!Cpus("0-3", 2).ok);
  NTEST_CHECK(Cpus("0-3", 4).ok);
}

NTEST("platform/clocks") {
  const uint64_t a = platform::now_ns();
  const uint64_t b = platform::now_ns();
  NTEST_CHECK_GT(a, 0u);
  NTEST_CHECK_GE(b, a);
  // measured once, then the same
  const double rate = nbench::ticks_per_ns();
  NTEST_CHECK_GT(rate, 0.0);
  NTEST_CHECK_EQ(nbench::ticks_per_ns(), rate);
}

NTEST("options/args") {
  // a row of at most max_args, at most max_rows rows
  const nbench::args a{{1, 2, 3, 4, 5}, {}, {7}};
  NTEST_CHECK_EQ(a.rows, 3);
  NTEST_CHECK_EQ(a.width[0], nbench::max_args);
  NTEST_CHECK_EQ(a.row[0][3], 4u);
  NTEST_CHECK_EQ(a.width[1], 0);
  NTEST_CHECK_EQ(a.width[2], 1);
  NTEST_CHECK_EQ(a.row[2][0], 7u);
#define NBENCH_UNIT_ROWS8 {1}, {2}, {3}, {4}, {5}, {6}, {7}, {8}
  const nbench::args many{
      NBENCH_UNIT_ROWS8, NBENCH_UNIT_ROWS8, NBENCH_UNIT_ROWS8,
      NBENCH_UNIT_ROWS8, NBENCH_UNIT_ROWS8, NBENCH_UNIT_ROWS8,
      NBENCH_UNIT_ROWS8, NBENCH_UNIT_ROWS8, NBENCH_UNIT_ROWS8};
#undef NBENCH_UNIT_ROWS8
  NTEST_CHECK_EQ(many.rows, nbench::max_rows);
  NTEST_CHECK_EQ(many.row[nbench::max_rows - 1][0], 8u);
}

NTEST("options/threads") {
  // counts of 1 to max_threads, at most max_thread_counts of them
  const nbench::threads t{0, -1, 1, 1024, 1025, 4};
  NTEST_REQUIRE_EQ(t.n, 3);
  NTEST_CHECK_EQ(t.count[0], 1);
  NTEST_CHECK_EQ(t.count[1], 1024);
  NTEST_CHECK_EQ(t.count[2], 4);
  const nbench::threads many{1,  2,  3,  4,  5,  6,  7,  8, 9,
                             10, 11, 12, 13, 14, 15, 16, 17};
  NTEST_CHECK_EQ(many.n, nbench::max_thread_counts);
  NTEST_CHECK_EQ(many.count[15], 16);
}

NTEST("options/arg_names") {
  const nbench::arg_names n{"a", "b", "c", "d", "e"};
  NTEST_CHECK_STR_EQ(n.name[0], "a");
  NTEST_CHECK_STR_EQ(n.name[3], "d");
  const nbench::arg_names one{"size"};
  NTEST_CHECK_STR_EQ(one.name[0], "size");
  NTEST_CHECK_STR_EQ(one.name[1], nullptr);
}

NTEST("policy/limits") {
  // enough once it ran the minimum time, the maximum wall time (0: none)
  // or the minimum iterations (0: none)
  nbench::Limits limits;
  limits.min_time_ns = 1000;
  {
    nbench::Policy p(limits);
    NTEST_CHECK(!p.enough(999, ~uint64_t{0}, ~uint64_t{0}));
    NTEST_CHECK(p.enough(1000, 0, 1));
  }
  limits.max_wall_ns = 500;
  limits.min_iterations = 10;
  {
    nbench::Policy p(limits);
    NTEST_CHECK(!p.enough(0, 499, 9));
    NTEST_CHECK(p.enough(0, 500, 1));
    NTEST_CHECK(p.enough(0, 0, 10));
    NTEST_CHECK(p.attempt(0, 0, 10));
    NTEST_CHECK(!p.attempt(10, 10, 1));
  }
}

NTEST("policy/stable") {
  // two spans in a row of a millisecond or more that agree on the time of
  // an iteration within the fraction
  nbench::Limits limits;
  limits.min_time_ns = 1000000000;
  limits.stable = 0.01;
  nbench::Policy p(limits);
  // the first span: 1000 ns an iteration, nothing to agree with
  NTEST_CHECK(!p.enough(1000000, 0, 1000));
  // shorter than a millisecond since: not a span
  NTEST_CHECK(!p.enough(1500000, 0, 1500));
  // 2000 ns an iteration, 1667, 2000: none within 1% of the one before;
  // then 1996, which is
  NTEST_CHECK(!p.enough(3000000, 0, 2000));
  NTEST_CHECK(!p.enough(4000000, 0, 2600));
  NTEST_CHECK(!p.enough(5000000, 0, 3100));
  NTEST_CHECK(p.enough(6000000, 0, 3601));
}

NTEST("policy/stable_short") {
  // the span is a quarter of a minimum time shorter than 4 ms
  nbench::Limits limits;
  limits.min_time_ns = 400000;
  limits.stable = 0.001;
  nbench::Policy p(limits);
  NTEST_CHECK(!p.enough(99999, 0, 100));
  NTEST_CHECK(!p.enough(100000, 0, 100));
  NTEST_CHECK(!p.enough(199999, 0, 199));
  NTEST_CHECK(p.enough(200000, 0, 200));
}

NTEST("policy/stable_attempts") {
  // of several threads, each attempt a span of its own
  nbench::Limits limits;
  limits.min_time_ns = 1000000000;
  limits.stable = 0.05;
  nbench::Policy p(limits);
  NTEST_CHECK(!p.attempt(1000000, 0, 100));
  NTEST_CHECK(!p.attempt(2000000, 0, 100));
  NTEST_CHECK(p.attempt(20400000, 0, 1000));
  // without stable, the time alone
  limits.stable = 0;
  nbench::Policy q(limits);
  NTEST_CHECK(!q.attempt(1000000, 0, 100));
  NTEST_CHECK(!q.attempt(1000000, 0, 100));
}
