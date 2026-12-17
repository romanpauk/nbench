# Building nbench

The nbench harness is a C++17 library for GCC and Clang. It provides two
CMake targets:

- `nbench::nbench` is the harness, built in the form selected by the
  options below.
- `nbench::main` is a static library that defines `main`, for programs that
  do not use `NBENCH_MAIN()`.

The Python package requires no build; see the [README](../README.md) for
installation.

## Adding nbench to a project

Add nbench with `add_subdirectory` or `FetchContent`, and set any options
before adding it:

```cmake
set(NBENCH_HEADER_ONLY OFF)   # build the harness as a static library

add_subdirectory(external/nbench)

# Or, instead of add_subdirectory:
include(FetchContent)
FetchContent_Declare(nbench
  GIT_REPOSITORY https://github.com/romanpauk/nbench.git
  GIT_TAG master)
FetchContent_MakeAvailable(nbench)

add_executable(bench bench/hash.cpp bench/sum.cpp)
target_link_libraries(bench PRIVATE nbench::nbench)   # or nbench::main without NBENCH_MAIN()
```

When nbench is not the top-level project, it installs nothing and builds
none of its tests or examples. It does not call `enable_testing`,
`add_test` or `find_program`, and it does not fetch
[ntest](https://github.com/romanpauk/ntest), which only its own tests use.
Its libraries are excluded from `all` and are built only when a target of
the enclosing project links them. It sets no variables in the enclosing
project and does not modify `CMAKE_*` flags. All its targets are prefixed
with `nbench_` and all its cache entries with `NBENCH_`.

## Installing

When nbench is the top-level project, `cmake --install` installs the
headers, the libraries and a CMake package for the form that was built:

```cmake
find_package(nbench 0.1 REQUIRED)
target_link_libraries(bench PRIVATE nbench::nbench)
```

The package accepts any requested version with the same major and minor
numbers. It sets `nbench_FORM` to `header`, `static` or `shared`, and
`nbench_FREESTANDING` to the value of `NBENCH_FREESTANDING`.

## Options

| Option | Default | Description |
|---|---|---|
| `NBENCH_HEADER_ONLY` | `ON` | Use the harness as a header-only library. Set it to `OFF` to build a static or shared library. |
| `BUILD_SHARED_LIBS` | `OFF` | When `NBENCH_HEADER_ONLY` is `OFF`, build a shared library instead of a static one. |
| `NBENCH_FREESTANDING` | `OFF` | Build the harness without the C library. See [Freestanding](#freestanding). |
| `NBENCH_PERF` | `ON` | Count hardware events with `perf_event_open` on Linux. |
| `NBENCH_BUILD_TESTS` | `ON` if top-level | Build the example, the overhead benchmark and the nbench tests. |
| `NBENCH_INSTALL` | `ON` if top-level | Generate install rules and the CMake package. |

With `NBENCH_PERF=OFF`, or on a system without `<linux/perf_event.h>`, the
harness counts no hardware events on Linux. It still reports time, CPU
time, page faults and memory, and lists each counter as uncounted with the
reason `this build has no counter for it`.

The options combine into these forms:

| `NBENCH_HEADER_ONLY` | `BUILD_SHARED_LIBS` | Hosted | Freestanding |
|---|---|---|---|
| `ON` | any | header-only | header-only |
| `OFF` | `OFF` | `libnbench.a` | `libnbench.a` |
| `OFF` | `ON` | `libnbench.so` | not supported |

A freestanding program cannot link a shared library, so CMake reports an
error for that combination.

## Header-only and compiled forms

The public headers declare the API, and the files
`cpp/include/nbench/detail/*_impl.hpp` define it. In the header-only form,
each header includes its definitions. In the compiled form, `NBENCH_LINKED`
is defined and [cpp/src/nbench.cpp](../cpp/src/nbench.cpp) compiles the
definitions once.

The code executed between two reads of the counters of a case is defined in
the headers in every form: the benchmark loop, the calibration checks, the
start and stop of the counters and the clock. Functions that the headers
only declare are never inlined, even in the header-only form, so the code
around their call sites is identical as well. A case therefore executes the
same instructions in every form.

The library is compiled with `-fno-exceptions -fno-rtti`. The shared
library is built with `-fvisibility=hidden` and with `NBENCH_SHARED`, which
exports the public symbols. It is linked with `-nostdlib++` where the
toolchain supports it and has no dependency on the C++ standard library.
The `nbench::nbench` target propagates the compile definitions and flags
that a consuming program requires.

A program must be compiled for the same form as the library it links. All
harness symbols reside in an inline namespace that encodes the protocol
version and the form. The form encodes whether the harness is header-only
or linked, whether it is hosted, freestanding or freestanding with its own
Linux system calls, and whether it counts with perf. For example,
`nbench::State` is `nbench::v3_linked_hosted_perf::State` in a static or
shared build with perf. A program compiled for a different form therefore
fails to link instead of failing at run time.

## What the harness does not use

The harness does not allocate memory, throw exceptions, use RTTI or call
out-of-line code from the C++ standard library. Cases are not subject to
these restrictions.

The nbench tests verify this. They build the example with
`-fno-exceptions -fno-rtti` and link it with `-nostdlib++`. Under an
allocation-counting `LD_PRELOAD` library, `--list` and a single-threaded
`--run` allocate no more than an empty program. Starting threads does
allocate, because the C library allocates TLS for each thread. Windows has
no `LD_PRELOAD`, so the tests instead check that the object file references
no allocation functions.

A program linked with `-nostdlib++` must also be compiled with
`-fno-exceptions`. Otherwise, the compiler emits references to the
exception support of the C++ runtime, and linking fails.

## Freestanding

With `NBENCH_FREESTANDING`, the harness is compiled with `-ffreestanding`,
includes no C library headers and calls no C library functions. It
supports a single thread only: an instance with more than one thread fails
with `cannot start a thread`. The header-only and static forms are
available.

Every freestanding program must provide what GCC and Clang require of a
freestanding implementation: `memcpy`, `memmove`, `memset` and `memcmp`,
and startup code that runs static constructors before `main`. The harness
depends on both, because it clears its tables with `memset` and registers
cases in static constructors. In a freestanding build, `NBENCH_MAIN()` gives
`main` C linkage. If the compiler enables the stack protector by default,
compile the program with `-fno-stack-protector` or provide
`__stack_chk_fail`. The static library is built without the stack
protector.

The remaining requirements depend on the target.

### Linux without the C library

On Linux on x86_64, aarch64 and riscv64, the harness issues the system
calls it needs directly and includes only kernel headers (`<asm/unistd.h>`,
`<linux/perf_event.h>` and `<linux/errno.h>`). It requires no hooks from the
program and provides nearly everything a hosted build does:

- hardware counters through `perf_event_open`, including `--counter`;
- the clock through `clock_gettime`;
- output to standard output and standard error through `write`;
- the CPU time and minor page faults of the thread;
- the resident set size of the process, read from `/proc/self/status`;
- `--cpus`, through `sched_setaffinity`.

If the program defines either of the following functions, the harness calls
it instead of issuing its own system call:

```cpp
extern "C" uint64_t nbench_now_ns(void);
extern "C" long nbench_write(const void *data, unsigned long size);
```

Without `nbench_now_ns`, the harness reads the clock with the
`clock_gettime` system call, which takes about 100 ns and is slower than
the vDSO implementation that the C library uses. The time of a case includes the
clock reads at the start and end of its loop and at each pause.

[cpp/tests/freestanding_linux.cpp](../cpp/tests/freestanding_linux.cpp) is
such a program. It defines its own `_start`, uses no hooks and is linked
with `-nostdlib -static`.

### Bare metal

On other targets, or when `NBENCH_NO_SYSCALLS` is defined, the harness
issues no system calls. Define `NBENCH_NO_SYSCALLS` to build for bare metal
with a compiler that targets Linux. The program must provide a clock and an
output function and may provide counters for cycles and instructions:

```cpp
extern "C" uint64_t nbench_now_ns(void);                              // required
extern "C" long nbench_write(const void *data, unsigned long size);   // required
extern "C" uint64_t nbench_cycles(void);                              // optional
extern "C" uint64_t nbench_instret(void);                             // optional
```

`nbench_write` receives both results and error messages. `nbench_cycles`
and `nbench_instret` implement the counters `cycles` and `instructions`.
The harness uses them wherever it does not count with perf, including a
Linux build with `NBENCH_PERF=OFF`. A bare-metal program has no threads,
CPU time, page faults, memory statistics or `--cpus`.

[cpp/tests/freestanding.cpp](../cpp/tests/freestanding.cpp) provides the
hooks. It implements them with the C library so that it can run in the
tests.

## Windows

The harness supports GCC and Clang from MinGW-w64. MSVC is not supported,
because the headers use GCC extensions such as `asm volatile` and
`__builtin_clzll`.

The harness calls the Win32 API directly and does not use winpthreads, so
both MinGW-w64 thread models work. It declares the functions it needs
itself instead of including `<windows.h>`; the declarations match those in
`<windows.h>`, which a program can include before or after
`<nbench/bench.hpp>`.

Build a Windows program without the C++ runtime DLLs and with ASLR
disabled:

```sh
x86_64-w64-mingw32-g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -Icpp/include \
  bench.cpp -o bench.exe -nostdlib++ -static -Wl,--disable-dynamicbase
```

`-Wl,--disable-dynamicbase` is the Windows counterpart of `setarch -R` on
Linux: the image and the stack are at the same addresses in every run.
`nbench::entry` probes the stack through the MinGW `__chkstk_ms`, which is
provided by libgcc and linked into the program.

On Windows, the harness provides threads, the clock through
`QueryPerformanceCounter` and the resident and peak working set of the
process. `--cpus` works within one processor group and fails on a system
with more than one processor group. The stack size of a thread is the
value set in the image, 2 MiB with MinGW-w64; change it with
`-Wl,--stack,N`.

The only hardware counter on Windows is `cycles`. It counts time-stamp
counter ticks while the thread ran, in user and kernel mode, as reported by
`QueryThreadCycleTime`. This differs from the user-mode core clock cycles
that perf counts on Linux, and it can be lower than on Linux when the core
clock exceeds the time-stamp counter frequency. `cpu_ns` is these ticks
converted at the counter frequency. Windows counts page faults per process,
not per thread, so `minor_faults` is not reported. The other counters are
listed as uncounted:

```
$ ./first.exe --run hash
{"protocol":3}
{"case":"hash","threads":1,"iterations":80043996,"operations":80043996,"ns":100001000,"per_op":{"cycles":429487870,"cpu_ns":99885795},"values":{"rss_kb":3624,"peak_rss_kb":3624},"uncounted":{"instructions":"not counted on Windows","branch_misses":"not counted on Windows","l1d_misses":"not counted on Windows","l2_misses":"not counted on Windows","dtlb_misses":"not counted on Windows"}}
```

nbench running under WSL can run Windows programs in the same way as Linux
programs; [Running](running.md) describes the differences.

[Developing nbench](development.md) describes the build trees and CI jobs
that cover these configurations.
