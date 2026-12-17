# Building nbench

The nbench harness is a C++17 library for GCC and Clang. It provides two
CMake targets:

- `nbench::nbench` is the harness itself, built in the form selected by the
  options below.
- `nbench::main` is a small static library that defines `main`. Link it if
  your benchmark program does not use `NBENCH_MAIN()`.

The Python part of nbench needs no build. See the [README](../README.md) for
how to install it.

## Adding nbench to a project

Add nbench with `add_subdirectory` or `FetchContent`. Set any options before
adding it:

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

When nbench is not the top-level project, it stays out of the way. It
installs nothing and does not build its own tests or examples. It does not
call `enable_testing`, `add_test` or `find_program`, and it does not fetch
[ntest](https://github.com/romanpauk/ntest), which only its own tests use.
Its libraries are excluded from `all` and are built only when one of your
targets links them. It does not set variables in your project or change
`CMAKE_*` flags. All its targets start with `nbench_` and all its cache
entries with `NBENCH_`.

## Installing

When nbench is the top-level project, `cmake --install` installs the headers,
the libraries and a CMake package for the form that was built:

```cmake
find_package(nbench 0.1 REQUIRED)
target_link_libraries(bench PRIVATE nbench::nbench)
```

The package accepts any version with the same major and minor numbers. It
sets `nbench_FORM` to `header`, `static` or `shared`, and
`nbench_FREESTANDING` to the value of `NBENCH_FREESTANDING`.

## Options

| Option | Default | Description |
|---|---|---|
| `NBENCH_HEADER_ONLY` | `ON` | Use the harness as a header-only library. Set it to `OFF` to build a static or shared library. |
| `BUILD_SHARED_LIBS` | `OFF` | When `NBENCH_HEADER_ONLY` is `OFF`, build a shared library instead of a static one. |
| `NBENCH_FREESTANDING` | `OFF` | Build the harness without the C library. See [Freestanding](#freestanding). |
| `NBENCH_PERF` | `ON` | Count hardware events with `perf_event_open` on Linux. |
| `NBENCH_BUILD_TESTS` | `ON` if top-level | Build the example, the overhead benchmark and nbench's own tests. |
| `NBENCH_INSTALL` | `ON` if top-level | Generate install rules and the CMake package. |

With `NBENCH_PERF=OFF`, or on a system without `<linux/perf_event.h>`, the
harness counts no hardware events on Linux. It still reports time, CPU time,
page faults and memory, and it lists each counter as uncounted with the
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
each header includes its definitions itself. In the compiled form,
`NBENCH_LINKED` is defined and
[cpp/src/nbench.cpp](../cpp/src/nbench.cpp) compiles the definitions once.

The code that runs between two reads of a case's counters is defined in the
headers in every form. This includes the benchmark loop, the calibration
checks, the start and stop of the counters and the clock. The functions that
the headers only declare are never inlined, not even in the header-only
form, so the code around their calls is the same too. As a result, a case counts the
same instructions in every form.

The library is compiled with `-fno-exceptions -fno-rtti`. The shared library
is built with `NBENCH_SHARED`, which exports the public symbols, and with
`-fvisibility=hidden`. It is linked with `-nostdlib++` where the toolchain
supports it, so it does not depend on the C++ standard library. The
`nbench::nbench` target carries the definitions and flags that a program
needs, so you do not have to set them yourself.

A program must be compiled for the same form as the library it links. All
names of the harness live in an inline namespace that encodes the protocol
version and the form. The form says whether the harness is header-only or
linked and whether it is hosted, freestanding or freestanding with its own
Linux system calls. It also says whether the harness counts with perf. For
example,
`nbench::State` is really `nbench::v3_linked_hosted_perf::State` in a static
or shared build with perf. A program compiled for a different form fails to
link instead of misbehaving at run time.

## What the harness does not use

The harness does not allocate memory, throw exceptions, use RTTI or call code
from the C++ standard library out of line. Your cases can use all of these
freely.

nbench's own tests check this. They build the example with
`-fno-exceptions -fno-rtti` and link it with `-nostdlib++`. Under an
allocation-counting `LD_PRELOAD` library, `--list` and a single-threaded
`--run` allocate no more than an empty program. Starting threads does
allocate, because the C library allocates thread-local storage for each
thread. On Windows there is no `LD_PRELOAD`, so the tests instead check that
the object file refers to no allocation functions.

If you link with `-nostdlib++`, compile with `-fno-exceptions` as well.
Otherwise the compiler refers to the C++ library's exception support, and the
program fails to link.

## Freestanding

With `NBENCH_FREESTANDING`, the harness is compiled with `-ffreestanding`,
includes no C library headers and calls no C library functions. It supports
only one thread: an instance of a case with more than one thread fails with
`cannot start a thread`. It is available in the header-only and static
forms.

Every freestanding program has to provide what GCC and Clang expect from
freestanding code: `memcpy`, `memmove`, `memset` and `memcmp`, and startup
code that runs static constructors before `main`. The harness needs both,
because it clears its tables with `memset` and registers cases in static
constructors. In a freestanding build, `NBENCH_MAIN()` gives `main` C
linkage. If your compiler enables the stack protector by default, compile
the program with `-fno-stack-protector` or provide `__stack_chk_fail`. The
static library is built without the stack protector.

What else the program must provide depends on the target.

### Linux without the C library

On Linux on x86_64, aarch64 and riscv64, the harness makes the system calls
it needs itself and includes only the kernel's headers (`<asm/unistd.h>`,
`<linux/perf_event.h>` and `<linux/errno.h>`). It needs no hooks from the
program, and it provides almost everything a hosted build does:

- hardware counters through `perf_event_open`, including `--counter`;
- the clock through `clock_gettime`;
- output to standard output and standard error through `write`;
- the CPU time and minor page faults of the thread;
- the resident memory of the process, read from `/proc/self/status`;
- `--cpus`, through `sched_setaffinity`.

The program can still define either of these functions, and the harness then
uses it instead of its own system call:

```cpp
extern "C" uint64_t nbench_now_ns(void);
extern "C" long nbench_write(const void *data, unsigned long size);
```

Without `nbench_now_ns`, the harness reads the clock with the
`clock_gettime` system call. This takes about 100 ns, which is slower than
the C library's clock in the vDSO. The time of a case includes the clock
reads at the start and end of its loop and at each pause.

[cpp/tests/freestanding_linux.cpp](../cpp/tests/freestanding_linux.cpp) is
such a program. It defines its own `_start`, uses no hooks and is linked
with `-nostdlib -static`.

### Bare metal

On other targets, or when `NBENCH_NO_SYSCALLS` is defined, the harness makes
no system calls. Define `NBENCH_NO_SYSCALLS` to build for bare metal with a
compiler that targets Linux. The program must provide a clock and an output
function, and it can provide counters for cycles and instructions:

```cpp
extern "C" uint64_t nbench_now_ns(void);                              // required
extern "C" long nbench_write(const void *data, unsigned long size);   // required
extern "C" uint64_t nbench_cycles(void);                              // optional
extern "C" uint64_t nbench_instret(void);                             // optional
```

`nbench_write` receives both the results and the error messages.
`nbench_cycles` and `nbench_instret` provide the counters named `cycles` and
`instructions`. The harness uses them wherever it does not count with perf,
which includes a Linux build with `NBENCH_PERF=OFF`. A bare-metal program
has no threads, CPU time, page faults, memory figures or `--cpus`.

[cpp/tests/freestanding.cpp](../cpp/tests/freestanding.cpp) is a program
that provides the hooks. It implements them with the C library, so that it
can run in the tests.

## Windows

The harness supports GCC and Clang from MinGW-w64. It does not support MSVC,
because its headers use GCC extensions such as `asm volatile` and
`__builtin_clzll`.

The harness calls the Win32 API directly. It does not use winpthreads, so
both thread models of MinGW-w64 work. It declares the functions it needs
itself instead of including `<windows.h>`, and the declarations match the
ones in `<windows.h>`. Your program can include `<windows.h>` before or after
`<nbench/bench.hpp>`.

Build a Windows program without the C++ runtime DLLs and with address
randomization turned off:

```sh
x86_64-w64-mingw32-g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -Icpp/include \
  bench.cpp -o bench.exe -nostdlib++ -static -Wl,--disable-dynamicbase
```

`-Wl,--disable-dynamicbase` does on Windows what `setarch -R` does on Linux:
the image and the stack stay at the same addresses in every run.
`nbench::entry` probes the stack through MinGW's `__chkstk_ms`, which comes
from libgcc and is linked into the program.

On Windows, the harness provides threads, the clock through
`QueryPerformanceCounter` and the resident and peak working set of the
process. `--cpus` works within one processor group. On a system with more than
one processor group, `--cpus` fails. A thread's stack has the size that the
image sets, which is 2 MiB with MinGW-w64. Change it with
`-Wl,--stack,N`.

The only hardware counter on Windows is `cycles`. It counts the ticks of the
time-stamp counter while the thread ran, in user and kernel mode, as
`QueryThreadCycleTime` reports them. This is not the number of core clock
cycles in user mode that perf counts on Linux. It can be lower than on Linux
when the core runs faster than the time-stamp counter. `cpu_ns` is these
ticks converted at the counter's rate. Windows counts page faults per
process, not per thread, so `minor_faults` is not reported. The other
counters are listed as uncounted:

```
$ ./first.exe --run hash
{"protocol":3}
{"case":"hash","threads":1,"iterations":80043996,"operations":80043996,"ns":100001000,"per_op":{"cycles":429487870,"cpu_ns":99885795},"values":{"rss_kb":3624,"peak_rss_kb":3624},"uncounted":{"instructions":"not counted on Windows","branch_misses":"not counted on Windows","l1d_misses":"not counted on Windows","l2_misses":"not counted on Windows","dtlb_misses":"not counted on Windows"}}
```

nbench running under WSL can run Windows programs like Linux ones. See
[Running](running.md) for what differs.

[Developing nbench](development.md) describes the build trees and CI jobs
that cover these configurations.
