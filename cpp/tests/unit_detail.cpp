//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// What only a header-only build declares (namespace detail, of the
// definitions a library compiles once): the table's text, and the keys a
// case may not take. Linked, none of these.
#include "unit.hpp"

#if !defined(NBENCH_LINKED)

NTEST("detail/text") {
  nbench::detail::Text text;
  text.add("ab").pad(5).add("c").pad(2);
  NTEST_CHECK_STR_EQ(text.chars(), "ab   c");
  // 511 bytes at most, and its end
  nbench::detail::Text full;
  for (int i = 0; i < 60; ++i) {
    full.add("0123456789");
  }
  full.pad(1000);
  NTEST_CHECK_EQ(nbench::platform::length(full.chars()), 511u);
}

NTEST("detail/text_number") {
  // two decimals below 1000, none above, right-aligned; never negative
  struct Number {
    double value;
    size_t width;
    const char *text;
  };
  static const Number numbers[] = {
      {0, 0, "0.00"},         {0.5, 6, "  0.50"},   {12.5, 0, "12.50"},
      {999.994, 0, "999.99"}, {1234.56, 0, "1234"}, {1234.56, 8, "    1234"},
      {1e6, 0, "1000000"},    {-3, 5, " 0.00"},     {7, 14, "          7.00"},
  };
  for (const Number &n : numbers) {
    NTEST_INFO("value ", n.value, " width ", n.width);
    nbench::detail::Text text;
    text.number(n.value, n.width);
    NTEST_CHECK_STR_EQ(text.chars(), n.text);
  }
}

NTEST("detail/reserved") {
  // the harness's keys, and the counters' names, which follow the counters
  NTEST_CHECK(nbench::detail::harness_key("cpu_ns"));
  NTEST_CHECK(nbench::detail::harness_key("repetition"));
  NTEST_CHECK(!nbench::detail::harness_key("cycles"));
  NTEST_CHECK(!nbench::detail::harness_key("cpu"));
  NTEST_CHECK(nbench::detail::reserved("cycles"));
  NTEST_CHECK(nbench::detail::reserved("iterations"));
  NTEST_CHECK(!nbench::detail::reserved("hits"));
  const char *spec = "mine=4:1";
  NTEST_REQUIRE_STR_EQ(nbench::Counters::configure(&spec, 1), nullptr);
  const bool mine = nbench::detail::reserved("mine");
  const bool cycles = nbench::detail::reserved("cycles");
  nbench::Counters::configure(nullptr, 0);
  NTEST_CHECK(mine);
  NTEST_CHECK(!cycles);
}

#endif
