# Writing benchmarks

This page describes how to write a benchmark program with the nbench
harness, the C++ library in [cpp/include/nbench](../cpp/include/nbench).
[examples/minimal/bench.cpp](../examples/minimal/bench.cpp) is a complete
program that uses most of what this page describes. For a precise definition
of the API, the command line and the output, see the comment at the top of
[cpp/include/nbench/bench.hpp](../cpp/include/nbench/bench.hpp).

[Building nbench](building.md) describes how to add the harness to a CMake
project. [Running](running.md) describes how `nbench run` runs the program.

## A first benchmark

A benchmark program consists of cases. A case is a function that takes an
`nbench::State &` and runs a loop over it:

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

`NBENCH` registers the function as a case under a name. Each pass through the
loop body is one iteration. The harness decides how many iterations to run,
and it measures time and hardware counters from the start of the loop to its
end. `nbench::keep(x)` tells the compiler that `x` is used, so it cannot
remove the work that computed it.

`NBENCH_MAIN()` defines `main`. Instead of using it, you can link the
program against `nbench::main`. If you write `main` yourself, have it return
`nbench::entry(argc, argv)`, which runs the cases that the command line
selects. `nbench::entry` places the stack frame of `main` at a fixed offset
in a page, so that the length of the environment and the arguments does not
change the counts of a case. `nbench::main(argc, argv)` runs the cases
without this placement.

Run without arguments, the program runs every case and prints a table with
the time, cycles and instructions per operation and the number of
iterations:

```
$ ./first
hash                                                    2.95 ns/op      7.09 cycles     14.00 instr      33847692 it
$ ./first --list
hash
```

nbench itself runs each case in a fresh process with `--run NAME` and reads
its results as JSON lines:

```
$ ./first --run hash
{"protocol":3}
{"case":"hash","threads":1,"iterations":52389887,"operations":52389887,"ns":100000877,"per_op":{"instructions":733465166,"cycles":369394014,"branch_misses":966,"l1d_misses":1437,"l2_misses":2629,"dtlb_misses":80,"minor_faults":0,"cpu_ns":71794491},"values":{"rss_kb":3836,"peak_rss_kb":3900}}
```

To compare builds of this program with nbench, describe it as a `Native`
suite in `nbench_conf.py`. See [Configuration](configuration.md).

## Cases and their names

A case can take options after its name. Each option adds a dimension to the
case, and the harness registers one instance of the case for each
combination. Every instance has its own name, which is what `--list` prints
and what `--run` selects.

### Arguments

`nbench::args` gives the case rows of arguments. Each row holds up to four
values, and a case can have up to 64 rows. In the case, `s.arg(i)` returns
value `i` of the current row, or 0 if the row has no such value:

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

This registers `sum/64` and `sum/4096`. Each value is appended to the name
after a `/`.

`nbench::arg_names` names the arguments in order. A named argument appears
in the case name as `NAME:VALUE`:

```cpp
NBENCH(copy, "copy", nbench::args{{4096, 1}, {4096, 8}},
       nbench::arg_names{"size", "stride"});
```

This registers `copy/size:4096/stride:1` and `copy/size:4096/stride:8`.

### Threads

`nbench::threads` runs the case on several threads at once. It takes up to
16 thread counts, each from 1 to 1024. The harness starts the threads, and
each of them calls the case function with its own `State`. The calling
thread is thread 0. In the case, `s.threads()` returns the thread count and
`s.thread_index()` returns the index of the current thread.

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

A case with `nbench::threads` gets `/threads:N` at the end of its name.
nbench reads the thread count from this suffix and places the process on
enough cores. Arguments vary slowest, so the instances of this case are
listed in this order:

```
$ ./cases --list
...
spin/1/threads:1
spin/1/threads:4
spin/2/threads:1
spin/2/threads:4
```

These names follow the conventions of Google Benchmark.

### Fixed iterations

`nbench::iterations` makes the case run exactly that many iterations, with
no calibration. Use it for cases where each iteration is long or where the
iteration count is part of what you measure:

```cpp
NBENCH(latency, "latency", nbench::iterations{200000});
```

The `--iterations` option on the command line overrides it.

### Templates and macros

`NBENCH` takes the function as its first macro argument. If the function is a
template instance whose arguments contain a comma, put it in parentheses:

```cpp
NBENCH((insert<uint32_t, uint64_t>), "insert<uint32_t, uint64_t>");
```

`NBENCH` names its static object after the source line, so two `NBENCH` on
the same line do not compile. This matters for a macro of your own that
registers several cases. Such a macro can define `nbench::Case` objects with
names of its own instead:

```cpp
#define SIZES(function)                                              \
  static nbench::Case function##_small(function, #function "/small", \
                                       nbench::args{{64}});          \
  static nbench::Case function##_large(function, #function "/large", \
                                       nbench::args{{65536}})
SIZES(sum);
```

This registers `sum/small/64` and `sum/large/65536`.

### Registration order

Cases are listed and run in the order they are registered. Within a file,
that is the order in which they are written. Across files, it is the order
in which the static objects are constructed, which with GCC and Clang is the
link order. A case name, including its arguments and thread count, is at
most 255 characters long. The harness truncates longer names.

## The benchmark loop

The loop can be written in two ways, which compile to the same instructions:

```cpp
for (auto _ : s) {
  work();
}

while (s.keep_running()) {
  work();
}
```

clang-tidy's static analyzer reports the unused variable of the range-based
form as a dead store, so you may prefer `while (s.keep_running())` in a
project that uses it.

Only the loop is measured. Code before the loop prepares the case, and code
after it reports results. Every case must run its loop. A case that returns
without entering it fails with `the case did not run its loop`.

`break` leaves the loop early. The harness then reports the iterations that
ran.

`s.iterations()` returns the number of iterations. When the case has fixed
iterations or several threads, the number is known before the loop starts.
When the harness calibrates a single-threaded case, the number is final only
after the loop ends. After the loop, `s.iterations()` returns the iterations
that the current thread ran.

In a case with several threads, all threads wait for each other before the
loop, start together and run the same number of iterations.

### Keeping work from being optimized away

- `nbench::keep(value)` makes the compiler treat `value` as read and possibly
  changed, so it cannot remove the code that computed it.
- `nbench::clobber()` makes the compiler treat every write to memory so far
  as used.

Both are empty `asm` statements. They emit no instructions themselves, but
they limit what the compiler can optimize around them.

## Operations and custom values

By default, an iteration is one operation. Reports divide the time and every
counter by the number of operations, so they show cost per operation.

`s.operations(n)` sets the number of operations in one iteration of the
current thread. `s.total_operations(n)` sets the thread's total number of
operations instead. The operations of all threads are added together.

A case can report values of its own:

- `s.add(name, n)` adds `n` to a count. The counts of all threads are added
  together, and reports show them per operation, like the hardware counters.
- `s.counter(name, x)` records `x` as it is, such as a size or a ratio. If
  the case sets the same name again, the last value wins.
- `s.counter(sub, name, x)` records a value for the sub-case `NAME/SUB`,
  which appears in results as a case of its own. Histograms use it to report
  latency percentiles.

The name and `sub` must be strings that live as long as the program, such as
literals, because the harness stores the pointers. A case can report up to
32 counts and 32 values. Further names are ignored.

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
{"protocol":3}
{"case":"sum/4096","threads":1,"iterations":130655,"operations":535162880,"ns":100001208,"per_op":{"instructions":2141700711,"cycles":539623109,"branch_misses":143731,"l1d_misses":96425,"l2_misses":474,"dtlb_misses":42,"minor_faults":0,"cpu_ns":100023560,"words_read":535162880},"values":{"rss_kb":3740,"peak_rss_kb":3740,"block_kb":32}}
```

The count appears in `per_op` as a total, which nbench divides by
`operations`. The value appears in `values` unchanged.

### Reserved names

A case cannot use a name that the harness or nbench uses itself. These are
the names of the counters (by default `instructions`, `cycles`,
`branch_misses`, `l1d_misses`, `l2_misses` and `dtlb_misses`) and the keys
`minor_faults`, `cpu_ns`, `rss_kb`, `peak_rss_kb`, `rss_mb`, `peak_rss_mb`,
`ns_per_op`, `iterations`, `operations`, `threads`, `off_cpu`, `error`,
`context`, `subcases`, `repeated`, `suite`, `case`, `variant` and
`repetition`. A name given to `s.add` also cannot be given to `s.counter`.
A case that breaks either rule fails with an error that names the key:

```
{"case":"bad","error":"the case's metric \"cycles\" is a key nbench reports itself"}
```

### Failing a case

`s.fail(message)` fails the case. Return from the case function after
calling it. The message must live as long as the program, such as a
literal. `s.failed()` returns whether the case has failed.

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
{"protocol":3}
{"case":"sum/1048576","error":"size is larger than the buffer"}
```

The program then exits with status 1.

## Pausing

`s.pause()` and `s.resume()` exclude part of an iteration from the time and
the counters. Use them for work that the measured part consumes, such as
creating the objects that the iteration destroys:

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

The time of a case that pauses is the time it ran unpaused. The run limits
still apply: `--min-time-ns` counts only unpaused time, and `--max-wall-ns`
counts all of it.

Pausing is expensive. Each pause and resume reads the counters, the thread's
CPU time and its page faults through system calls, which takes a few
microseconds of wall time that is not measured. The counters also count the
two clock reads of each pause and resume pair, which is about 200
instructions. Pause once for a batch of operations, as in the example above,
not once for each operation.

## Hardware counters

On Linux, each thread of a case counts hardware events through
`perf_event_open` while it runs its loop. By default, it counts six events in
user mode: `instructions`, `cycles`, `branch_misses`, `l1d_misses`,
`l2_misses` and `dtlb_misses`. The harness also measures each thread's minor page faults
(`minor_faults`) and CPU time (`cpu_ns`). It adds the counts of all threads
together. After the case, it reads the resident memory of the process
(`rss_kb`) and its peak (`peak_rss_kb`).

The `--counter` option replaces the default counters. Give it once for each
counter. `--counter NAME` selects one of the defaults by name, and
`--counter NAME=EVENT` defines a counter for a perf event:

```
$ ./nbench_example --run hash --counter instructions --counter retired=4:0xc0 --counter kernel_cycles=0:0/k
{"protocol":3}
{"context":"example","value":"minimal"}
{"case":"hash","threads":1,"iterations":77150620,"operations":77150620,"ns":100000110,"per_op":{"instructions":1080114218,"retired":1080114218,"minor_faults":0,"cpu_ns":100008189},"values":{"rss_kb":1588,"peak_rss_kb":1588},"uncounted":{"kernel_cycles":"Permission denied"}}
```

`EVENT` has the form `TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]`. The numbers
are the fields of `perf_event_attr` with the same names, in decimal or in hex
with `0x`. `MODES` is any of `u` (user), `k` (kernel) and `h` (hypervisor),
and is `u` by default. A name given twice counts the sum of its events, which
is how you count one event on each core type of a hybrid CPU. A name consists
of `a-z`, `0-9` and `_`, is at most 63 characters long and cannot be a
[reserved name](#reserved-names). There can be at most 16 events.
`--no-counters` turns counting off and cannot be combined with `--counter`.

In practice, you rarely give `--counter` yourself. nbench passes it when the
configuration asks for other counters. See [Configuration](configuration.md).

The harness opens all events as one group, so that they count the same
instructions. If the hardware cannot schedule the whole group, the harness
moves events out of it one at a time and counts them on their own. The kernel
then shares the hardware counters among them and the harness scales their
counts. A result line lists such counters under `scaled`, with the share of
the time they were counted. A counter that could not be counted at all is
missing from `per_op` and listed under `uncounted` with the reason, as
`kernel_cycles` is in the example above.

Each thread holds one file descriptor for each event, so a case with many
threads may need a higher `ulimit -n`.

On Windows, the only counter is `cycles`. See
[Building nbench](building.md#windows) for what it counts there. A build with
`NBENCH_PERF=OFF` counts nothing on Linux and lists every counter as
uncounted.

## Cases that start their own threads

The harness counts only the threads it starts itself. A case that starts its
own threads, instead of using `nbench::threads`, has to count them. Each of
its threads creates an `nbench::Counters`, which counts the calling thread.
The case adds the counts to its result with `s.add_counts(counts, faults)`.
The second argument is the thread's minor faults, or a negative number if
they are not known. The case can also measure its own time and report it with
`s.set_ns(ns)`, which replaces the time of the loop. This is shortened from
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

The thread count is an argument named `threads`, so the cases are named
`own/threads:2` and `own/threads:4`. nbench reads the count from the name and
places the process on enough cores, as it does for `nbench::threads`.

`nbench::platform::Thread`, `now_ns` and `minor_faults` come from
[cpp/include/nbench/platform.hpp](../cpp/include/nbench/platform.hpp). A case
can also use `std::thread` or any other thread library.

When a case calls `s.set_ns` from several threads, the run's time is the
longest time that any thread set.

## Latency histograms

The time per operation is an average. To measure the distribution of single
calls, time each call with `nbench::ticks()` and add it to an
`nbench::Histogram`:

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
counter on Arm. On other architectures it returns the clock in nanoseconds.
`nbench::ticks_per_ns()` measures the rate of the tick counter once, over
20 ms.

`report(s, "mix", rate)` reports the sub-case `latency/mix` with the values
`p50_ns`, `p99_ns`, `p999_ns`, `p9999_ns` and `max_ns`:

```
$ ./nbench_example --run latency
{"protocol":3}
{"context":"example","value":"minimal"}
{"case":"latency","threads":1,"iterations":200000,"operations":200000,"ns":8221867,"per_op":{"instructions":7998466,"cycles":20628649,"branch_misses":48802,"l1d_misses":142,"l2_misses":285,"dtlb_misses":13,"minor_faults":0,"cpu_ns":4005727},"values":{"rss_kb":1664,"peak_rss_kb":1664}}
{"case":"latency/mix","parent":"latency","values":{"p50_ns":10.0002553320351,"p99_ns":10.0002553320351,"p999_ns":10.0002553320351,"p9999_ns":66.7458902393968,"max_ns":4334020.65860601}}
```

A histogram has eight buckets for each power of two, so a percentile is
within 12.5% of the true value. The maximum is exact. A histogram takes
4 KiB and does not allocate. `h.quantile(q)`, `h.maximum()` and
`h.samples()` return a quantile in ticks, the maximum and the number of
samples.

## Context

A program can report facts about itself before any case runs, such as which
allocator or library build it uses. `NBENCH_CONTEXT` registers a hook that
reports them with `c.put(key, value)`:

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

With `--run` and `--json`, each value becomes a `context` line after the
protocol line. In a table, the values are printed on standard error as
`key: value`:

```
$ ALLOCATOR=glibc ./context --run hash
{"protocol":3}
{"context":"allocator","value":"glibc"}
{"case":"hash","threads":1,"iterations":78883189,"operations":78883189,"ns":100000237,"per_op":{"instructions":1104370289,"cycles":552404248,"branch_misses":668,"l1d_misses":492,"l2_misses":584,"dtlb_misses":98,"minor_faults":0,"cpu_ns":100012458},"values":{"rss_kb":3848,"peak_rss_kb":3848}}
$ ALLOCATOR=glibc ./context
allocator: glibc
hash                                                    1.27 ns/op      7.00 cycles     14.00 instr      78978666 it
```

nbench stores the context with the results. A variant's `verify` function
can check it, for example to make sure that a preloaded library replaced
`malloc`. See [Configuration](configuration.md).

The hooks also run for `--list`, with their output suppressed. A hook that
returns false stops the program with exit status 1 before it lists or runs
any case. The harness prints nothing in that case, so the hook should say
why:

```
$ ./context --list
ALLOCATOR is not set
```

This lets a program refuse to run in an environment where its results would
be wrong. Because `--list` fails too, nbench skips the suite under that
variant. The reason it records includes the last line that the program
printed on standard error.

## The program's command line

| Option | Description |
|---|---|
| `--list` | Prints the name of every case, one per line. It prints nothing else on standard output. |
| `--run NAME` | Runs the case with this exact name and prints its results as JSON lines. |
| `--filter TEXT` | Without `--run`, runs every case whose name contains `TEXT`. Without `--filter`, every case runs. |
| `--json` | Without `--run`, prints the results as JSON lines instead of a table. |
| `--min-time-ns N` | Stops calibrating once the case has run for `N` ns unpaused. The default is 100 ms. |
| `--max-wall-ns N` | Stops calibrating once the case has run for `N` ns of wall time, paused or not. By default there is no limit. |
| `--min-iterations N` | Stops calibrating once the case has run `N` iterations. |
| `--stable-ppm N` | Stops calibrating once two consecutive spans agree on the time per iteration within `N` parts per million. |
| `--iterations N` | Runs exactly `N` iterations without calibration. The four options above then have no effect. |
| `--repetitions N` | Runs each selected case `N` times in this process, one after another. |
| `--no-counters` | Counts no hardware events. |
| `--counter NAME[=EVENT]` | Counts this counter instead of the defaults. See [Hardware counters](#hardware-counters). |
| `--cpus LIST` | Pins the process to these CPUs before any case runs, for example `0-3,8`. |

`--list` always lists every case, and `--run` ignores `--filter`.

A case calibrates until the first of the limits is reached. When nbench runs
the program, it sets these options from the run limits of the suite. See
[Running](running.md) for those limits.

The program exits with status 0 when every selected case ran, and 1 when a
case failed or no case matched. The program prints the usage on standard
error and exits with status 2 when it gets an unknown option, a missing or
invalid value or a `--counter` that it cannot count:

```
$ ./nbench_example --bogus
nbench: cannot take --bogus (protocol 3)
usage: [--list] [--run NAME] [--filter TEXT] [--json]
       [--min-time-ns N] [--max-wall-ns N] [--min-iterations N]
       [--stable-ppm N] [--iterations N]
       [--repetitions N] [--no-counters] [--cpus LIST]
       [--counter NAME[=TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]]]...
```

When `--cpus` cannot be applied, the program prints the reason on standard
error and exits with status 1. With `--run`, it also prints the protocol
line and an error line for the case. On Windows, the CPUs must be in one
processor group. nbench passes `--cpus` to programs that `taskset` cannot
reach, such as a Windows program run from WSL.

## How calibration works

A single-threaded case calibrates inside its loop, in one attempt. The
harness reads the clock after the first iteration and then at points that
are at most twice as many iterations apart as it has run so far. When the
time per iteration so far predicts that the minimum time will be reached
sooner, it checks sooner. It stops at the first check where a limit is met.
No iterations are discarded: the reported iterations include those that
calibrated the case. The loop runs the same instructions per iteration
whether the case calibrates or runs a fixed number of iterations.
Calibration adds only the clock reads at its checks.

With `--stable-ppm`, the harness compares the time per iteration of
consecutive spans between checks. Each span is at least a millisecond long,
or a quarter of the minimum time if that is shorter.

A case with several threads cannot stop all threads at the same point, so it
runs whole attempts instead. Each attempt runs a fixed number of iterations
on every thread, up to ten times more than the previous one. The harness
reports the first attempt that meets a limit. If the next attempt would not
fit in the remaining wall time, it reports the last attempt instead. With
`--stable-ppm`, it compares consecutive attempts.

Neither form runs far past `--max-wall-ns`, because the next check or
attempt is sized from the time per iteration measured so far.

The time of a case is wall time from the moment the first thread starts its
loop to the moment the last thread finishes it, or the longest time that a
thread set with `s.set_ns`.

## Using the counters without the harness

[cpp/include/nbench/counters.hpp](../cpp/include/nbench/counters.hpp) can be
used on its own by a program that measures its own operations. It provides
`nbench::Counters`, which counts the calling thread, and `nbench::Line`,
which writes one JSON object per line:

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

`start` and `stop` can be called many times. `stop` returns the counts of all
intervals so far. A counter that was not counted has the value -1, and
`Counters::why(counts.error[k])` describes the reason. `Counters::size()` and
`Counters::name(k)` list the counters. `Counters::configure(specs, count)`
selects other counters, with the same syntax as `--counter`, before any
`Counters` object is created.

`Line` has `str`, `num` and `real` for fields, and `open` and `close` for
nested objects. It writes the line to standard output with `emit`.

nbench can read such output with a `Command` suite and a `regex` parser, as
[examples/overhead/nbench_conf.py](../examples/overhead/nbench_conf.py)
does.

## The output protocol

nbench reads the output of `--run` through the nbench protocol, version 3.
A program that does not use the harness can implement the protocol itself
and run as a `Native` suite. The comment at the top of
[cpp/include/nbench/bench.hpp](../cpp/include/nbench/bench.hpp) is its
specification.

The program must answer `--list` and `--run NAME` with the run options from
[the command line](#the-programs-command-line), and exit with status 2 for an
option it does not take. `--run` prints JSON objects, one per line, on
standard output:

```
$ ./nbench_example --run latency --repetitions 2
{"protocol":3}
{"context":"example","value":"minimal"}
{"case":"latency","repetition":0,"threads":1,"iterations":200000,"operations":200000,"ns":3836937,"per_op":{"instructions":7840671,"cycles":20280098,"branch_misses":49249,"l1d_misses":45,"l2_misses":222,"dtlb_misses":10,"minor_faults":0,"cpu_ns":3848027},"values":{"rss_kb":1852,"peak_rss_kb":1916}}
{"case":"latency/mix","parent":"latency","repetition":0,"values":{"p50_ns":10.0002656104589,"p99_ns":20.2330955374401,"p999_ns":20.2330955374401,"p9999_ns":20.2330955374401,"max_ns":38675.9109662915}}
{"case":"latency","repetition":1,"threads":1,"iterations":200000,"operations":200000,"ns":3674078,"per_op":{"instructions":7780032,"cycles":20361636,"branch_misses":54726,"l1d_misses":39,"l2_misses":40,"dtlb_misses":0,"minor_faults":0,"cpu_ns":3680868},"values":{"rss_kb":1916,"peak_rss_kb":1916}}
{"case":"latency/mix","parent":"latency","repetition":1,"values":{"p50_ns":10.0002656104589,"p99_ns":10.0002656104589,"p999_ns":10.0002656104589,"p9999_ns":10.0002656104589,"max_ns":23870.6340121654}}
$ ./nbench_example --run nope
{"protocol":3}
{"context":"example","value":"minimal"}
{"case":"nope","error":"no such case"}
```

The lines are:

- `{"protocol": 3}` comes first and gives the protocol version.
- `{"context": KEY, "value": TEXT}` reports a context value. These lines come
  before any result.
- `{"case": NAME, ...}` with `threads`, `iterations`, `operations`, `ns`,
  `per_op` and `values` is a result.
- `{"case": NAME/SUB, "parent": NAME, "values": {...}}` is a sub-case. It
  follows the result of its case.
- `{"case": NAME, "error": TEXT}` reports that the case failed or does not
  exist.

The fields of a result are:

| Field | Description |
|---|---|
| `threads` | The number of threads the harness ran. |
| `iterations` | The most iterations that any thread ran. |
| `operations` | The operations of all threads. |
| `ns` | The wall time of the run, in nanoseconds. |
| `per_op` | Totals that nbench divides by `operations`. These are the counters, `minor_faults`, `cpu_ns` and the case's own counts. |
| `values` | Values that nbench stores unchanged. These are `rss_kb`, `peak_rss_kb` and the case's own values. |
| `repetition` | The repetition, starting at 0. It is present only with `--repetitions` greater than 1, on results, sub-cases and errors. |
| `uncounted` | The counters that were not counted, each with the reason. |
| `scaled` | The counters that were counted only part of the time, each with that share of the time. |

nbench converts `rss_kb` and `peak_rss_kb` into `rss_mb` and `peak_rss_mb`.
It reports the `uncounted` and `scaled` counters as warnings of the run.
Integers are written as integers. Other numbers have up to 15 significant
digits, and a value that is not a number is written as `null`.

nbench reads version 3 only. When a program reports another version, or no
version at all, nbench fails its runs with an error that says so. When a
program rejects an option that nbench passes, the error suggests rebuilding
the program with the current header.
