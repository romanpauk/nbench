# Writing benchmarks

A benchmark program links the nbench harness, the C++ library in
[cpp/include/nbench](../cpp/include/nbench).
[examples/minimal/bench.cpp](../examples/minimal/bench.cpp) is a complete
program that exercises most of the API. The comment at the top of
[cpp/include/nbench/bench.hpp](../cpp/include/nbench/bench.hpp) is the
normative definition of the API, the command line and the output.

[Building nbench](building.md) describes CMake integration.
[Running](running.md) describes how `nbench run` executes the program.

## Minimal program

A benchmark program consists of cases. A case is a function that takes an
`nbench::State &` and iterates over it:

```cpp
#include <nbench/bench.hpp>

#include <stdint.h>

static uint64_t mix(uint64_t x) {
  x ^= x >> 33;
  x *= 0xff51afd7ed558ccdull;
  x ^= x >> 33;
  return x;
}

static void hash(nbench::State &s) {
  uint64_t x = 1;
  for (auto _ : s) {
    x = mix(x);
    nbench::keep(x);
  }
}
NBENCH(hash, "hash");

NBENCH_MAIN();
```

`NBENCH` registers the function as a case under the given name. One
execution of the loop body is an iteration. The harness determines the
iteration count and measures time and hardware counters from the start of
the loop to its end. `nbench::keep(x)` marks `x` as used, which prevents the
compiler from eliminating the computation that produced it.

`NBENCH_MAIN()` defines `main`. Alternatively, link the program against
`nbench::main`, or define `main` to return `nbench::entry(argc, argv)`, which
runs the cases selected by the command line. `nbench::entry` places the
stack frame of `main` at a fixed offset within a page, so that the size of
the environment and the arguments does not affect the counts of a case.
`nbench::main(argc, argv)` runs the cases without this placement.

Without arguments, the program runs every case and prints a table of time,
cycles and instructions per operation and the iteration count:

```
$ ./first
hash                                                    2.95 ns/op      7.09 cycles     14.00 instr      33847692 it
$ ./first --list
{"protocol":4}
{"case":"hash","file":"first.cpp","line":12}
```

nbench runs each case in a separate process with `--run NAME` and reads the
results as JSON lines:

```
$ ./first --run hash
{"protocol":4}
{"case":"hash","threads":1,"iterations":52389887,"operations":52389887,"ns":100000877,"per_op":{"instructions":733465166,"cycles":369394014,"branch_misses":966,"l1d_misses":1437,"l2_misses":2629,"dtlb_misses":80,"minor_faults":0,"cpu_ns":71794491},"values":{"rss_kb":3836,"peak_rss_kb":3900}}
```

To compare builds of the program with nbench, declare it as a `Native`
suite in `nbench_conf.py`. See [Configuration](configuration.md).

## Cases and their names

Options after the case name add dimensions to the case. The harness
registers one instance of the case for each combination of their values.
Each instance has a distinct name, which `--list` prints and `--run`
selects.

### Arguments

`nbench::args` specifies rows of arguments: at most 64 rows of at most four
values each. `s.arg(i)` returns value `i` of the current row, or 0 if the
row has fewer values:

```cpp
static void sum(nbench::State &s) {
  static uint64_t words[1 << 16];
  const uint64_t size = s.arg(0);
  uint64_t total = 0;
  for (auto _ : s) {
    for (uint64_t i = 0; i < size; ++i) total += words[i];
    nbench::keep(total);
  }
  s.operations(size);
}
NBENCH(sum, "sum", nbench::args{{64}, {4096}});
```

This registers `sum/64` and `sum/4096`: each value is appended to the name
after a `/`.

`nbench::arg_names` assigns names to the arguments in order. A named
argument appears in the case name as `NAME:VALUE`:

```cpp
NBENCH(copy, "copy", nbench::args{{4096, 1}, {4096, 8}},
       nbench::arg_names{"size", "stride"});
```

This registers `copy/size:4096/stride:1` and `copy/size:4096/stride:8`.

### Threads

`nbench::threads` takes up to 16 thread counts in the range 1 to 1024. For
each count N, the harness runs N threads, each of which calls the case
function with its own `State`; the calling thread has index 0.
`s.threads()` returns the thread count and `s.thread_index()` the index of
the current thread.

```cpp
static void spin(nbench::State &s) {
  uint64_t x = static_cast<uint64_t>(s.thread_index());
  for (auto _ : s) {
    x = x * 3 + 1;
    nbench::keep(x);
  }
}
NBENCH(spin, "spin", nbench::args{{1}, {2}}, nbench::threads{1, 4});
```

The name of a case with `nbench::threads` ends in `/threads:N`. nbench
parses the thread count from this suffix and sets the CPU affinity of the
process to a sufficient number of cores. Arguments vary slowest, so the
instances are listed in this order:

```
$ ./cases --list
...
{"case":"spin/1/threads:1","file":"cases.cpp","line":30}
{"case":"spin/1/threads:4","file":"cases.cpp","line":30}
{"case":"spin/2/threads:1","file":"cases.cpp","line":30}
{"case":"spin/2/threads:4","file":"cases.cpp","line":30}
```

The naming scheme follows Google Benchmark.

### Fixed iterations

`nbench::iterations{N}` fixes the iteration count at N and disables
calibration. The `--iterations` option overrides it.

```cpp
NBENCH(latency, "latency", nbench::iterations{200000});
```

### Templates and macros

`NBENCH` takes the function as its first macro argument. A template
specialization whose argument list contains a comma must be parenthesized:

```cpp
NBENCH((insert<uint32_t, uint64_t>), "insert<uint32_t, uint64_t>");
```

`NBENCH` derives the name of its static object from the source line, so two
`NBENCH` invocations on one line do not compile. A user-defined macro that
registers several cases must therefore define `nbench::Case` objects with
distinct names itself. An `nbench::Case` takes the file and line of its
registration first:

```cpp
#define SIZES(function)                                                 \
  static nbench::Case function##_small(__FILE__, __LINE__, function,    \
                                       #function "/small",              \
                                       nbench::args{{64}});             \
  static nbench::Case function##_large(__FILE__, __LINE__, function,    \
                                       #function "/large",              \
                                       nbench::args{{65536}})
SIZES(sum);
```

This registers `sum/small/64` and `sum/large/65536`, both at the line of
`SIZES(sum)`.

### Source locations

`NBENCH` records the file and line of its invocation, `__FILE__` and
`__LINE__`, which `--list` reports for every instance of the case (see
[Listing](#listing)). For an invocation that spans several lines, GCC gives
its first line and Clang its last.

### Registration order

Cases are listed and run in registration order. Within a translation unit,
this is the order of definition. Across translation units, it is the order
of static initialization, which with GCC and Clang follows the link order.
A case name, including its arguments and thread count, has at most 255
characters; the harness truncates longer names.

## The benchmark loop

The loop has two equivalent forms, which compile to the same instructions:

```cpp
for (auto _ : s) {
  work();
}

while (s.keep_running()) {
  work();
}
```

The clang-tidy static analyzer reports the unused variable of the
range-based form as a dead store; projects that use it may prefer
`while (s.keep_running())`.

Only the loop is measured. Code before the loop is setup, and code after it
reports results. Every case must execute its loop; a case that returns
without entering it fails with `the case did not run its loop`.

`break` terminates the loop early, and the harness reports the iterations
that ran.

`s.iterations()` returns the iteration count. For a case with fixed
iterations or several threads, the count is known before the loop starts.
For a calibrated single-threaded case, it is final only after the loop
ends. After the loop, `s.iterations()` returns the iterations that the
current thread ran.

In a multi-threaded case, all threads synchronize on a barrier before the
loop, start together and run the same number of iterations.

### Optimization barriers

- `nbench::keep(value)` forces the compiler to treat `value` as read and
  possibly modified, so the code that computed it is not eliminated.
- `nbench::clobber()` forces the compiler to treat all preceding memory
  writes as observable.

Both are empty `asm` statements. They emit no instructions but constrain
the optimizations the compiler may perform across them.

## Operations and custom values

By default, one iteration is one operation. Reports divide the time and
every counter by the operation count and thus show cost per operation.

`s.operations(n)` sets the number of operations per iteration of the
current thread. `s.total_operations(n)` sets the total operation count of
the thread instead. The operation counts of all threads are summed.

A case can report its own metrics:

- `s.add(name, n)` adds `n` to a count. Counts are summed over all threads
  and reported per operation, like the hardware counters.
- `s.counter(name, x)` records the value `x` unchanged, such as a size or a
  ratio. A later call with the same name overwrites the value.
- `s.counter(sub, name, x)` records a value for the sub-case `NAME/SUB`,
  which appears in the results as a separate case. Histograms use it to
  report latency percentiles.

The harness stores `name` and `sub` as pointers, so both must have static
storage duration, such as string literals. A case can report up to 32
counts and 32 values; further names are ignored.

```cpp
static void sum(nbench::State &s) {
  static uint64_t words[1 << 16];
  const uint64_t size = s.arg(0);
  for (uint64_t i = 0; i < size; ++i) {
    words[i] = i;
  }
  uint64_t total = 0;
  for (auto _ : s) {
    for (uint64_t i = 0; i < size; ++i) {
      total += words[i];
    }
    nbench::keep(total);
  }
  s.operations(size);
  s.add("words_read", static_cast<int64_t>(s.iterations() * size));
  s.counter("block_kb", static_cast<double>(size * sizeof(uint64_t)) / 1024);
}
NBENCH(sum, "sum", nbench::args{{4096}});
```

```
$ ./values --run sum/4096
{"protocol":4}
{"case":"sum/4096","threads":1,"iterations":130655,"operations":535162880,"ns":100001208,"per_op":{"instructions":2141700711,"cycles":539623109,"branch_misses":143731,"l1d_misses":96425,"l2_misses":474,"dtlb_misses":42,"minor_faults":0,"cpu_ns":100023560,"words_read":535162880},"values":{"rss_kb":3740,"peak_rss_kb":3740,"block_kb":32}}
```

The count appears in `per_op` as a total, which nbench divides by
`operations`. The value appears in `values` unchanged.

### Reserved names

A case cannot use a name that the harness or nbench reports itself. The
reserved names are the counter names (by default `instructions`, `cycles`,
`branch_misses`, `l1d_misses`, `l2_misses` and `dtlb_misses`) and the keys
`minor_faults`, `cpu_ns`, `rss_kb`, `peak_rss_kb`, `rss_mb`, `peak_rss_mb`,
`ns_per_op`, `iterations`, `operations`, `threads`, `off_cpu`, `error`,
`context`, `subcases`, `repeated`, `suite`, `case`, `variant` and
`repetition`. A name passed to `s.add` cannot also be passed to
`s.counter`. A case that violates either rule fails with an error that
names the key:

```
{"case":"bad","error":"the case's metric \"cycles\" is a key nbench reports itself"}
```

### Failing a case

`s.fail(message)` marks the case as failed; the case function should return
immediately afterwards. The message must have static storage duration.
`s.failed()` returns whether the case has failed.

```cpp
static void sum(nbench::State &s) {
  const uint64_t size = s.arg(0);
  if (size > sizeof words / sizeof words[0]) {
    s.fail("size is larger than the buffer");
    return;
  }
  ...
}
```

```
$ ./values --run sum/1048576
{"protocol":4}
{"case":"sum/1048576","error":"size is larger than the buffer"}
```

The program then exits with status 1.

## Pausing

`s.pause()` and `s.resume()` exclude part of an iteration from the time and
the counters. They are intended for work that the measured part consumes,
such as constructing the objects that the iteration destroys:

```cpp
static void pop(nbench::State &s) {
  Stack stack;
  uint64_t value = 0;
  for (auto _ : s) {
    s.pause();
    for (uint64_t i = 0; i < 256; ++i) {
      stack.push(i);
    }
    s.resume();
    while (stack.pop(value)) {
      nbench::keep(value);
    }
  }
  s.operations(256);
}
```

The time of a case that pauses is its unpaused time. The run limits still
apply: `--min-time-ns` counts unpaused time only, and `--max-wall-ns`
counts all wall time.

Pausing is expensive. Each pause and resume reads the counters, the CPU
time of the thread and its page faults through system calls, which costs a
few microseconds of unmeasured wall time. The counters also include the two
clock reads of each pause and resume pair, about 200 instructions. Pause
once per batch of operations, as in the example above, rather than once per
operation.

## Hardware counters

On Linux, each thread of a case counts hardware events through
`perf_event_open` while it executes its loop. The default events, counted
in user mode, are `instructions`, `cycles`, `branch_misses`, `l1d_misses`,
`l2_misses` and `dtlb_misses`. The harness also measures the minor page
faults (`minor_faults`) and CPU time (`cpu_ns`) of each thread and sums the
counts of all threads. After the case, it reads the resident set size of
the process (`rss_kb`) and its peak (`peak_rss_kb`).

The `--counter` option replaces the default counters and is given once per
counter. `--counter NAME` selects a default counter by name, and
`--counter NAME=EVENT` defines a counter for a perf event:

```
$ ./nbench_example --run hash --counter instructions --counter retired=4:0xc0 --counter kernel_cycles=0:0/k
{"protocol":4}
{"context":"example","value":"minimal"}
{"case":"hash","threads":1,"iterations":77150620,"operations":77150620,"ns":100000110,"per_op":{"instructions":1080114218,"retired":1080114218,"minor_faults":0,"cpu_ns":100008189},"values":{"rss_kb":1588,"peak_rss_kb":1588},"uncounted":{"kernel_cycles":"Permission denied"}}
```

`EVENT` has the form `TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]`. The numbers
are the `perf_event_attr` fields of the same names, in decimal or in
hexadecimal with a `0x` prefix. `MODES` is any combination of `u` (user),
`k` (kernel) and `h` (hypervisor) and defaults to `u`. A name given more
than once counts the sum of its events; this counts one event on each core
type of a hybrid CPU. A name consists of `a-z`, `0-9` and `_`, has at most
63 characters and must not be a [reserved name](#reserved-names). At most
16 events can be specified. `--no-counters` disables counting and is
mutually exclusive with `--counter`.

nbench passes `--counter` when the configuration selects non-default
counters; it is rarely given by hand. See [Configuration](configuration.md).

The harness opens all events as one group, so that they count the same
instructions. If the PMU cannot schedule the whole group, the harness
removes events from the group one at a time and opens them individually.
The kernel then multiplexes the hardware counters among them, and the
harness scales their counts. A result line lists such counters under
`scaled`, with the fraction of time each was counted. A counter that could
not be counted at all is absent from `per_op` and listed under `uncounted`
with the reason, as `kernel_cycles` is in the example above.

Each thread holds one file descriptor per event, so a case with many
threads may require a higher `ulimit -n`.

On Windows, the only counter is `cycles`; see
[Building nbench](building.md#windows) for its definition there. A Linux
build with `NBENCH_PERF=OFF` counts nothing and lists every counter as
uncounted.

## Cases that start their own threads

The harness counts only the threads it starts. A case that starts its own
threads instead of using `nbench::threads` must count them itself. Each of
its threads creates an `nbench::Counters`, which counts the calling thread,
and the case adds the counts to its result with
`s.add_counts(counts, faults)`. The second argument is the minor fault count
of the thread, or a negative number if it is unknown. The case can also
measure its own time and report it with `s.set_ns(ns)`, which replaces the
measured loop time. The following is abridged from
[examples/minimal/bench.cpp](../examples/minimal/bench.cpp):

```cpp
struct Worker {
  uint64_t iterations = 0;
  nbench::Counts counts{};
  int64_t faults = 0;
  nbench::platform::Thread thread;
};

static void *work(void *argument) {
  auto *worker = static_cast<Worker *>(argument);
  nbench::Counters counters;
  const int64_t faults = nbench::platform::minor_faults();
  counters.start();
  uint64_t x = 1;
  for (uint64_t i = 0; i < worker->iterations; ++i) {
    x = mix(x);
    nbench::keep(x);
  }
  worker->counts = counters.stop();
  worker->faults = nbench::platform::minor_faults() - faults;
  return nullptr;
}

static void own(nbench::State &s) {
  static Worker workers[8];
  const auto n = static_cast<int>(s.arg(0));
  uint64_t ns = 0;
  for (auto _ : s) {
    const uint64_t start = nbench::platform::now_ns();
    for (int i = 0; i < n; ++i) {
      workers[i].iterations = 1000;
      if (!workers[i].thread.start(work, &workers[i])) {
        s.fail("cannot start a thread");
        return;
      }
    }
    for (int i = 0; i < n; ++i) {
      workers[i].thread.join();
      s.add_counts(workers[i].counts, workers[i].faults);
    }
    ns += nbench::platform::now_ns() - start;
  }
  s.set_ns(ns);
  s.operations(static_cast<uint64_t>(n) * 1000);
}
NBENCH(own, "own", nbench::args{{2}, {4}}, nbench::arg_names{"threads"});
```

The thread count is an argument named `threads`, so the instances are named
`own/threads:2` and `own/threads:4`. nbench parses the count from the name
and sets the CPU affinity as it does for `nbench::threads`.

`nbench::platform::Thread`, `now_ns` and `minor_faults` are declared in
[cpp/include/nbench/platform.hpp](../cpp/include/nbench/platform.hpp). A
case can equally use `std::thread` or any other thread library.

When several threads call `s.set_ns`, the time of the run is the largest
value set by any thread.

## Latency histograms

The time per operation is a mean. To measure the distribution of individual
call latencies, time each call with `nbench::ticks()` and add the result to
an `nbench::Histogram`:

```cpp
static void latency(nbench::State &s) {
  nbench::Histogram calls;
  uint64_t x = 1;
  while (s.keep_running()) {
    const uint64_t t0 = nbench::ticks();
    x = mix(x);
    nbench::keep(x);
    calls.add(nbench::ticks() - t0);
  }
  calls.report(s, "mix", nbench::ticks_per_ns());
}
NBENCH(latency, "latency", nbench::iterations{200000});
```

`nbench::ticks()` reads the time-stamp counter on x86 and the virtual
counter on Arm; on other architectures, it returns the clock in
nanoseconds. `nbench::ticks_per_ns()` measures the tick rate once, over
20 ms.

`report(s, "mix", rate)` reports the sub-case `latency/mix` with the values
`p50_ns`, `p99_ns`, `p999_ns`, `p9999_ns` and `max_ns`:

```
$ ./nbench_example --run latency
{"protocol":4}
{"context":"example","value":"minimal"}
{"case":"latency","threads":1,"iterations":200000,"operations":200000,"ns":8221867,"per_op":{"instructions":7998466,"cycles":20628649,"branch_misses":48802,"l1d_misses":142,"l2_misses":285,"dtlb_misses":13,"minor_faults":0,"cpu_ns":4005727},"values":{"rss_kb":1664,"peak_rss_kb":1664}}
{"case":"latency/mix","parent":"latency","values":{"p50_ns":10.0002553320351,"p99_ns":10.0002553320351,"p999_ns":10.0002553320351,"p9999_ns":66.7458902393968,"max_ns":4334020.65860601}}
```

A histogram has eight buckets per power of two, which bounds the relative
error of a percentile at 12.5%. The maximum is exact. A histogram occupies
4 KiB and does not allocate. `h.quantile(q)`, `h.maximum()` and
`h.samples()` return a quantile in ticks, the maximum and the sample count.

## Context

A program can report properties of its build or environment, such as the
allocator or library build it uses, before any case runs. `NBENCH_CONTEXT`
registers a hook that reports them with `c.put(key, value)`:

```cpp
static bool allocator(nbench::Context &c) {
  const char *name = getenv("ALLOCATOR");
  if (name == nullptr) {
    fprintf(stderr, "ALLOCATOR is not set\n");
    return false;
  }
  return c.put("allocator", name);
}
NBENCH_CONTEXT(allocator);
```

A hook can also be a lambda:

```cpp
NBENCH_CONTEXT(+[](nbench::Context &c) { return c.put("example", "minimal"); });
```

With `--run` and `--json`, each value is emitted as a `context` line after
the protocol line. With table output, the values are printed to standard
error as `key: value`:

```
$ ALLOCATOR=glibc ./context --run hash
{"protocol":4}
{"context":"allocator","value":"glibc"}
{"case":"hash","threads":1,"iterations":78883189,"operations":78883189,"ns":100000237,"per_op":{"instructions":1104370289,"cycles":552404248,"branch_misses":668,"l1d_misses":492,"l2_misses":584,"dtlb_misses":98,"minor_faults":0,"cpu_ns":100012458},"values":{"rss_kb":3848,"peak_rss_kb":3848}}
$ ALLOCATOR=glibc ./context
allocator: glibc
hash                                                    1.27 ns/op      7.00 cycles     14.00 instr      78978666 it
```

nbench stores the context with the results. The `verify` function of a
variant can check it, for example to confirm that a preloaded library
interposed `malloc`. See [Configuration](configuration.md).

The hooks also run for `--list`, with their output suppressed. A hook that
returns false terminates the program with exit status 1 before any case is
listed or run. The harness prints no diagnostic, so the hook must print the
reason itself:

```
$ ./context --list
ALLOCATOR is not set
```

A program can thus refuse to run in an environment that would invalidate
its results. Because `--list` fails as well, nbench skips the suite under
that variant and records a reason that includes the last line the program
printed to standard error.

## The program's command line

| Option | Description |
|---|---|
| `--list` | Prints the protocol line and then one JSON line per case with its name and source location. Nothing else is printed to standard output. See [Listing](#listing). |
| `--run NAME` | Runs the case with exactly this name and prints its results as JSON lines. |
| `--filter TEXT` | Without `--run`, runs every case whose name contains `TEXT`. Without `--filter`, every case runs. |
| `--json` | Without `--run`, prints the results as JSON lines instead of a table. |
| `--min-time-ns N` | Ends calibration once the case has run for `N` ns unpaused. The default is 100 ms. |
| `--max-wall-ns N` | Ends calibration once the case has run for `N` ns of wall time, paused or not. By default there is no limit. |
| `--min-iterations N` | Ends calibration once the case has run `N` iterations. |
| `--stable-ppm N` | Ends calibration once two consecutive spans agree on the time per iteration within `N` parts per million. |
| `--iterations N` | Runs exactly `N` iterations without calibration. The four options above then have no effect. |
| `--repetitions N` | Runs each selected case `N` times in succession within this process. |
| `--no-counters` | Counts no hardware events. |
| `--counter NAME[=EVENT]` | Counts this counter instead of the defaults. See [Hardware counters](#hardware-counters). |
| `--cpus LIST` | Sets the CPU affinity of the process to these CPUs, such as `0-3,8`, before any case runs. |

`--list` always lists every case, and `--run` ignores `--filter`.

Calibration ends at the first limit reached. When nbench runs the program,
it derives these options from the run limits of the suite; see
[Running](running.md).

The program exits with status 0 when every selected case ran, and 1 when a
case failed or no case matched. On an unknown option, a missing or invalid
value or a `--counter` it cannot count, the program prints the usage to
standard error and exits with status 2:

```
$ ./nbench_example --bogus
nbench: cannot take --bogus (protocol 4)
usage: [--list] [--run NAME] [--filter TEXT] [--json]
       [--min-time-ns N] [--max-wall-ns N] [--min-iterations N]
       [--stable-ppm N] [--iterations N]
       [--repetitions N] [--no-counters] [--cpus LIST]
       [--counter NAME[=TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]]]...
```

If the affinity of `--cpus` cannot be set, the program prints the reason to
standard error and exits with status 1; with `--run`, it also prints the
protocol line and an error line for the case. On Windows, the CPUs must
belong to one processor group. nbench passes `--cpus` to programs that
`taskset` cannot reach, such as a Windows program run from WSL.

### Listing

`--list` prints the protocol line and then one line per case, in
registration order. Each line has the case name and the file and line of
its [registration](#source-locations). The paths in this example are
shortened:

```
$ ./nbench_example --list
{"protocol":4}
{"case":"hash","file":"/src/examples/minimal/bench.cpp","line":28}
{"case":"sum/64","file":"/src/examples/minimal/bench.cpp","line":47}
{"case":"sum/4096","file":"/src/examples/minimal/bench.cpp","line":47}
...
{"case":"own/threads:4","file":"/src/examples/minimal/bench.cpp","line":121}
```

All instances of one `NBENCH`, one per argument row and thread count, have
the same file and line. `file` is `__FILE__` as the compiler expands it,
which in a CMake build is usually an absolute path. Names and paths are
JSON strings, so `"`, `\` and control characters are escaped. Context hooks
run first and their output is suppressed. `nbench list` prints the same
cases as text, or with `--json` as JSON lines with their programs; see
[Running](running.md#output-for-tools).

## Calibration

A single-threaded case calibrates within its loop, in a single attempt. The
harness reads the clock after the first iteration and then at checkpoints
at which the total iteration count at most doubles. When the time per
iteration measured so far predicts that the minimum time or the maximum
wall time will be reached sooner, the next checkpoint is placed at that
predicted iteration. Calibration ends at the first checkpoint at
which a limit is met. No iterations are discarded: the reported iterations
include those spent on calibration. The loop executes the same instructions
per iteration whether the case calibrates or runs a fixed iteration count;
calibration adds only the clock reads at its checkpoints.

With `--stable-ppm`, the harness compares the time per iteration of
consecutive spans between checkpoints. Each span lasts at least one
millisecond, or a quarter of the minimum time if that is shorter.

A multi-threaded case cannot stop all threads at the same point, so it runs
complete attempts instead. Each attempt runs a fixed iteration count on
every thread, up to ten times the count of the previous attempt. The
harness reports the first attempt that meets a limit. If the next attempt
would not fit in the remaining wall time, it reports the last attempt
instead. With `--stable-ppm`, it compares consecutive attempts.

Neither mode overruns `--max-wall-ns` significantly, because each
checkpoint or attempt is sized from the time per iteration measured so far.

The time of a case is the wall time from the start of the loop on the first
thread to the end of the loop on the last thread, or the largest value set
by any thread with `s.set_ns`.

## Using the counters without the harness

[cpp/include/nbench/counters.hpp](../cpp/include/nbench/counters.hpp) is
usable standalone by a program that measures its own operations. It
provides `nbench::Counters`, which counts the calling thread, and
`nbench::Line`, which writes one JSON object per line:

```cpp
#include <nbench/counters.hpp>

#include <stdint.h>

static volatile uint64_t sink;

static void work(uint64_t n) {
  uint64_t x = 1;
  for (uint64_t i = 0; i < n; ++i) {
    x = x * 6364136223846793005ull + 1442695040888963407ull;
  }
  sink = x;
}

int main() {
  const uint64_t calls = 1000000;
  nbench::Counters counters;
  counters.start();
  work(calls);
  const nbench::Counts counts = counters.stop();

  const int instructions = nbench::Counters::index("instructions");
  nbench::Line line;
  line.str("operation", "work").num("calls", static_cast<int64_t>(calls));
  if (counts.value[instructions] >= 0) {
    line.real("instructions_per_call",
              static_cast<double>(counts.value[instructions]) /
                  static_cast<double>(calls));
  } else {
    line.str("uncounted", nbench::Counters::why(counts.error[instructions]));
  }
  line.emit();
}
```

```
$ ./standalone
{"operation":"work","calls":1000000,"instructions_per_call":4.000041}
```

`start` and `stop` can be called repeatedly; `stop` returns the accumulated
counts of all intervals so far. A counter that was not counted has the
value -1, and `Counters::why(counts.error[k])` describes the reason.
`Counters::size()` and `Counters::name(k)` enumerate the counters.
`Counters::configure(specs, count)` selects other counters, in the
`--counter` syntax, and must be called before any `Counters` object is
created.

`Line` provides `str`, `num` and `real` for fields and `open` and `close`
for nested objects. `emit` writes the line to standard output.

nbench reads such output through a `Command` suite with a `regex` parser,
as in [examples/overhead/nbench_conf.py](../examples/overhead/nbench_conf.py).

## The output protocol

nbench reads the output of `--run` according to the nbench protocol,
version 4. A program that does not use the harness can implement the
protocol and run as a `Native` suite. The comment at the top of
[cpp/include/nbench/bench.hpp](../cpp/include/nbench/bench.hpp) is its
specification.

The program must accept `--list`, `--run NAME` and the run options listed
under [the command line](#the-programs-command-line), and exit with status 2
on an option it does not support. Both print JSON objects, one per line, to
standard output; `--list` is described under [Listing](#listing), and
`--run` prints:

```
$ ./nbench_example --run latency --repetitions 2
{"protocol":4}
{"context":"example","value":"minimal"}
{"case":"latency","repetition":0,"threads":1,"iterations":200000,"operations":200000,"ns":3836937,"per_op":{"instructions":7840671,"cycles":20280098,"branch_misses":49249,"l1d_misses":45,"l2_misses":222,"dtlb_misses":10,"minor_faults":0,"cpu_ns":3848027},"values":{"rss_kb":1852,"peak_rss_kb":1916}}
{"case":"latency/mix","parent":"latency","repetition":0,"values":{"p50_ns":10.0002656104589,"p99_ns":20.2330955374401,"p999_ns":20.2330955374401,"p9999_ns":20.2330955374401,"max_ns":38675.9109662915}}
{"case":"latency","repetition":1,"threads":1,"iterations":200000,"operations":200000,"ns":3674078,"per_op":{"instructions":7780032,"cycles":20361636,"branch_misses":54726,"l1d_misses":39,"l2_misses":40,"dtlb_misses":0,"minor_faults":0,"cpu_ns":3680868},"values":{"rss_kb":1916,"peak_rss_kb":1916}}
{"case":"latency/mix","parent":"latency","repetition":1,"values":{"p50_ns":10.0002656104589,"p99_ns":10.0002656104589,"p999_ns":10.0002656104589,"p9999_ns":10.0002656104589,"max_ns":23870.6340121654}}
$ ./nbench_example --run nope
{"protocol":4}
{"context":"example","value":"minimal"}
{"case":"nope","error":"no such case"}
```

The line types are:

- `{"protocol": 4}` is the first line and states the protocol version.
- `{"context": KEY, "value": TEXT}` reports a context value. Context lines
  precede all results.
- `{"case": NAME, ...}` with `threads`, `iterations`, `operations`, `ns`,
  `per_op` and `values` is a result.
- `{"case": NAME/SUB, "parent": NAME, "values": {...}}` is a sub-case. It
  immediately follows the result of its case.
- `{"case": NAME, "error": TEXT}` reports that the case failed or does not
  exist.
- `{"case": NAME, "file": FILE, "line": N}` is a case of `--list` and its
  source location.

The fields of a result are:

| Field | Description |
|---|---|
| `threads` | The number of threads the harness ran. |
| `iterations` | The largest iteration count of any thread. |
| `operations` | The sum of the operations of all threads. |
| `ns` | The wall time of the run, in nanoseconds. |
| `per_op` | Totals that nbench divides by `operations`: the counters, `minor_faults`, `cpu_ns` and the counts of the case. |
| `values` | Values that nbench stores unchanged: `rss_kb`, `peak_rss_kb` and the values of the case. |
| `repetition` | The zero-based repetition index. Present only when `--repetitions` is greater than 1, on results, sub-cases and errors. |
| `uncounted` | The counters that were not counted, each with the reason. |
| `scaled` | The counters that were multiplexed, each with the fraction of time it was counted. |

nbench converts `rss_kb` and `peak_rss_kb` to `rss_mb` and `peak_rss_mb`
and reports `uncounted` and `scaled` counters as warnings of the run.
Integers are written as integers. Other numbers have up to 15 significant
digits; a value that is not a number is written as `null`.

nbench accepts version 4 only. If a program reports another version or
none, nbench fails its listing and its runs with an error that says so. If a program
rejects an option that nbench passes, the error suggests rebuilding the
program with the current header.
