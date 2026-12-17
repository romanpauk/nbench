//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// Histogram: its buckets (eight per power of two, exact below 8), the
// quantiles it gives of them, and the values it reports.
#include "unit.hpp"

NTEST("histogram/empty") {
  nbench::Histogram h;
  NTEST_CHECK_EQ(h.samples(), 0u);
  NTEST_CHECK_EQ(h.maximum(), 0u);
  NTEST_CHECK_EQ(h.quantile(0.0), 0u);
  NTEST_CHECK_EQ(h.quantile(0.5), 0u);
  NTEST_CHECK_EQ(h.quantile(1.0), 0u);
}

NTEST("histogram/small_exact") {
  // below 8 a bucket of each value
  nbench::Histogram h;
  for (uint64_t v = 0; v < 8; ++v) {
    h.add(v);
  }
  NTEST_CHECK_EQ(h.samples(), 8u);
  NTEST_CHECK_EQ(h.maximum(), 7u);
  NTEST_CHECK_EQ(h.quantile(0.0), 0u);
  NTEST_CHECK_EQ(h.quantile(0.125), 1u);
  NTEST_CHECK_EQ(h.quantile(0.5), 4u);
  NTEST_CHECK_EQ(h.quantile(0.875), 7u);
  NTEST_CHECK_EQ(h.quantile(1.0), 7u);
}

NTEST("histogram/bucket_bounds") {
  // a quantile is the upper bound of its value's bucket: 8 to 15 exact, 16
  // and 17 one bucket, 960 to 1023 one; below the maximum it is that bound
  struct Bound {
    uint64_t value, upper;
  };
  static const Bound bounds[] = {
      {8, 8},
      {9, 9},
      {15, 15},
      {16, 17},
      {17, 17},
      {18, 19},
      {31, 31},
      {32, 35},
      {1000, 1023},
      {960, 1023},
      {959, 959},
      {1024, 1151},
      {1u << 20, (1u << 20) + (1u << 17) - 1},
  };
  for (const Bound &b : bounds) {
    NTEST_INFO("value ", b.value);
    nbench::Histogram h;
    h.add(b.value);
    h.add(uint64_t{1} << 40);
    NTEST_CHECK_EQ(h.quantile(0.0), b.upper);
    // at most the maximum
    nbench::Histogram alone;
    alone.add(b.value);
    NTEST_CHECK_EQ(alone.quantile(0.0), b.value);
  }
}

NTEST("histogram/within_eighth") {
  // a quantile is within 12.5% of the value: its bucket's upper bound is at
  // least the value, by less than an eighth of it
  for (uint64_t v = 8; v < (uint64_t{1} << 62); v = v * 3 / 2 + 1) {
    NTEST_INFO("value ", v);
    nbench::Histogram h;
    h.add(v);
    h.add(~uint64_t{0});
    const uint64_t q = h.quantile(0.0);
    NTEST_CHECK_GE(q, v);
    NTEST_CHECK_LE(q - v, v / 8);
  }
}

NTEST("histogram/largest") {
  // the last bucket's bound is the largest value, exact as the maximum
  const uint64_t most = ~uint64_t{0};
  nbench::Histogram h;
  h.add(1);
  h.add(most);
  h.add(most - 1);
  NTEST_CHECK_EQ(h.maximum(), most);
  NTEST_CHECK_EQ(h.quantile(0.0), 1u);
  NTEST_CHECK_EQ(h.quantile(0.5), most);
  NTEST_CHECK_EQ(h.quantile(1.0), most);
}

NTEST("histogram/quantiles") {
  // of 1 ... 100: the rank's value's bucket, at most the maximum
  nbench::Histogram h;
  for (uint64_t v = 100; v >= 1; --v) {
    h.add(v);
  }
  NTEST_CHECK_EQ(h.samples(), 100u);
  NTEST_CHECK_EQ(h.maximum(), 100u);
  NTEST_CHECK_EQ(h.quantile(0.0), 1u);
  NTEST_CHECK_EQ(h.quantile(0.05), 6u);
  // the 51st value, 51, of the bucket 48 to 51
  NTEST_CHECK_EQ(h.quantile(0.5), 51u);
  // the 100th, of the bucket 96 to 103, at most the maximum
  NTEST_CHECK_EQ(h.quantile(0.99), 100u);
  NTEST_CHECK_EQ(h.quantile(1.0), 100u);
}

NTEST("histogram/report") {
  // p50_ns ... max_ns of the sub-case, the ticks over ticks per ns
  // of a run of no case: the values need none
  nbench::Instance instance;
  nbench::Run run(&instance, 1, false);
  nbench::State state(run, 0);
  nbench::Histogram h;
  for (uint64_t v = 1; v <= 1000; ++v) {
    h.add(v <= 995 ? 4 : 6000);
  }
  h.report(state, "call", 2.0);
  static const char *const names[] = {"p50_ns", "p99_ns", "p999_ns", "p9999_ns",
                                      "max_ns"};
  static const double values[] = {2.0, 2.0, 3000.0, 3000.0, 3000.0};
  NTEST_REQUIRE_EQ(run.value_count, 5);
  for (int k = 0; k < 5; ++k) {
    NTEST_INFO("value ", k);
    NTEST_CHECK_STR_EQ(run.values[k].sub, "call");
    NTEST_CHECK_STR_EQ(run.values[k].name, names[k]);
    NTEST_CHECK_EQ(run.values[k].value, values[k]);
  }
}
