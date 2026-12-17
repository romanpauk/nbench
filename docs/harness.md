# The harness

```cpp
#include <nbench/bench.hpp>

static void local(nbench::State &s) {
  const auto size = s.arg(0), batch = s.arg(1);
  void *objects[1024];
  for (auto _ : s) {
    for (uint64_t i = 0; i < batch; ++i) objects[i] = malloc(size);
    for (uint64_t i = 0; i < batch; ++i) free(objects[i]);
    nbench::keep(objects);
  }
  s.operations(batch);
}
NBENCH(local, "allocation/local", nbench::args{{16, 64}, {176, 64}}, nbench::threads{1, 4});
NBENCH_CONTEXT(+[](nbench::Context &c) { return c.put("allocation_provider", provider()); });
NBENCH_MAIN();
```

CMake: one target, `nbench::nbench`, the harness of the form four options
choose, and `nbench::main`, a library that gives a program without
`NBENCH_MAIN()` its `main`.

- `NBENCH_HEADER_ONLY` (`ON`): header-only; `OFF`, a library, static, or
  shared as `BUILD_SHARED_LIBS` says.
- `BUILD_SHARED_LIBS` (CMake's own, `OFF`): the library shared.
- `NBENCH_FREESTANDING` (`OFF`): without the C library (below).
- `NBENCH_PERF` (`ON`): `OFF` builds it without `perf_event_open` (on where
  the system has `<linux/perf_event.h>`): the harness then counts no hardware
  events on Linux and says so of each (`NBENCH_NO_PERF` without CMake).
- `NBENCH_BUILD_TESTS`, `NBENCH_INSTALL`: nbench's own tests, and its install
  rules; `ON` only where nbench is the top-level project.

| `NBENCH_HEADER_ONLY` | `BUILD_SHARED_LIBS` | hosted | `NBENCH_FREESTANDING` |
|---|---|---|---|
| `ON` | any | header-only | header-only, freestanding |
| `OFF` | `OFF` | `libnbench.a` | `libnbench.a`, freestanding |
| `OFF` | `ON` | `libnbench.so` | refused: a freestanding program links no shared library |

A project sets them before it adds nbench, by `add_subdirectory` or by
`FetchContent`:

```cmake
set(NBENCH_HEADER_ONLY OFF)          # a library: static, here
include(FetchContent)                # or add_subdirectory(nbench)
FetchContent_Declare(nbench
  GIT_REPOSITORY https://github.com/romanpauk/nbench.git GIT_TAG main)
FetchContent_MakeAvailable(nbench)
target_link_libraries(bench PRIVATE nbench::nbench)
```

Either way nbench is then the project's harness only: it installs nothing
(`NBENCH_INSTALL` is `OFF`), builds none of its own tests or examples
(`NBENCH_BUILD_TESTS` is `OFF`, and then it calls no `enable_testing`,
`add_test` or `find_program`, and does not fetch ntest), and its libraries are
`EXCLUDE_FROM_ALL`, built only when a target links them. It sets no variable
of the project's nor any `CMAKE_*` flag; its targets are `nbench_*`, its cache
entries `NBENCH_*`. The `consumer` test checks all of this, by both ways,
header-only and static.

Installed (`cmake --install` of nbench's own tree), the package is the form it was built
(`nbench_FORM`: `header`, `static` or `shared`):

```cmake
find_package(nbench REQUIRED)
target_link_libraries(bench PRIVATE nbench::nbench)
```

One implementation: the headers declare what `cpp/include/nbench/detail/*_impl.hpp`
defines, which they include themselves, or, with `NBENCH_LINKED`,
`cpp/src/nbench.cpp` compiles once (`NBENCH_SHARED` too for a shared one, built
`-fvisibility=hidden`). `nbench::nbench` carries the definitions and flags a
program compiled for it needs, and a program compiled for one harness does not
link with a library built for another: the harness's names are in an inline
namespace of the protocol, the form, freestanding or not, and perf or not
(`nbench::v3_linked_hosted_perf::State`, which `nbench::State` names). No form
of the harness uses the C++ library (the shared one links none); a program's
cases may use it freely. A case's counts are the same of every form: the
headers define what runs from one read of its counters to the next, and the
compiler inlines it, or not, the same way whatever else the program's unit
holds; the library has the rest (the runner, its arguments and lines, the cases
registered, the counters set, the platform's calls), as each program has one of
each.

- Cases are static objects linked at startup; arguments (up to 64 rows of 4) and
  thread counts are fixed arrays. Names are `NAME/ARG.../threads:N`, as Google
  Benchmark forms them. A template with commas goes in parentheses:
  `NBENCH((f<int, long>), "f<int, long>")`. `NBENCH` names its static object by
  the line, so a macro that registers several on one line declares
  `nbench::Case name(function, "name", options...)` objects itself.
- The loop is `for (auto _ : s)` or `while (s.keep_running())`; clang-tidy's
  analyzer reports the first as a dead store, so a project that runs it uses the
  second.
- `--list`, `--run NAME [--min-time-ns N] [--max-wall-ns N]
  [--min-iterations N] [--stable-ppm N] [--iterations N] [--repetitions N]
  [--no-counters] [--counter NAME[=EVENT]]... [--cpus LIST]`; without `--run`, every case whose name
  contains `--filter TEXT` runs in the process and prints a table. `--cpus
  0-3,8` pins the process before any case runs. The comment at the top of
  `bench.hpp` specifies each, and every line `--run` prints.
- A case of one thread calibrates within its loop, in one attempt: the harness
  reads the clock after 1, 2, 4 ... iterations, at most twice as many as it ran,
  and as near as the time per iteration so far puts the minimum time, and stops
  at the minimum time, the wall time, the iterations of `--min-iterations`, or,
  with `--stable-ppm`, a steady time per iteration; nothing it ran is thrown
  away. `s.iterations()` is then known once the loop ended. A case of several
  threads runs attempts of more iterations each until one has run enough, by
  the same rules (its spans for `--stable-ppm` are the attempts), or the next
  would not fit the wall time left, and reports the last. Neither runs much
  past the wall time: the next check, or attempt, is no further than the
  wall time per iteration so far puts it. A loop left early (`break`) reports the iterations it ran. Every
  thread of a case runs the same iterations between barriers; time is wall time
  from the first start to the last finish (or the longest `set_ns`). Each thread
  counts its own user-mode instructions, cycles, branch misses, L1d, L2 and dTLB
  misses with `perf_event_open`, or the events of `--counter` (nbench passes
  those of `Counters`, up to 16), as one group (all on the core's counters at
  once; a host that cannot hold the group counts the last events each on its
  own, multiplexed and scaled), and its minor faults; they are summed. A
  thread holds a file for each counter, so a case of many threads may need
  `ulimit -n` raised; a counter not counted is said, with why. Resident and peak
  memory are read after the case returned on every thread.
- `s.operations(n)` per iteration or `s.total_operations(n)`; `s.add(name, n)`
  counts summed over threads and reported per operation; `s.counter(name, x)`
  values as they are, and `s.counter(sub, name, x)` values of the sub-case
  `NAME/SUB`, a case of its own; `s.fail("literal")`; `while (s.keep_running())`.
  A name that is one of nbench's own keys (`cycles`, `rss_kb`, `iterations`
  ...), or of both `add` and `counter`, fails the case with an error naming it.
- A case that starts threads of its own gives each an `nbench::Counters` and
  adds what they counted with `s.add_counts(counts, faults)`, times itself with
  `s.set_ns(ns)`, and names its argument with `nbench::arg_names{"threads"}`:
  the case is then `name/threads:4`, which nbench reads to place it on enough
  cores.
- `NBENCH_CONTEXT` hooks run before `--list` too (silently): a program that
  refuses an environment (a preloaded library that does not replace malloc)
  lists no cases, which a variant's `requires` can test.
- `s.pause()` and `s.resume()` stop and start the thread's clock and counters
  around work of an iteration the case does not measure: a batch of objects
  made new for the measured part, which uses them up. A case that pauses is
  timed by the time it ran unpaused, as with `set_ns`. A pause and resume read
  the counters (one system call), the thread's CPU time and faults, a few
  microseconds of wall time that are not measured; the counters count the
  two clock reads of each pair (about 200 instructions), so a case pauses once
  for a batch of operations.
- `nbench::Histogram` (buckets of eight per power of two) and `nbench::ticks()`
  for the latency of single calls: `h.report(s, "malloc", nbench::ticks_per_ns())`
  reports the sub-case `latency/malloc` with `p50_ns` … `max_ns`.
- `cpp/include/nbench/counters.hpp` alone (`Counters`, and `Line` for JSON lines) serves a
  program that measures its own operations without the harness.
- `NBENCH_FREESTANDING` (with `-ffreestanding`): no C library, one thread.
  The program supplies `memset` and the like, as any freestanding program of
  GCC or Clang does (the headers are for those two), and its start. On Linux
  (x86_64, aarch64, riscv64) the harness makes its system calls itself and
  includes the kernel's headers alone: it counts with `perf_event_open`,
  `--counter` too, as a hosted build, and has the clock, output (stdout and
  stderr), `cpu_ns`, `minor_faults`, resident memory and `--cpus`, and needs
  no hooks; `nbench_now_ns` and `nbench_write`, where the program has them,
  serve in place of the clock's and write's system calls (the clock's is
  slower than the C library's vDSO). On bare metal (or with
  `NBENCH_NO_SYSCALLS`, bare metal built by a compiler that targets Linux)
  the program supplies `nbench_now_ns` and `nbench_write`, and may supply
  `nbench_cycles` and `nbench_instret`, which count `cycles` and
  `instructions` wherever perf does not (also with `NBENCH_NO_PERF`); there
  is no `cpu_ns`, `minor_faults`, memory or `--cpus` then.
  `cpp/tests/freestanding.cpp` is one with the hooks, which the `freestanding`
  test builds (with perf, or without) and runs; `cpp/tests/freestanding_linux.cpp`
  one with neither the C library nor hooks, its own `_start`, linked
  `-nostdlib -static`.
- Windows, with MinGW-w64's GCC or Clang (not MSVC): Win32 alone, without
  winpthreads or the C++ library, and without `<windows.h>`, which a program
  may include before or after the harness. It gives time
  (`QueryPerformanceCounter`), threads, `cpu_ns`, resident and peak memory
  (the working set) and `--cpus` (of one processor group: a system of more
  than 64 logical processors is refused), and of the counters `cycles` only:
  the time-stamp counter's ticks while the thread ran, kernel mode included
  (`QueryThreadCycleTime`), not the core's cycles in user mode, so they are
  fewer than Linux's where the core runs faster than the counter. It has no
  other counter (the results warn of them once, "not counted on Windows")
  and no `minor_faults` (Windows counts a process's faults, hard ones
  among them, not a thread's). Link with `-nostdlib++ -static
  -Wl,--disable-dynamicbase`: no C++ library, no runtime DLL beside the
  program, and no address randomization. A thread's stack is the image's
  default, 2 MiB with MinGW (`-Wl,--stack,N`).

Nothing in the harness allocates: under a counting `LD_PRELOAD`, `--list` and a
single-thread `--run` make no allocation call beyond an empty program's. Starting
threads does: glibc allocates each new thread's TLS vector. On Windows there is
no `LD_PRELOAD` to count with: the Windows build's object calls no allocator.

## Protocol

`--run` prints JSON lines; a program that is not built with the harness can
print them too. The comment at the top of `cpp/include/nbench/bench.hpp` is the
specification, of version 3:

```
{"protocol": 3}
{"context": "allocation_provider", "value": "/usr/lib64/libjemalloc.so.2"}
{"case": "sum/4096", "threads": 1, "iterations": 361000, "operations": 1478656000, "ns": 140570577,
 "per_op": {"instructions": 1855180061, "cycles": 745556483, "minor_faults": 0},
 "values": {"rss_kb": 2116, "peak_rss_kb": 2116}}
{"case": "latency/malloc", "parent": "latency", "values": {"p50_ns": 18.2, "p99_ns": 41.5}}
{"case": "nope", "error": "no such case"}
```

`per_op` holds totals that nbench divides by `operations`; `values` are kept as
they are (`rss_kb` and `peak_rss_kb` become `rss_mb` and `peak_rss_mb`). With
`--repetitions`, each result line and its sub-cases' carry `"repetition"`. A
result line says which counters it did not count and why (`"uncounted":
{"instructions": "Too many open files"}`), and which it counted only part of the
time and scaled (`"scaled": {"l2_misses": 0.83}`, the share of the time): the
run's warnings say so, once for the cases they were of. nbench reads this
version only: a program that says another, or none (built with an older
header), fails its runs with an error saying so, and one that rejects a flag
nbench passes with a hint to rebuild it.
