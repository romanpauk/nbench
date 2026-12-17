//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// nbench counters: the definitions of what counters.hpp declares, which it
// includes (header-only) or the library compiles once (NBENCH_LINKED).
#ifndef NBENCH_DETAIL_COUNTERS_IMPL_HPP
#define NBENCH_DETAIL_COUNTERS_IMPL_HPP

#include "../counters.hpp"

namespace nbench {
inline namespace NBENCH_ABI {

NBENCH_OUTLINE int Counters::size() { return table().counters; }
NBENCH_OUTLINE const char *Counters::name(int counter) {
  return table().names[counter];
}
NBENCH_OUTLINE int Counters::index(const char *name) {
  const Table &t = table();
  for (int c = 0; c < t.counters; ++c) {
    if (platform::equal(t.names[c], name)) {
      return c;
    }
  }
  return -1;
}

NBENCH_OUTLINE const char *Counters::configure(const char *const *specs,
                                               int count) {
  Table t{};
  if (count > N) {
    return "more than 16 events";
  }
  for (int k = 0; k < count; ++k) {
    if (const char *why = add(t, specs[k])) {
      return why;
    }
  }
  configured() = t;
  return nullptr;
}

NBENCH_OUTLINE const char *Counters::why(int error) {
  switch (error) {
  case 0:
    return "";
  case unscheduled:
    return "it never had a hardware counter (others held the core's)";
  case unavailable:
#if defined(NBENCH_WINDOWS)
    return "not counted on Windows";
#else
    return "this build has no counter for it";
#endif
  case off:
    return "counting is off";
  default:
#if defined(NBENCH_PERF) && !defined(NBENCH_FREESTANDING)
    return strerror(error);
#elif defined(NBENCH_PERF)
    return words(error);
#else
    return "error";
#endif
  }
}

NBENCH_OUTLINE Counters::Counters(bool enabled) {
  const Table &t = table();
  named = t.counters;
#if defined(NBENCH_PERF)
  events = t.events;
#else
  // one event of each counter, by its name
  events = named;
#endif
  for (int k = 0; k < N; ++k) {
    error[k] = enabled ? unavailable : off;
    total[k] = enabled_ns[k] = running_ns[k] = 0;
  }
#if defined(NBENCH_PERF)
  groups = 0;
  for (int &f : fd) {
    f = -1;
  }
  if (enabled) {
    open_events();
  }
#elif defined(NBENCH_FREESTANDING)
  cycles = nbench_cycles ? index("cycles") : -1;
  instructions = nbench_instret ? index("instructions") : -1;
  if (enabled && cycles >= 0) {
    error[cycles] = 0;
  }
  if (enabled && instructions >= 0) {
    error[instructions] = 0;
  }
#elif defined(NBENCH_WINDOWS)
  cycles = index("cycles");
  if (enabled && cycles >= 0) {
    error[cycles] = 0;
  }
#endif
}
NBENCH_OUTLINE Counters::~Counters() {
#if defined(NBENCH_PERF)
  close_events();
#endif
}

NBENCH_OUTLINE Counts Counters::counts() const {
  Counts counts;
  for (int c = 0; c < N; ++c) {
    counts.value[c] = 0;
    counts.error[c] = c < named ? 0 : unavailable;
    counts.share[c] = 1;
  }
  for (int k = 0; k < events; ++k) {
    const int c = counter_of(k);
    if (counts.error[c] != 0) {
      continue;
    }
    if (error[k] != 0) {
      counts.error[c] = error[k];
    } else if (running_ns[k] == enabled_ns[k]) {
      counts.value[c] += static_cast<int64_t>(total[k]);
    } else if (running_ns[k] == 0) {
      counts.error[c] = unscheduled;
    } else {
      const double share = static_cast<double>(running_ns[k]) /
                           static_cast<double>(enabled_ns[k]);
      counts.value[c] +=
          static_cast<int64_t>(static_cast<double>(total[k]) / share);
      counts.share[c] = share < counts.share[c] ? share : counts.share[c];
    }
  }
  for (int c = 0; c < N; ++c) {
    if (counts.error[c] != 0) {
      counts.value[c] = -1;
      counts.share[c] = 0;
    }
  }
  return counts;
}

// The defaults, with the numbers linux/perf_event.h gives them (they are
// the kernel's interface): of PERF_TYPE_HARDWARE (0), INSTRUCTIONS 1,
// CPU_CYCLES 0, BRANCH_MISSES 5, CACHE_MISSES 3; of PERF_TYPE_HW_CACHE
// (3), CACHE_L1D 0 and CACHE_DTLB 3, each with OP_READ (0) << 8 and
// RESULT_MISS (1) << 16.
NBENCH_IMPL const Counters::Table &Counters::defaults() {
  constexpr uint64_t read_miss = uint64_t{1} << 16;
  static constexpr Table t = {6,
                              6,
                              {"instructions", "cycles", "branch_misses",
                               "l1d_misses", "l2_misses", "dtlb_misses"},
                              {{0, 1, 0, 0, user, 0},
                               {0, 0, 0, 0, user, 1},
                               {0, 5, 0, 0, user, 2},
                               {3, 0 | read_miss, 0, 0, user, 3},
                               {0, 3, 0, 0, user, 4},
                               {3, 3 | read_miss, 0, 0, user, 5}}};
  return t;
}
// Of static storage, in the library or, header-only, in an inline function:
// one of the process.
NBENCH_IMPL Counters::Table &Counters::configured() {
  static Table t;
  return t;
}
NBENCH_IMPL const Counters::Table &Counters::table() {
  return configured().counters != 0 ? configured() : defaults();
}
NBENCH_IMPL int Counters::counter_of(int k) const {
#if defined(NBENCH_PERF)
  return table().event[k].counter;
#else
  return k;
#endif
}

NBENCH_IMPL bool Counters::number(const char *&text, uint64_t &value) {
  const bool hex = text[0] == '0' && (text[1] == 'x' || text[1] == 'X');
  const uint64_t base = hex ? 16 : 10;
  text += hex ? 2 : 0;
  const char *const first = text;
  value = 0;
  for (;; ++text) {
    const char c = *text;
    uint64_t digit;
    if (c >= '0' && c <= '9') {
      digit = static_cast<uint64_t>(c - '0');
    } else if (hex && c >= 'a' && c <= 'f') {
      digit = static_cast<uint64_t>(c - 'a' + 10);
    } else if (hex && c >= 'A' && c <= 'F') {
      digit = static_cast<uint64_t>(c - 'A' + 10);
    } else {
      break;
    }
    if (value > (~uint64_t{0} - digit) / base) {
      return false;
    }
    value = value * base + digit;
  }
  return text != first;
}

NBENCH_IMPL const char *Counters::add(Table &t, const char *spec) {
  char name[max_name + 1];
  int length = 0;
  const char *p = spec;
  for (; *p != '\0' && *p != '='; ++p) {
    const char c = *p;
    if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_') ||
        length == max_name) {
      return "a counter's name is of a-z, 0-9 and _, 63 at most";
    }
    name[length++] = c;
  }
  name[length] = '\0';
  if (length == 0) {
    return "a counter's name is of a-z, 0-9 and _, 63 at most";
  }
  Event event{};
  if (*p == '\0') {
    const Table &d = defaults();
    int k = 0;
    while (k < d.events && !platform::equal(d.names[k], name)) {
      ++k;
    }
    if (k == d.events) {
      return "no default event has that name: give it as NAME=TYPE:CONFIG";
    }
    event = d.event[k];
  } else {
    ++p;
    uint64_t fields[4] = {};
    int n = 0;
    while (n < 4 && number(p, fields[n])) {
      ++n;
      if (*p != ':' || n == 4) {
        break;
      }
      ++p;
    }
    const char *const form =
        "an event is TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]: numbers "
        "decimal or 0x hex, TYPE of 32 bits, MODES of u, k, h";
    // a ':' followed by no number (0:1:) is none of the form
    if (n < 2 || p[-1] == ':' || fields[0] > 0xffffffffu ||
        (*p != '\0' && *p != '/')) {
      return form;
    }
    event.type = static_cast<uint32_t>(fields[0]);
    event.config = fields[1];
    event.config1 = fields[2];
    event.config2 = fields[3];
    event.modes = *p == '/' ? 0 : user;
    if (*p == '/' && *++p == '\0') {
      return form;
    }
    for (; *p != '\0'; ++p) {
      if (*p == 'u') {
        event.modes |= user;
      } else if (*p == 'k') {
        event.modes |= kernel;
      } else if (*p == 'h') {
        event.modes |= hypervisor;
      } else {
        return form;
      }
    }
  }
  if (t.events == N) {
    return "more than 16 events";
  }
  int c = 0;
  while (c < t.counters && !platform::equal(t.names[c], name)) {
    ++c;
  }
  if (c == t.counters) {
    for (int i = 0; i <= length; ++i) {
      t.names[c][i] = name[i];
    }
    ++t.counters;
  }
  event.counter = c;
  t.event[t.events++] = event;
  return nullptr;
}

#if defined(NBENCH_PERF) && defined(NBENCH_FREESTANDING)
NBENCH_IMPL const char *Counters::words(int error) {
  switch (error) {
  case EPERM:
    return "Operation not permitted";
  case ENOENT:
    return "No such file or directory";
  case EIO:
    return "Input/output error";
  case E2BIG:
    return "Argument list too long";
  case EBADF:
    return "Bad file descriptor";
  case EACCES:
    return "Permission denied";
  case EBUSY:
    return "Device or resource busy";
  case ENODEV:
    return "No such device";
  case EINVAL:
    return "Invalid argument";
  case EMFILE:
    return "Too many open files";
  case ENOSPC:
    return "No space left on device";
  case ENOSYS:
    return "Function not implemented";
  case EOPNOTSUPP:
    return "Operation not supported";
  default:
    break;
  }
  static char text[] = "error -2147483648";
  char *at = text + 6;
  uint64_t value = static_cast<uint64_t>(error < 0 ? -int64_t{error} : error);
  if (error < 0) {
    *at++ = '-';
  }
  char digits[10];
  int n = 0;
  do {
    digits[n++] = static_cast<char>('0' + value % 10);
    value /= 10;
  } while (value != 0);
  while (n > 0) {
    *at++ = digits[--n];
  }
  *at = '\0';
  return text;
}
#endif

#if defined(NBENCH_PERF)
static_assert(PERF_TYPE_HARDWARE == 0 && PERF_TYPE_HW_CACHE == 3 &&
                  PERF_COUNT_HW_INSTRUCTIONS == 1 &&
                  PERF_COUNT_HW_CPU_CYCLES == 0 &&
                  PERF_COUNT_HW_BRANCH_MISSES == 5 &&
                  PERF_COUNT_HW_CACHE_MISSES == 3 &&
                  PERF_COUNT_HW_CACHE_L1D == 0 &&
                  PERF_COUNT_HW_CACHE_DTLB == 3 &&
                  PERF_COUNT_HW_CACHE_OP_READ == 0 &&
                  PERF_COUNT_HW_CACHE_RESULT_MISS == 1,
              "the defaults' numbers are perf's");

NBENCH_IMPL int Counters::open_event(int k, int leader) {
  const Event &event = table().event[k];
  perf_event_attr attr{};
  attr.size = sizeof attr;
  attr.type = event.type;
  attr.config = event.config;
  attr.config1 = event.config1;
  attr.config2 = event.config2;
  if (leader < 0) {
    attr.disabled = 1;
  }
  if ((event.modes & user) == 0) {
    attr.exclude_user = 1;
  }
  if ((event.modes & kernel) == 0) {
    attr.exclude_kernel = 1;
  }
  if ((event.modes & hypervisor) == 0) {
    attr.exclude_hv = 1;
  }
  attr.read_format = PERF_FORMAT_GROUP | PERF_FORMAT_TOTAL_TIME_ENABLED |
                     PERF_FORMAT_TOTAL_TIME_RUNNING;
#if defined(NBENCH_RAW_SYSCALLS)
  return static_cast<int>(platform::system_call(__NR_perf_event_open,
                                                platform::address(&attr), 0, -1,
                                                leader, PERF_FLAG_FD_CLOEXEC));
#else
  errno = 0;
  const int f = static_cast<int>(
      syscall(SYS_perf_event_open, &attr, 0, -1, leader, PERF_FLAG_FD_CLOEXEC));
  return f >= 0 ? f : -(errno != 0 ? errno : EINVAL);
#endif
}
NBENCH_IMPL void Counters::enable(int f) {
#if defined(NBENCH_RAW_SYSCALLS)
  platform::system_call(__NR_ioctl, f, PERF_EVENT_IOC_ENABLE,
                        PERF_IOC_FLAG_GROUP);
#else
  ioctl(f, PERF_EVENT_IOC_ENABLE, PERF_IOC_FLAG_GROUP);
#endif
}
NBENCH_IMPL void Counters::close_event(int f) {
#if defined(NBENCH_RAW_SYSCALLS)
  platform::system_call(__NR_close, f);
#else
  close(f);
#endif
}

NBENCH_IMPL void Counters::open_events() {
  for (int most = events;; --most) {
    groups = 0;
    for (int k = 0; k < events; ++k) {
      error[k] = 0;
      if (groups > 0 && members[0] < most) {
        fd[k] = open_event(k, fd[leader[0]]);
        if (fd[k] >= 0) {
          group[k] = 0;
          slot[k] = members[0]++;
          continue;
        }
      }
      // alone: an event the group does not take, or the first
      fd[k] = open_event(k, -1);
      if (fd[k] < 0) {
        error[k] = -fd[k];
        continue;
      }
      group[k] = groups;
      slot[k] = 0;
      leader[groups] = k;
      members[groups++] = 1;
    }
    bool fits = true;
    for (int g = 0; g < groups && fits; ++g) {
      enable(fd[leader[g]]);
      // enabled first, the group has the core's counters to itself
      fits = g != 0 || members[0] == 1 || scheduled();
    }
    if (fits) {
      return;
    }
    most = members[0];
    close_events();
  }
}
NBENCH_IMPL bool Counters::scheduled() {
  uint64_t values[3 + N];
  return !read_group(0, values) || values[1] == 0 || values[2] != 0;
}
NBENCH_IMPL void Counters::close_events() {
  for (int &f : fd) {
    if (f >= 0) {
      close_event(f);
    }
    f = -1;
  }
  groups = 0;
}
#endif

NBENCH_OUTLINE Line::Line() { put('{'); }

NBENCH_OUTLINE Line &Line::str(const char *key, const char *value) {
  field(key);
  quoted(value);
  return *this;
}
NBENCH_OUTLINE Line &Line::num(const char *key, int64_t value) {
  field(key);
  integer(value);
  return *this;
}
NBENCH_OUTLINE Line &Line::real(const char *key, double value) {
  field(key);
  decimal(value);
  return *this;
}
NBENCH_OUTLINE Line &Line::open(const char *key) {
  field(key);
  put('{');
  if (depth + 1 < max_depth) {
    first[++depth] = true;
  }
  return *this;
}
NBENCH_OUTLINE Line &Line::close() {
  put('}');
  if (depth > 0) {
    --depth;
  }
  return *this;
}
NBENCH_OUTLINE void Line::emit() {
  while (depth > 0) {
    close();
  }
  put('}');
  put('\n');
  platform::write_all(buffer, size);
  size = 0;
}

NBENCH_IMPL void Line::put(char c) {
  if (size == capacity) {
    platform::write_all(buffer, size);
    size = 0;
  }
  buffer[size++] = c;
}
NBENCH_IMPL void Line::field(const char *key) {
  if (!first[depth]) {
    put(',');
  }
  first[depth] = false;
  quoted(key);
  put(':');
}
NBENCH_IMPL void Line::quoted(const char *text) {
  put('"');
  for (; *text != '\0'; ++text) {
    const unsigned char c = static_cast<unsigned char>(*text);
    if (c == '"' || c == '\\') {
      put('\\');
      put(static_cast<char>(c));
    } else if (c < 0x20) {
      const char hex[] = "0123456789abcdef";
      put('\\');
      put('u');
      put('0');
      put('0');
      put(hex[c >> 4]);
      put(hex[c & 15]);
    } else {
      put(static_cast<char>(c));
    }
  }
  put('"');
}
NBENCH_IMPL void Line::unsigned_integer(uint64_t value) {
  char digits[20];
  int n = 0;
  do {
    digits[n++] = static_cast<char>('0' + value % 10);
    value /= 10;
  } while (value != 0);
  while (n > 0) {
    put(digits[--n]);
  }
}
NBENCH_IMPL void Line::integer(int64_t value) {
  if (value < 0) {
    put('-');
    unsigned_integer(0 - static_cast<uint64_t>(value));
  } else {
    unsigned_integer(static_cast<uint64_t>(value));
  }
}
NBENCH_IMPL double Line::scaled(double value, int n) {
  for (; n > 256; n -= 256) {
    value *= 1e256;
  }
  for (; n < -256; n += 256) {
    value /= 1e256;
  }
  double power = 1, base = 10;
  for (int k = n < 0 ? -n : n; k != 0; k >>= 1) {
    if ((k & 1) != 0) {
      power *= base;
    }
    base = k > 1 ? base * base : base;
  }
  return n < 0 ? value / power : value * power;
}
NBENCH_IMPL void Line::decimal(double value) {
  if (value != value || value > 1.7976931348623157e308 ||
      value < -1.7976931348623157e308) {
    put('n');
    put('u');
    put('l');
    put('l');
    return;
  }
  if (value < 0) {
    put('-');
    value = -value;
  }
  if (value == 0) {
    put('0');
    return;
  }
  // value = d.ddd... * 10^exponent: a first guess, then the 15 digits of
  // value itself, the guess put right where it was off.
  int exponent = 0;
  for (double v = value; v >= 10; v /= 10) {
    ++exponent;
  }
  for (double v = value; v < 1 && exponent > -400; v *= 10) {
    --exponent;
  }
  constexpr uint64_t low = 100000000000000u, high = 1000000000000000u;
  double mantissa = scaled(value, 14 - exponent);
  if (mantissa < static_cast<double>(low)) {
    mantissa = scaled(value, 14 - --exponent);
  } else if (mantissa >= static_cast<double>(high)) {
    mantissa = scaled(value, 14 - ++exponent);
  }
  uint64_t whole = static_cast<uint64_t>(mantissa + 0.5);
  if (whole >= high) {
    whole /= 10;
    ++exponent;
  }
  char digits[15];
  for (int i = 14; i >= 0; --i) {
    digits[i] = static_cast<char>('0' + whole % 10);
    whole /= 10;
  }
  int last = 14;
  while (last > 0 && digits[last] == '0') {
    --last;
  }
  if (exponent >= -5 && exponent < 15) {
    if (exponent < 0) {
      put('0');
      put('.');
      for (int i = -1; i > exponent; --i) {
        put('0');
      }
    }
    for (int i = 0; i <= (last > exponent ? last : exponent); ++i) {
      if (exponent >= 0 && i == exponent + 1) {
        put('.');
      }
      put(i <= last ? digits[i] : '0');
    }
    return;
  }
  put(digits[0]);
  if (last > 0) {
    put('.');
    for (int i = 1; i <= last; ++i) {
      put(digits[i]);
    }
  }
  put('e');
  integer(exponent);
}

} // namespace NBENCH_ABI
} // namespace nbench

#endif
