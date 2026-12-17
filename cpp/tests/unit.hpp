//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// What nbench's unit tests (cpp/tests/unit_*.cpp, with ntest) share: the
// harness's output captured, and text to look into.
//
// A Capture puts a pipe in place of stdout and of stderr, from when it is
// made until end(), and keeps what the harness wrote to each: hosted by the
// C library's pipe, dup and dup2, freestanding by Linux's system calls
// themselves (platform::system_call), as the harness makes its own. A pipe
// holds 64 KiB, which what is written while it is open must fit: nothing
// reads it until end(). Checks are made after end(), so that what ntest
// writes of a failure is not taken in.
#ifndef NBENCH_TESTS_UNIT_HPP
#define NBENCH_TESTS_UNIT_HPP

#include <nbench/bench.hpp>
#include <ntest/test.hpp>

#include <stddef.h>
#include <stdint.h>

#if defined(NBENCH_FREESTANDING) && !defined(NBENCH_RAW_SYSCALLS)
#error "the unit tests capture output by Linux's system calls, freestanding"
#endif

namespace unit {

namespace sys {
#if defined(NBENCH_FREESTANDING)
using nbench::platform::address;
using nbench::platform::system_call;
inline bool pipe_of(int fds[2]) {
  return system_call(__NR_pipe2, address(fds), 0) == 0;
}
inline int duplicate(int f) {
  return static_cast<int>(system_call(__NR_dup, f));
}
inline void replace(int f, int with) { system_call(__NR_dup3, with, f, 0); }
inline long read_from(int f, char *into, size_t most) {
  return system_call(__NR_read, f, address(into), static_cast<long>(most));
}
inline void close_fd(int f) { system_call(__NR_close, f); }
#else
inline bool pipe_of(int fds[2]) { return pipe(fds) == 0; }
inline int duplicate(int f) { return dup(f); }
inline void replace(int f, int with) { dup2(with, f); }
inline long read_from(int f, char *into, size_t most) {
  return static_cast<long>(read(f, into, most));
}
inline void close_fd(int f) { close(f); }
#endif
} // namespace sys

// One of stdout (1) and stderr (2), captured.
class Stream {
public:
  void open(int which) {
    fd = which;
    int ends[2];
    if (!sys::pipe_of(ends)) {
      return;
    }
    saved = sys::duplicate(fd);
    sys::replace(fd, ends[1]);
    sys::close_fd(ends[1]);
    reader = ends[0];
  }
  // The stream as it was, and what was written to it while captured, of
  // which what text holds.
  void close() {
    if (reader < 0) {
      return;
    }
    sys::replace(fd, saved);
    sys::close_fd(saved);
    for (;;) {
      char rest[256];
      const bool room = size + 1 < sizeof text;
      const long got =
          room ? sys::read_from(reader, text + size, sizeof text - 1 - size)
               : sys::read_from(reader, rest, sizeof rest);
      if (got <= 0) {
        break;
      }
      size += room ? static_cast<size_t>(got) : 0;
    }
    text[size] = '\0';
    sys::close_fd(reader);
    reader = -1;
  }

  char text[32768] = {};
  size_t size = 0;

private:
  int fd = -1, saved = -1, reader = -1;
};

class Capture {
public:
  Capture() {
    output.open(1);
    errors.open(2);
  }
  ~Capture() { end(); }
  Capture(const Capture &) = delete;
  Capture &operator=(const Capture &) = delete;

  void end() {
    output.close();
    errors.close();
  }
  const char *out() const { return output.text; }
  const char *err() const { return errors.text; }
  size_t out_size() const { return output.size; }

private:
  Stream output, errors;
};

// nbench::main of these arguments (argv[0] "unit" before them), its output
// captured, which the capture has once it returns; its exit status.
inline int run_main(Capture &capture, const char *const *arguments, int count) {
  char *argv[64];
  int argc = 0;
  argv[argc++] = const_cast<char *>("unit");
  for (int i = 0; i < count && argc < 63; ++i) {
    argv[argc++] = const_cast<char *>(arguments[i]);
  }
  argv[argc] = nullptr;
  const int status = nbench::main(argc, argv);
  capture.end();
  return status;
}
inline int run_main(Capture &capture,
                    std::initializer_list<const char *> arguments) {
  return run_main(capture, arguments.begin(),
                  static_cast<int>(arguments.size()));
}

inline bool begins(const char *text, const char *part) {
  while (*part != '\0' && *text == *part) {
    ++text;
    ++part;
  }
  return *part == '\0';
}

inline bool has(const char *text, const char *part) {
  for (;; ++text) {
    if (begins(text, part)) {
      return true;
    }
    if (*text == '\0') {
      return false;
    }
  }
}

inline bool ends(const char *text, const char *part) {
  size_t n = 0, k = 0;
  while (text[n] != '\0') {
    ++n;
  }
  while (part[k] != '\0') {
    ++k;
  }
  return k <= n && begins(text + n - k, part);
}

// How many lines text has (of '\n').
inline int lines(const char *text) {
  int n = 0;
  for (; *text != '\0'; ++text) {
    n += *text == '\n';
  }
  return n;
}

// The decimal number right after the first `key` in text; -1 without one.
inline int64_t number_after(const char *text, const char *key) {
  for (; *text != '\0'; ++text) {
    if (begins(text, key)) {
      const char *p = text;
      while (*key != '\0') {
        ++p;
        ++key;
      }
      if (*p < '0' || *p > '9') {
        return -1;
      }
      int64_t value = 0;
      while (*p >= '0' && *p <= '9') {
        value = value * 10 + (*p++ - '0');
      }
      return value;
    }
  }
  return -1;
}

} // namespace unit

#endif
