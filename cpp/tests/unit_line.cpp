//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// Line, the JSON lines of the protocol, and Context, which writes them for
// the context hooks: what they write, captured.
#include "unit.hpp"

namespace {

// The line of one real value: {"v":TEXT}.
struct Real {
  double value;
  const char *text;
};

// What a Line wrote, emitted: its output, captured.
template <class Build> void line_of(unit::Capture &capture, Build build) {
  nbench::Line line;
  build(line);
  line.emit();
  capture.end();
}

} // namespace

NTEST("line/empty") {
  unit::Capture capture;
  nbench::Line().emit();
  capture.end();
  NTEST_CHECK_STR_EQ(capture.out(), "{}\n");
  NTEST_CHECK_STR_EQ(capture.err(), "");
}

NTEST("line/fields") {
  unit::Capture capture;
  line_of(capture, [](nbench::Line &line) {
    line.str("case", "a/b").num("n", 3).real("x", 0.5).str("empty", "");
  });
  NTEST_CHECK_STR_EQ(capture.out(),
                     "{\"case\":\"a/b\",\"n\":3,\"x\":0.5,\"empty\":\"\"}\n");
}

NTEST("line/escaped") {
  // quotes and backslashes escaped, control characters as \u00XX, the rest
  // (DEL, UTF-8) as they are; keys too
  unit::Capture capture;
  line_of(capture, [](nbench::Line &line) {
    line.str("q\"k", "a\"b\\c")
        .str("ctl", "\n\t\x01\x1f ")
        .str("utf8", "\xc3\xa9\x7f");
  });
  NTEST_CHECK_STR_EQ(capture.out(), "{\"q\\\"k\":\"a\\\"b\\\\c\","
                                    "\"ctl\":\"\\u000a\\u0009\\u0001\\u001f \","
                                    "\"utf8\":\"\xc3\xa9\x7f\"}\n");
}

NTEST("line/integers") {
  unit::Capture capture;
  line_of(capture, [](nbench::Line &line) {
    line.num("zero", 0)
        .num("minus", -1)
        .num("ten", 10)
        .num("min", INT64_MIN)
        .num("max", INT64_MAX);
  });
  NTEST_CHECK_STR_EQ(capture.out(), "{\"zero\":0,\"minus\":-1,\"ten\":10,"
                                    "\"min\":-9223372036854775808,"
                                    "\"max\":9223372036854775807}\n");
}

NTEST("line/reals") {
  // 15 significant digits, trailing zeros dropped; plain from 1e-5 to 1e15,
  // else with an exponent (the texts are Python's '%.15g' digits)
  static const Real reals[] = {
      {0.0, "0"},
      {-0.0, "0"},
      {1.0, "1"},
      {0.5, "0.5"},
      {-2.5, "-2.5"},
      {100.0, "100"},
      {0.25, "0.25"},
      {0.1, "0.1"},
      {0.1 + 0.2, "0.3"},
      {1.0 / 3, "0.333333333333333"},
      {2.0 / 3, "0.666666666666667"},
      {123456.789, "123456.789"},
      {1234567.0, "1234567"},
      {3.14159265358979, "3.14159265358979"},
      {9.999999999999998, "10"},
      {1e14, "100000000000000"},
      {999999999999999.0, "999999999999999"},
      {1e15, "1e15"},
      {12345678901234567.0, "1.23456789012346e16"},
      {6.02214076e23, "6.02214076e23"},
      {1e100, "1e100"},
      {-1e300, "-1e300"},
      {0.000123, "0.000123"},
      {1e-5, "0.00001"},
      {1e-6, "1e-6"},
      {1.25e-7, "1.25e-7"},
      {1e-300, "1e-300"},
      {1.7976931348623157e308, "1.79769313486232e308"},
      {2.2250738585072014e-308, "2.2250738585072e-308"},
      {4.9406564584124654e-324, "4.94065645841247e-324"},
  };
  for (const Real &r : reals) {
    NTEST_INFO("value ", r.value);
    unit::Capture capture;
    line_of(capture, [&r](nbench::Line &line) { line.real("v", r.value); });
    char expected[64] = "{\"v\":";
    size_t n = 5;
    for (const char *p = r.text; *p != '\0'; ++p) {
      expected[n++] = *p;
    }
    expected[n++] = '}';
    expected[n++] = '\n';
    expected[n] = '\0';
    NTEST_CHECK_STR_EQ(capture.out(), expected);
  }
}

NTEST("line/not_numbers") {
  // null for what is not a number: NaN and the infinities
  const double zero = 0.0;
  unit::Capture capture;
  line_of(capture, [zero](nbench::Line &line) {
    line.real("nan", zero / zero)
        .real("inf", 1.0 / zero)
        .real("minus_inf", -1.0 / zero);
  });
  NTEST_CHECK_STR_EQ(capture.out(),
                     "{\"nan\":null,\"inf\":null,\"minus_inf\":null}\n");
}

NTEST("line/nested") {
  unit::Capture capture;
  line_of(capture, [](nbench::Line &line) {
    line.str("case", "c")
        .open("per_op")
        .num("cycles", 1)
        .num("instructions", 2)
        .close()
        .open("values")
        .close()
        .open("a")
        .open("b")
        .num("c", 3)
        .close()
        .num("d", 4)
        .close()
        .num("after", 5);
  });
  NTEST_CHECK_STR_EQ(capture.out(),
                     "{\"case\":\"c\",\"per_op\":{\"cycles\":1,"
                     "\"instructions\":2},\"values\":{},"
                     "\"a\":{\"b\":{\"c\":3},\"d\":4},\"after\":5}\n");
}

NTEST("line/emit_closes") {
  // emit() closes what is open
  unit::Capture capture;
  line_of(capture, [](nbench::Line &line) {
    line.open("a").num("x", 1).open("b").num("y", 2);
  });
  NTEST_CHECK_STR_EQ(capture.out(), "{\"a\":{\"x\":1,\"b\":{\"y\":2}}}\n");
}

NTEST("line/longer_than_buffer") {
  // a line longer than the buffer (4 KiB) is written in pieces, whole
  static char value[10001];
  for (size_t i = 0; i + 1 < sizeof value; ++i) {
    value[i] = static_cast<char>(i % 7 == 6 ? '"' : 'a' + i % 26);
  }
  unit::Capture capture;
  line_of(capture, [](nbench::Line &line) {
    line.str("first", "x").str("long", value).num("last", 1);
  });
  const char *out = capture.out();
  NTEST_REQUIRE(unit::begins(out, "{\"first\":\"x\",\"long\":\""));
  NTEST_REQUIRE(unit::ends(out, "\",\"last\":1}\n"));
  // each quote escaped: 10000 bytes and 1428 backslashes
  NTEST_CHECK_EQ(capture.out_size(), sizeof "{\"first\":\"x\",\"long\":\"" - 1 +
                                         10000 + 1428 +
                                         sizeof "\",\"last\":1}\n" - 1);
  const char *p = out + sizeof "{\"first\":\"x\",\"long\":\"" - 1;
  bool same = true;
  for (size_t i = 0; i + 1 < sizeof value && same; ++i) {
    if (value[i] == '"') {
      same = *p++ == '\\';
    }
    same = same && *p++ == value[i];
  }
  NTEST_CHECK(same);
}

NTEST("line/each_emit") {
  // each emit() writes its line at once, nothing before
  unit::Capture capture;
  nbench::Line first;
  first.num("a", 1);
  nbench::Line().num("b", 2).emit();
  first.emit();
  capture.end();
  NTEST_CHECK_STR_EQ(capture.out(), "{\"b\":2}\n{\"a\":1}\n");
}

NTEST("context/json_lines") {
  unit::Capture capture;
  nbench::Context context(nbench::Context::json_lines);
  const bool put = context.put("variant", "a \"b\"");
  capture.end();
  NTEST_CHECK(put);
  NTEST_CHECK_STR_EQ(capture.out(),
                     "{\"context\":\"variant\",\"value\":\"a \\\"b\\\"\"}\n");
  NTEST_CHECK_STR_EQ(capture.err(), "");
}

NTEST("context/text") {
  // by hand: KEY: VALUE on stderr
  unit::Capture capture;
  nbench::Context context(nbench::Context::text);
  const bool put = context.put("variant", "a \"b\"");
  capture.end();
  NTEST_CHECK(put);
  NTEST_CHECK_STR_EQ(capture.out(), "");
  NTEST_CHECK_STR_EQ(capture.err(), "variant: a \"b\"\n");
}

NTEST("context/quiet") {
  // --list: nothing
  unit::Capture capture;
  nbench::Context context(nbench::Context::quiet);
  const bool put = context.put("variant", "v");
  capture.end();
  NTEST_CHECK(put);
  NTEST_CHECK_STR_EQ(capture.out(), "");
  NTEST_CHECK_STR_EQ(capture.err(), "");
}
