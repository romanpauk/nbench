//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// Counters: the counters' names, the specs that configure them (perf's
// syntax) and why one is refused, why one is not counted, and what counts
// say of counters counted or not.
#include "unit.hpp"

#if defined(NBENCH_PERF) && !defined(NBENCH_FREESTANDING)
#include <errno.h>
#endif

namespace {

using nbench::Counters;

// The defaults before and after: configure is of the process.
struct Defaults {
  Defaults() { Counters::configure(nullptr, 0); }
  ~Defaults() { Counters::configure(nullptr, 0); }
};

// Why the specs are refused, or nullptr.
const char *configure(std::initializer_list<const char *> specs) {
  const char *list[32];
  int n = 0;
  for (const char *s : specs) {
    list[n++] = s;
  }
  return Counters::configure(list, n);
}

const char *const name_error =
    "a counter's name is of a-z, 0-9 and _, 63 at most";
const char *const form_error =
    "an event is TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]: numbers decimal or "
    "0x hex, TYPE of 32 bits, MODES of u, k, h";

} // namespace

NTEST_F(Defaults, "counters/defaults") {
  static const char *const names[] = {"instructions",  "cycles",
                                      "branch_misses", "l1d_misses",
                                      "l2_misses",     "dtlb_misses"};
  NTEST_REQUIRE_EQ(Counters::size(), 6);
  for (int c = 0; c < 6; ++c) {
    NTEST_INFO("counter ", c);
    NTEST_CHECK_STR_EQ(Counters::name(c), names[c]);
    NTEST_CHECK_EQ(Counters::index(names[c]), c);
  }
  NTEST_CHECK_EQ(Counters::index("absent"), -1);
  NTEST_CHECK_EQ(Counters::index(""), -1);
  NTEST_CHECK_EQ(Counters::index("cycle"), -1);
  NTEST_CHECK_EQ(Counters::index("cycles_"), -1);
}

NTEST_F(Defaults, "counters/configure") {
  // in the order given; a default by its name, an event by its fields
  NTEST_REQUIRE_EQ(configure({"cycles", "raw=4:0x3c", "instructions"}),
                   nullptr);
  NTEST_REQUIRE_EQ(Counters::size(), 3);
  NTEST_CHECK_STR_EQ(Counters::name(0), "cycles");
  NTEST_CHECK_STR_EQ(Counters::name(1), "raw");
  NTEST_CHECK_STR_EQ(Counters::name(2), "instructions");
  NTEST_CHECK_EQ(Counters::index("raw"), 1);
  NTEST_CHECK_EQ(Counters::index("l1d_misses"), -1);
  // none: the defaults again
  NTEST_REQUIRE_STR_EQ(Counters::configure(nullptr, 0), nullptr);
  NTEST_CHECK_EQ(Counters::size(), 6);
  NTEST_CHECK_STR_EQ(Counters::name(0), "instructions");
}

NTEST_F(Defaults, "counters/name_again") {
  // a name given again adds an event to its counter, which is there once,
  // in the place of its first spec
  NTEST_REQUIRE_EQ(configure({"cycles=0:0", "misses=3:0x10000", "cycles=0:0/k",
                              "misses=3:3:0:0/ukh"}),
                   nullptr);
  NTEST_REQUIRE_EQ(Counters::size(), 2);
  NTEST_CHECK_STR_EQ(Counters::name(0), "cycles");
  NTEST_CHECK_STR_EQ(Counters::name(1), "misses");
}

NTEST_F(Defaults, "counters/fields") {
  // TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES], numbers decimal or 0x hex
  static const char *const good[] = {
      "a=0:0",
      "a=4:0x3c",
      "a=0X1F:0xAbCd",
      "a=0xffffffff:1",
      "a=0:18446744073709551615",
      "a=0:0xffffffffffffffff",
      "a=1:2:3",
      "a=1:2:3:4",
      "a=1:2/u",
      "a=1:2/k",
      "a=1:2/h",
      "a=1:2:3:4/hku",
      "a_1_z=1:2",
      "0=1:2",
  };
  for (const char *spec : good) {
    NTEST_INFO("spec ", spec);
    NTEST_CHECK_STR_EQ(configure({spec}), nullptr);
    NTEST_CHECK_EQ(Counters::size(), 1);
  }
}

NTEST_F(Defaults, "counters/refused") {
  struct Refused {
    const char *spec, *why;
  };
  static const Refused refused[] = {
      {"", name_error},
      {"=0:1", name_error},
      {"Cycles", name_error},
      {"l1-misses=0:1", name_error},
      {"a b=0:1", name_error},
      {"absent", "no default event has that name: give it as NAME=TYPE:CONFIG"},
      {"cpu", "no default event has that name: give it as NAME=TYPE:CONFIG"},
      {"a=", form_error},
      {"a=0", form_error},
      {"a=0:", form_error},
      {"a=:1", form_error},
      {"a= 0:1", form_error},
      {"a=0:1:2:3:4", form_error},
      {"a=0:1x", form_error},
      {"a=0:1:", form_error},
      {"a=0:1:/k", form_error},
      {"a=0:1:2:", form_error},
      {"a=0x:1", form_error},
      {"a=0:0x", form_error},
      {"a=-1:1", form_error},
      {"a=0x100000000:1", form_error},
      {"a=4294967296:1", form_error},
      {"a=0:18446744073709551616", form_error},
      {"a=0:0x10000000000000000", form_error},
      {"a=0:1/", form_error},
      {"a=0:1/x", form_error},
      {"a=0:1/U", form_error},
      {"a=0:1//u", form_error},
  };
  for (const Refused &r : refused) {
    NTEST_INFO("spec \"", r.spec, "\"");
    NTEST_CHECK_STR_EQ(configure({r.spec}), r.why);
  }
}

NTEST_F(Defaults, "counters/refused_leaves") {
  // refused, the counters are as they were
  NTEST_REQUIRE_STR_EQ(configure({"cycles", "branch_misses"}), nullptr);
  NTEST_CHECK_STR_EQ(configure({"instructions", "Bad"}), name_error);
  NTEST_CHECK_EQ(Counters::size(), 2);
  NTEST_CHECK_STR_EQ(Counters::name(0), "cycles");
  NTEST_CHECK_STR_EQ(Counters::name(1), "branch_misses");
}

NTEST_F(Defaults, "counters/name_length") {
  // 63 at most
  char spec[80];
  for (int i = 0; i < 63; ++i) {
    spec[i] = 'n';
  }
  const char event[] = "=0:1";
  for (size_t i = 0; i < sizeof event; ++i) {
    spec[63 + i] = event[i];
  }
  NTEST_CHECK_STR_EQ(configure({spec}), nullptr);
  NTEST_CHECK_EQ(Counters::size(), 1);
  spec[63] = '\0';
  NTEST_CHECK_EQ(Counters::index(spec), 0);
  NTEST_CHECK_STR_EQ(Counters::name(0), spec);

  spec[63] = 'n';
  for (size_t i = 0; i < sizeof event; ++i) {
    spec[64 + i] = event[i];
  }
  NTEST_CHECK_STR_EQ(configure({spec}), name_error);
}

NTEST_F(Defaults, "counters/most_events") {
  // 16 events, of 16 counters or of one; no more
  // ea=4:0, eb=4:1 ... eq=4:6
  static char specs[17][8];
  const char *list[17];
  for (int k = 0; k < 17; ++k) {
    const char text[] = {'e', static_cast<char>('a' + k),      '=', '4',
                         ':', static_cast<char>('0' + k % 10), '\0'};
    for (size_t i = 0; i < sizeof text; ++i) {
      specs[k][i] = text[i];
    }
    list[k] = specs[k];
  }
  NTEST_CHECK_STR_EQ(Counters::configure(list, 16), nullptr);
  NTEST_CHECK_EQ(Counters::size(), 16);
  NTEST_CHECK_STR_EQ(Counters::name(15), "ep");
  NTEST_CHECK_STR_EQ(Counters::configure(list, 17), "more than 16 events");
  NTEST_CHECK_EQ(Counters::size(), 16);

  const char *same[17];
  for (const char *&s : same) {
    s = "cycles";
  }
  NTEST_CHECK_STR_EQ(Counters::configure(same, 16), nullptr);
  NTEST_CHECK_EQ(Counters::size(), 1);
  NTEST_CHECK_STR_EQ(Counters::configure(same, 17), "more than 16 events");
}

NTEST("counters/why") {
  NTEST_CHECK_STR_EQ(Counters::why(0), "");
  NTEST_CHECK_STR_EQ(Counters::why(Counters::unscheduled),
                     "it never had a hardware counter (others held the "
                     "core's)");
  NTEST_CHECK_STR_EQ(Counters::why(Counters::unavailable),
                     "this build has no counter for it");
  NTEST_CHECK_STR_EQ(Counters::why(Counters::off), "counting is off");
#if defined(NBENCH_PERF)
  // the C library's words for an errno; freestanding, its own, the same
  NTEST_CHECK_STR_EQ(Counters::why(EINVAL), "Invalid argument");
  NTEST_CHECK_STR_EQ(Counters::why(EACCES), "Permission denied");
  NTEST_CHECK_STR_EQ(Counters::why(ENOENT), "No such file or directory");
  NTEST_CHECK_STR_EQ(Counters::why(EOPNOTSUPP), "Operation not supported");
#if defined(NBENCH_FREESTANDING)
  NTEST_CHECK_STR_EQ(Counters::why(9999), "error 9999");
  NTEST_CHECK_STR_EQ(Counters::why(-7), "error -7");
  NTEST_CHECK_STR_EQ(Counters::why(-2147483647 - 1), "error -2147483648");
#endif
#else
  NTEST_CHECK_STR_EQ(Counters::why(22), "error");
#endif
}

NTEST_F(Defaults, "counters/off") {
  // Counters(false) counts nothing: each counter off, and past the
  // counters, none
  Counters counters(false);
  counters.start();
  nbench::clobber();
  const nbench::Counts counts = counters.stop();
  for (int c = 0; c < Counters::N; ++c) {
    NTEST_INFO("counter ", c);
    NTEST_CHECK_EQ(counts.value[c], -1);
    NTEST_CHECK_EQ(counts.share[c], 0.0);
    NTEST_CHECK_EQ(counts.error[c], c < Counters::size()
                                        ? Counters::off
                                        : Counters::unavailable);
  }
}

NTEST_F(Defaults, "counters/counted_or_why") {
  // each counter counted, all of its time or less, or not, and why; past
  // the counters none. Without perf (or hooks, here) none is counted.
  NTEST_REQUIRE_STR_EQ(configure({"instructions", "cycles"}), nullptr);
  Counters counters;
  uint64_t x = 1;
  for (int round = 0; round < 3; ++round) {
    counters.start();
    for (int i = 0; i < 1000; ++i) {
      x = x * 3 + 1;
      nbench::keep(x);
    }
    counters.stop();
  }
  const nbench::Counts counts = counters.counts();
  for (int c = 0; c < Counters::N; ++c) {
    NTEST_INFO("counter ", c, " value ", counts.value[c], " error ",
               counts.error[c], " share ", counts.share[c]);
    if (c >= 2) {
      NTEST_CHECK_EQ(counts.error[c], Counters::unavailable);
      NTEST_CHECK_EQ(counts.value[c], -1);
    } else if (counts.error[c] == 0) {
      NTEST_CHECK_GE(counts.value[c], 0);
      NTEST_CHECK_GT(counts.share[c], 0.0);
      NTEST_CHECK_LE(counts.share[c], 1.0);
    } else {
      NTEST_CHECK_EQ(counts.value[c], -1);
      NTEST_CHECK_EQ(counts.share[c], 0.0);
      NTEST_CHECK_NE(counts.error[c], Counters::off);
#if !defined(NBENCH_PERF)
      NTEST_CHECK_EQ(counts.error[c], Counters::unavailable);
#endif
    }
  }
#if defined(NBENCH_PERF)
  // instructions in user mode: at least the loop's, three times
  if (counts.error[0] == 0 && counts.share[0] == 1.0) {
    NTEST_CHECK_GE(counts.value[0], 3000);
  }
#endif
  // stop() without start() adds nothing
  const nbench::Counts again = counters.stop();
  for (int c = 0; c < 2; ++c) {
    NTEST_CHECK_EQ(again.value[c], counts.value[c]);
    NTEST_CHECK_EQ(again.error[c], counts.error[c]);
  }
}
