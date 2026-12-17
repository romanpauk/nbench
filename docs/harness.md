# The harness

The C++ harness registers cases in static storage and runs them through the
nbench protocol. A minimal program:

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

## Building and options

CMake provides two targets:

- `nbench::nbench` — the harness in the form selected by the options below
- `nbench::main` — a static library providing `main` for programs that do not
  define `NBENCH_MAIN()`

Options:

- `NBENCH_HEADER_ONLY` (`ON`) — header-only; when `OFF`, builds a static or
  shared library according to `BUILD_SHARED_LIBS`
- `BUILD_SHARED_LIBS` (CMake option, default `OFF`) — build a shared library
  when `NBENCH_HEADER_ONLY=OFF`
- `NBENCH_FREESTANDING` (`OFF`) — build without the C library; requires a
  header-only or static build
- `NBENCH_PERF` (`ON`) — enable `perf_event_open` counters where
  `<linux/perf_event.h>` exists; `OFF` compiles out hardware counters on Linux
  (defines `NBENCH_NO_PERF`). Uncounted metrics are reported with a reason.
- `NBENCH_BUILD_TESTS` and `NBENCH_INSTALL` — default to `ON` only when nbench
  is the top-level project

| `NBENCH_HEADER_ONLY` | `BUILD_SHARED_LIBS` | hosted build | `NBENCH_FREESTANDING=ON` |
|---|---|---|---|
| `ON` | any | header-only | header-only freestanding |
| `OFF` | `OFF` | `libnbench.a` | `libnbench.a`, freestanding |
| `OFF` | `ON` | `libnbench.so` | rejected: a freestanding program cannot link a shared library |

A consuming project sets options before adding nbench:

```cmake
set(NBENCH_HEADER_ONLY OFF)          # static library
include(FetchContent)                # or add_subdirectory(nbench)
FetchContent_Declare(nbench
  GIT_REPOSITORY https://github.com/romanpauk/nbench.git GIT_TAG main)
FetchContent_MakeAvailable(nbench)
target_link_libraries(bench PRIVATE nbench::nbench)
```

When included by another project, nbench installs nothing (`NBENCH_INSTALL` is
off), builds none of its tests or examples (`NBENCH_BUILD_TESTS` is off; in that
case it also does not call `enable_testing`, `add_test`, `find_program`, or fetch
ntest), and marks its libraries `EXCLUDE_FROM_ALL` so they build only when
linked. It does not overwrite project variables or `CMAKE_*` flags. Its targets
use the `nbench_` prefix and cache variables use `NBENCH_`. The `consumer` test
checks these guarantees for `add_subdirectory` and `FetchContent`, in
header-only and static builds.

When installed from nbench's own tree, the package contains the selected form
(`nbench_FORM`: `header`, `static`, or `shared`):

```cmake
find_package(nbench REQUIRED)
target_link_libraries(bench PRIVATE nbench::nbench)
```

## Implementation and ABI

The public headers declare the API; `cpp/include/nbench/detail/*_impl.hpp`
contains the inline implementation. With `NBENCH_LINKED`, `cpp/src/nbench.cpp`
is compiled once as a static or shared library (`NBENCH_SHARED` is defined for
a shared build, compiled with `-fvisibility=hidden`). `nbench::nbench` exports
the definitions and compile definitions required by consumers.

Programs and libraries built for different harness forms do not link together.
The harness uses an inline namespace keyed by protocol version, build form,
hosted/freestanding mode, and perf mode (`nbench::v3_linked_hosted_perf::State`,
aliased as `nbench::State`). Layout mismatches therefore fail at link time.

No build form uses the C++ standard library; a case may use it freely. Counts
are identical across forms because the measured loop is defined in headers and
inlined consistently. The compiled library contains the remaining code:
argument and output handling, case registration, counter setup, and platform
calls.

## API

- Cases are static objects linked at program startup. Arguments support up to
  64 rows of 4 values; thread counts are fixed arrays. Case names follow the
  form `NAME/ARG.../threads:N`, matching Google Benchmark conventions. A
  template argument containing commas must be parenthesized:
  `NBENCH((f<int, long>), "f<int, long>")`. `NBENCH` names its static object by
  source line, so a macro registering multiple cases on one line must create
  `nbench::Case` objects explicitly.
- The benchmark loop is `for (auto _ : s)` or `while (s.keep_running())`.
  clang-tidy's analyzer reports the range-for form as a dead store, so projects
  using it may prefer `while (s.keep_running())`.
- `--list` prints case names. `--run NAME` accepts `[--min-time-ns N]
  [--max-wall-ns N] [--min-iterations N] [--stable-ppm N] [--iterations N]
  [--repetitions N] [--no-counters] [--counter NAME[=EVENT]]... [--cpus LIST]`.
  Without `--run`, all cases whose names contain `--filter TEXT` run in one
  process and print a table. `--cpus 0-3,8` pins the process before cases run.
  The comment at the top of `bench.hpp` documents every option and output field.
- A single-threaded case calibrates inside its loop in one attempt. The harness
  reads the clock after 1, 2, 4, ... iterations, up to twice the number of
  iterations already run and approximately the count predicted from the current
  time per iteration to reach the minimum time. It stops at the minimum time,
  wall-time limit, `--min-iterations`, or stable timing with `--stable-ppm`.
  No iterations are discarded. `s.iterations()` is final only after the loop
  ends. A multi-threaded case runs attempts with increasing iteration counts
  until one meets the limits (or the next attempt would exceed the remaining
  wall time) and reports the last attempt. Neither form runs far past the
  wall-time limit: the next check or attempt is bounded by the measured time per
  iteration. Leaving the loop early with `break` reports the iterations
  executed. All threads run the same number of iterations between barriers.
  Wall time spans from the first thread's start to the last thread's finish (or
  the maximum `set_ns`).
- Each thread counts user-mode instructions, cycles, branch misses, L1d
  misses, L2 misses, and dTLB misses through `perf_event_open`, or the events
  configured with `--counter` (up to 16 counters). Events are opened as one
  group when the hardware supports it; otherwise later events are counted
  individually, multiplexed, and scaled. Each thread also counts minor faults.
  Thread results are summed. Each counter holds one file descriptor, so cases
  with many threads may need a higher `ulimit -n`. Uncounted events are reported
  with the reason. Resident and peak memory are read after the case returns for
  each thread.
- `s.operations(n)` sets operations per iteration; `s.total_operations(n)` sets
  the total directly. `s.add(name, n)` adds a value summed across threads and
  reported per operation. `s.counter(name, x)` records a value as-is;
  `s.counter(sub, name, x)` records a value for sub-case `NAME/SUB`.
  `s.fail("literal")` fails the case. A custom metric key may not collide with a
  harness key (`cycles`, `rss_kb`, `iterations`, ...), and a `s.add` name may
  not collide with a `s.counter` name.
- A case that creates its own threads gives each an `nbench::Counters` and
  aggregates counts with `s.add_counts(counts, faults)`, records its own time
  with `s.set_ns(ns)`, and names a thread-count argument with
  `nbench::arg_names{"threads"}` so the case is named `name/threads:4` and
  nbench can pin it to enough cores.
- `NBENCH_CONTEXT` hooks run before `--list` as well (with output suppressed). A
  hook returning false lists no cases, which lets a variant's `requires` detect
  an unusable environment, such as a preloaded library that does not replace
  `malloc`.
- `s.pause()` and `s.resume()` exclude work within an iteration from timing and
  counters, for example creating objects that are consumed by the measured
  portion. Paused time is excluded from the case's measured time, like
  `set_ns`. Pausing reads counters, CPU time, and faults through system calls,
  costing a few microseconds of unmeasured wall time; the counters include the
  two clock reads per pause/resume pair (about 200 instructions). Pause once per
  batch of operations, not once per operation.
- `nbench::Histogram` uses eight buckets per power of two; `nbench::ticks()`
  reads the tick counter. `h.report(s, "malloc", nbench::ticks_per_ns())`
  reports sub-case `latency/malloc` with `p50_ns` ... `max_ns`.
- `cpp/include/nbench/counters.hpp` can be used without the harness for
  programs that measure their own operations. It provides `Counters` and `Line`
  for JSON-line output.
- `NBENCH_FREESTANDING` (with `-ffreestanding`) builds without the C library and
  supports one thread. The program must provide `memset` and similar functions
  required by freestanding GCC or Clang code, plus its entry point. On Linux
  (x86_64, aarch64, riscv64), the harness makes its own system calls and includes
  only kernel headers. It counts through `perf_event_open` (including
  `--counter`), and provides the clock, stdout/stderr output, `cpu_ns`,
  `minor_faults`, resident memory, and `--cpus` without requiring hooks.
  User-supplied `nbench_now_ns` and `nbench_write` replace the clock and write
  system calls, where present (`nbench_now_ns` is slower than the vDSO clock).
  On bare metal (or with `NBENCH_NO_SYSCALLS` in a Linux-targeted bare-metal
  build), the program supplies `nbench_now_ns` and `nbench_write`, and may
  supply `nbench_cycles` and `nbench_instret`, which provide `cycles` and
  `instructions` wherever perf is unavailable (including with `NBENCH_PERF=OFF`).
  `cpu_ns`, `minor_faults`, memory metrics, and `--cpus` are unavailable in that
  configuration. `cpp/tests/freestanding.cpp` shows a hooks-based freestanding
  program; `cpp/tests/freestanding_linux.cpp` provides its own `_start`, uses no
  hooks, and links with `-nostdlib -static`.
- Windows is supported through MinGW-w64 GCC or Clang (not MSVC). The harness
  uses Win32 directly, without winpthreads, the C++ library, or `<windows.h>`
  (a program may include `<windows.h>` before or after the harness). Available
  facilities include `QueryPerformanceCounter` time, threads, `cpu_ns`, resident
  and peak working set, and `--cpus` (within one processor group; systems with
  more than 64 logical processors are rejected). The only hardware counter is
  `cycles`, measured as timestamp-counter ticks while the thread ran, including
  kernel time (`QueryThreadCycleTime`); it is not the core's user-mode cycle
  count and may be lower than Linux's where the core runs faster than the
  counter. Other counters are reported as uncounted with a warning (`not counted
  on Windows`), and `minor_faults` is unavailable because Windows does not
  expose per-thread minor faults. Link with `-nostdlib++ -static
  -Wl,--disable-dynamicbase` to avoid the C++ library and runtime DLLs and to
  disable address randomization. The default thread stack is the image default
  (2 MiB with MinGW; override with `-Wl,--stack,N`).

Nothing in the harness allocates memory: under an allocation-counting
`LD_PRELOAD`, `--list` and a single-threaded `--run` perform no allocations
beyond those of an empty program. Starting threads allocates memory because
glibc allocates TLS vectors. On Windows there is no `LD_PRELOAD` allocation
counter; the Windows tests instead check that the object file does not reference
allocator symbols.

## Protocol

`--run` writes JSON lines to stdout. Programs not built with the harness can
also implement the protocol; the comment at the top of
`cpp/include/nbench/bench.hpp` is the specification for version 3:

```json
{"protocol": 3}
{"context": "allocation_provider", "value": "/usr/lib64/libjemalloc.so.2"}
{"case": "sum/4096", "threads": 1, "iterations": 361000, "operations": 1478656000, "ns": 140570577,
 "per_op": {"instructions": 1855180061, "cycles": 745556483, "minor_faults": 0},
 "values": {"rss_kb": 2116, "peak_rss_kb": 2116}}
{"case": "latency/malloc", "parent": "latency", "values": {"p50_ns": 18.2, "p99_ns": 41.5}}
{"case": "nope", "error": "no such case"}
```

`per_op` contains totals that nbench divides by `operations`. `values` are
stored unchanged, except `rss_kb` and `peak_rss_kb`, which become `rss_mb` and
`peak_rss_mb`. With `--repetitions`, each result line and its sub-cases include
`"repetition"`. A result line may report counters that were not counted and the
reason (`"uncounted": {"instructions": "Too many open files"}`), and counters
that were scaled after being multiplexed
(`"scaled": {"l2_misses": 0.83}`, the fraction of time a hardware counter was
assigned). The run warnings report these once per case.

nbench reads this protocol version only. A program reporting another version,
or no version because it was built with an older header, fails with an
explanatory error. A program that rejects a flag nbench passes receives a hint
to rebuild it.
