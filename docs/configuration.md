# Configuration

nbench reads what to measure from a Python file named `nbench_conf.py`. This
page explains that file: the suites of cases it defines, the variants it
compares, the hardware counters it counts and the metrics it reports. For
the command line that runs it, see [Running benchmarks](running.md).

## A complete example

[examples/minimal/nbench_conf.py](../examples/minimal/nbench_conf.py)
measures the program
[examples/minimal/bench.cpp](../examples/minimal/bench.cpp), which is
written with the nbench harness (see
[Writing benchmarks](writing-benchmarks.md)). Without its comments, the
config reads:

```python
from nbench import Config, Metric, Native, cmake

config = Config(
    name="minimal",
    build=[cmake(targets=["nbench_example"])],
    suites=[
        Native(
            "work",
            "{build}/nbench_example",
            title="Work",
            include="^(hash|sum|parallel|own)",
            params=r"^(?P<workload>[a-z]+)(?:/(?P<words>\d+))?",
            quick=["hash", "sum/4096", "parallel/threads:2"],
            metrics=[
                Metric(
                    "words_read", "Words read", "per op", better=None, section="cache"
                )
            ],
        ),
        Native(
            "latency",
            "{build}/nbench_example",
            title="Latency",
            include="^latency$",
            min_time="0.5s",
            primary="p99_ns",
        ),
    ],
)
```

The file must define a variable named `config` that holds a `Config`. Line
by line:

- `from nbench import ...` imports the classes the config uses. They are
  all exported by the `nbench` package.
- `name="minimal"` is the title of the reports. Without it, nbench uses the
  name of the project's root directory.
- `build=[cmake(targets=["nbench_example"])]` says how to build the project
  when a variant asks for a build, as `-v new=git:main` or `-v new=cmake:`
  do. Here it builds the target `nbench_example` with CMake. See
  [Variants](#variants).
- `suites=[...]` lists the suites. The example has two, and both run the
  same program.
- `Native("work", "{build}/nbench_example", ...)` defines a suite named
  `work` whose cases come from a program built with the nbench harness.
  `{build}` is replaced with the variant's build directory.
- `title="Work"` is the suite's name in the reports.
- `include="^(hash|sum|parallel|own)"` takes only the cases whose names
  match this regular expression. The program also has a case named
  `latency`, which belongs to the second suite.
- `params=...` reads the parameters of a case from its name. For `sum/4096`,
  the named groups give `workload=sum` and `words=4096`. Name parts of the
  form `NAME:VALUE`, such as `threads:2`, are parameters too.
- `quick=[...]` lists the cases that `nbench run --quick` runs.
- `metrics=[Metric("words_read", ...)]` describes a metric that the program
  reports and nbench does not know: its label, its unit, that neither a
  higher nor a lower value is better and the report section it belongs to.
- `Native("latency", ...)` defines a second suite over the same program.
  `include="^latency$"` takes the single case `latency`.
- `min_time="0.5s"` makes each run of the case last at least half a second.
- `primary="p99_ns"` makes the 99th percentile the metric that ranks
  variants and repetitions. The default for a native suite is `ns_per_op`,
  the time per operation.

With two builds of the program in `build/a` and `build/b`, `nbench list`
shows the cases each suite takes. The word in brackets is where each case
runs, as described in [Running benchmarks](running.md):

```
$ nbench list -v a=build/a -v b=build/b
work (native, 9 cases, primary ns_per_op): a, b
  hash [core]
  sum/64 [core]
  sum/4096 [core]
  sum/65536 [core]
  parallel/threads:1 [core]
  parallel/threads:2 [group]
  parallel/threads:4 [group]
  own/threads:2 [group]
  own/threads:4 [group]
latency (native, 1 cases, primary p99_ns): a, b
  latency [core]
```

## Where nbench finds the config

nbench looks for the config in the working directory and then in each
directory above it. In each directory, it tries these names in order:

- `nbench_conf.py`
- `benchmarks/nbench_conf.py`
- `benchmark/nbench_conf.py`
- `bench/nbench_conf.py`

The search stops at the root of the Git repository. To use another file,
pass it with `-C` or `--config`:

```
$ nbench run -C examples/minimal/nbench_conf.py -v a=build/a -v b=build/b
```

The project root is the root of the Git repository that contains the
config, or the config's directory outside a repository. `Config(root=...)`
sets it explicitly, relative to the config file. Paths in the config, such
as the reports directory, are relative to the project root.

The config is ordinary Python. nbench adds the config's directory and the
project root to `sys.path`, so the config can import the project's own
Python modules, for example to define its own parsers or checks.

## Suites, cases and metrics

A *suite* is a set of cases that are measured the same way. It says where
the cases come from, how to run one and how to read its output. In the
example, both suites list their cases with `nbench_example --list`.

A *case* is one measured thing. Its name encodes its parameters: the case
`sum/4096` sums a block of 4096 words, and `parallel/threads:2` runs the
`parallel` workload on two threads. A case can report sub-cases. The
`latency` case reports `latency/mix`, which holds the percentiles of single
calls and is a case of its own in the results.

A *metric* is one quantity measured for a case, such as `ns_per_op` or
`instructions`. A metric has a unit, a direction (whether lower or higher is
better) and an expected noise. See [Metrics](#metrics).

An *operation* is the unit that per-operation metrics are divided by. For
`sum/4096`, one operation is one word summed, so `ns_per_op` is the time per
word. The suite option `operation` names the unit in the reports, for
example `operation="element"`.

What tells two measurements apart belongs in the case name, not in the
metric key. An operation, a compiler phase or a call site is a case. If
most metric keys of a suite appear in only a few of its cases, nbench warns
that the keys look like cases.

## Variants

A *variant* is one build or setup that a run compares, such as two builds
of the same program or two allocators. Each case runs under each variant.
One variant is the *reference*, which the others are compared with. By
default, it is the first variant. `Config(reference=NAME)` or
`nbench run --reference NAME` choose another one.

### Variants on the command line

`-v NAME=VALUE` adds a variant. Without a variant factory in the config,
`VALUE` is available to commands as `{build}` and as `{value}`. If `VALUE`
is a file, the report records its hash. In the example, `{build}` is the
build directory:

```
$ nbench run -v a=build/a -v b=build/b
```

Two forms of `VALUE` make nbench build the variant itself, with the steps
in `Config(build=...)`:

- `git:REF` builds a Git commit. nbench extracts the commit's tree into its
  cache with `git archive` and leaves the working tree alone. It then runs
  the build steps in the extracted tree. The variant's commands get the
  build directory as `{build}`, or the tree as `{tree}` when the config has
  no build steps. Submodules, also nested ones, are extracted at the commits
  the tree pins. nbench takes them from the local checkout and does not
  fetch. If a pinned commit is missing, the variant fails and the error
  names the submodule and the commit to fetch.
- `cmake:OPTIONS` builds the project root with the config's `cmake` steps
  and the given configure options added. Without a `cmake` step in the
  config, it uses `cmake()` with default settings. `-v new=cmake:` builds
  the working tree as it is, uncommitted changes included.

```
$ nbench run -v base=git:main -v new=cmake:
$ nbench run -v O2=cmake:-DCMAKE_CXX_FLAGS=-O2 -v O3=cmake:-DCMAKE_CXX_FLAGS=-O3
```

A `git:REF` variant gets the dimension `ref`, and a `cmake:OPTIONS` variant
gets the dimension `options`. The [explorer](explorer.md) uses dimensions
to compare and trend results.

Without `-v`, nbench calls `Config(default_variants=...)` if the config has
it. The function takes the run (its `quick` attribute tells whether the run
is quick) and returns a list of `Variant` objects or `(name, value)` pairs.

### Build steps

`cmake()` configures and builds a CMake project. It returns `{build}`, the
build directory.

| Parameter | Default | Description |
|---|---|---|
| `source` | `None` | The source tree, as a template. By default, it is the extracted tree of a `git:REF` variant, or else the project root. |
| `options` | `()` | Configure arguments, such as `-DNAME=VALUE`. |
| `preset` | `None` | A configure preset, run in the source tree. |
| `build_dir` | `None` | Where the preset builds, relative to the source. It is required with `preset`. |
| `targets` | `()` | The targets to build. An empty list builds everything. |
| `build_type` | `"Release"` | The value of `CMAKE_BUILD_TYPE`. |

Without a preset, the build directory is in nbench's cache, one for each
source tree, commit, set of options and build type. It is kept between
runs, so a later run builds incrementally. nbench uses Ninja when it is
installed.

`worktree(ref)` extracts a commit as `git:REF` does and returns `{tree}`
and `{commit}`, the commit's short hash. Use it in a variant's `prepare`
steps.

### Variant factories

To give `VALUE` another meaning, set `Config(variant=...)` to a function
that takes the name and the value and returns a `Variant`. This config
preloads an allocator:

```python
from nbench import Config, Native, Variant


def variant(name, value):
    # -v NAME=PATH preloads the library at PATH; -v NAME= preloads nothing.
    return Variant(name, env={"LD_PRELOAD": value or None}, artifact=value or None)


config = Config(
    variant=variant,
    suites=[Native("alloc", "build/bench_alloc")],
)
```

```
$ nbench run -v system= -v jemalloc=/usr/lib/x86_64-linux-gnu/libjemalloc.so.2
```

For a `git:REF` or `cmake:OPTIONS` variant, the factory receives the
template `{build}` (or `{tree}`) as the value, which nbench replaces once
the build exists.

`Variant` takes these parameters:

| Parameter | Default | Description |
|---|---|---|
| `name` | | The variant's name in reports and in `--reference`. |
| `env` | `{}` | Environment variables for the variant's commands. A value of `None` unsets the variable. Values are templates. |
| `artifact` | `None` | A file that identifies the variant. The report records its SHA-256 hash and the package it belongs to. |
| `prepare` | `()` | Steps that run once before the run, such as `worktree(ref)` or `cmake(...)`. Each returns substitutions. |
| `verify` | `None` | A function `verify(context)` or `verify(context, variant)` that checks what the program reported about itself. It returns `None` or `True` when the check passes, or else an error message. |
| `parse` | `None` | A parser for this variant's runs, or a dictionary of parsers by suite name. See [Parsers](#parsers-and-collectors). |
| `resources` | `()` | Names of resources, such as `{"gpu"}`. Two runs that name the same resource never run at the same time. |
| `requires` | `None` | A shell command that must succeed, or a function that must return true. Otherwise the variant is skipped. |
| `dims` | `{}` | Dimensions that describe the variant, such as `{"allocator": "jemalloc"}`. |
| `**subst` | | Any other keyword argument is a substitution: `Variant("old", run="build/old/run")` defines `{run}`. |

`verify` receives the context lines that the program printed. A harness
program prints them with `NBENCH_CONTEXT`. For example, a variant can check
that the allocator the program reports is the one it preloaded. A failed
check fails the run.

### Substitutions

Commands, binaries, environment values and `requires` are templates. nbench
replaces these names in braces:

| Name | Value |
|---|---|
| `{root}` | The project root. |
| `{out}` | The run's report directory. |
| `{python}` | The Python interpreter that runs nbench. |
| `{variant}` | The variant's name. |
| `{value}`, `{build}` | The `VALUE` of `-v NAME=VALUE` when the config has no variant factory. |
| `{build}` | The build directory made by `cmake()`. |
| `{tree}`, `{commit}` | The tree and the short commit hash made by `worktree()` or `git:REF`. |
| `{KEY}` | Each key of `Config(subst=...)`, of `Variant(**subst)`, of `Config(matrix=...)` and of a `Command` suite's `values`. |
| `{NAME}` | The path of each fixture in `Config(fixtures=...)`. |

`Config(fixtures={"words": write_words})` defines an input file. When a
command of the run contains `{words}`, nbench calls `write_words(path)`
once per run to write the file before the first case runs.

Braces that do not hold a known name stay as they are, so a command such as
`awk '{print $1}'` works unchanged.

### Parsers per variant

A variant whose program prints different output can bring its own parser.
`Variant(parse=parser)` replaces the parser of every suite that has none of
its own. In practice, this applies to `Command` suites without `parse=`,
for example to read the statistics line of a runner. Suites whose programs
print a known protocol (`Native` and `GoogleBenchmark`) keep their parser.

`Variant(parse={"sim": parser})` replaces the parser of the suite `sim`
only, even if the suite has a parser of its own. The key `"*"` stands for
every suite that has no parser of its own.

### Matrix

`Config(matrix=...)` runs each variant once for each combination of values:

```python
config = Config(
    matrix={"compiler": ["g++", "clang++"]},
    build=[cmake(options=["-DCMAKE_CXX_COMPILER={compiler}"])],
    ...
)
```

With `-v base=git:main -v new=cmake:`, the run has four variants:
`base[g++]`, `base[clang++]`, `new[g++]` and `new[clang++]`. Each matrix key
is a substitution, here `{compiler}`, and also a dimension. Each variant is
compared with the reference of its own cell, so `new[clang++]` is compared
with `base[clang++]`.

## Suites

Each suite type finds its cases and runs them differently:

| Suite | Cases | How a case runs |
|---|---|---|
| `Native(name, binary)` | `binary --list` | `binary --run CASE`, read with the nbench protocol. |
| `GoogleBenchmark(name, binary)` | `binary --benchmark_list_tests` | `binary --benchmark_filter=^CASE$ --benchmark_format=json`. |
| `Command(name, run, values=...)` | One case per combination of `values`, or one per entry when `run` is a dictionary. | `sh -c` with the command, read by the suite's parser and collectors. |
| `Programs(name, {title: command})` | One case per program whose tools are installed. | The program alone on the machine, under `/usr/bin/time` and `perf stat`. |
| `Python(name, cases, measure)` | A list of names or a dictionary of names and parameters. It can also be a function `cases(variant)` that returns either. | `measure(case, variant)` inside the nbench process. |

`Native` and `GoogleBenchmark` take `args=[...]`, extra arguments for every
run of the program. A `Native` suite's `binary` can also be a function
`binary(variant)` that returns the program's path. nbench calls it once per
variant before it lists the cases, so the function can build the program.

`Command` takes these parameters besides the common ones:

| Parameter | Default | Description |
|---|---|---|
| `run` | | The command, as a template. It can also be a dictionary of case names and commands. A command given as a tuple `(command, tool, ...)` is skipped when one of the tools is not installed. |
| `values` | `None` | A dictionary of names and lists of values. There is one case for each combination, and the values are substitutions in `run`. A list of dictionaries gives one case per dictionary instead. |
| `quick_values` | `None` | The values for `--quick` runs. |
| `case` | `None` | The case name, as a template of the values. By default, the values are joined with `/`. |
| `threads` | `1` | The number of threads a case runs, as a number or a template such as `"{t}"`. |
| `discard_output` | `False` | Sends standard output to `/dev/null`. Use it when metrics come from standard error or from collectors. |

The primary metric of a `Command` suite is `wall_s`, which comes from the
`usage()` collector. Add `collectors=[usage()]` or set `primary=`.

`Programs` is a `Command` suite for whole programs. Each program runs alone
on the machine, its output is discarded, `usage()` measures it and perf
counts its hardware counters.

`Python` calls `measure(case, variant)`, which returns a dictionary of
metrics. Nested dictionaries are flattened, with keys joined by `/`. A key
`"error"` fails the case. A result of the form
`{"cases": {name: metrics}}` reports several cases from one call.
`variant.values` holds the variant's substitutions. `jobs=N` runs up to `N`
measurements at a time in threads. Python suites run after all other
suites, and their repetitions default to 1.

Several suites can share one program. Each takes its own cases with
`include`, as in the example.

### Common suite options

Every suite type takes these keyword arguments:

| Option | Default | Description |
|---|---|---|
| `title` | the name | The suite's name in reports. |
| `description` | `""` | A description shown in reports. |
| `include` | `None` | A regular expression. The suite takes only the program's cases whose names match it. |
| `params` | `None` | Reads a case's parameters from its name: a regular expression with named groups, or a function `params(name)` that returns a dictionary. Name parts of the form `NAME:VALUE` are parameters too. |
| `operation` | `None` | What one operation is, such as `"element"`. Reports use it in units, as in "ns per element". |
| `metrics` | `()` | `Metric` definitions for this suite. They take precedence over the config's. |
| `primary` | `"ns_per_op"` | The metric that ranks variants and repetitions. It is `wall_s` for `Command` and `Programs` and none for `Python`. |
| `aggregate` | `"best-run"` | How repetitions become one result. `"best-run"` takes every metric from the repetition with the best primary metric. `"best-each"` takes the best value of each metric on its own. |
| `repetitions` | `None` | The number of repetitions for this suite. It replaces the config's, and `-r` replaces it. |
| `quick` | `None` | The cases of a `--quick` run: `None` for every case, `False` for none, a list of names or a regular expression. |
| `group` | first name part | A function that returns the group of a case, which reports show the case under. |
| `alone` | `None` | A regular expression of cases that run alone on the machine. |
| `placement` | `None` | `"core"`, `"group"` or `"alone"` for every case. By default, it follows the case's threads. |
| `variants` | `None` | The variants that run this suite: a list of names, or a function that takes a variant and returns true. |
| `requires` | `None` | A shell command that must succeed, or a function that must return true. Otherwise the suite is skipped. |
| `agree` | `()` | Metric keys on which every run of a case must agree across variants, such as a hash of the output. A disagreement is reported as a failure. |
| `derive` | `None` | A dictionary of new metric keys and expressions over each run's metrics. See [Derived metrics](#derived-metrics). |
| `counters` | the config's | A `Counters` object, or `None` for no counters. See [Counters](#counters). |
| `collectors` | `()` | Collectors that wrap each run, such as `usage()`. |
| `parse` | `None` | A parser that replaces the suite type's own. |
| `env` | `{}` | Environment variables for every run of the suite. |
| `exit_codes` | `(0,)` | The exit statuses of a successful run. `None` accepts any status, for a runner that passes on the status of the program it runs. |

These options control how long a case runs and what it may use. Each can be
a single value or a dictionary of regular expressions and values, which
applies the first value whose expression matches the case name.
[Running benchmarks](running.md) explains them, together with the
command-line options that replace them:

| Option | Description |
|---|---|
| `min_time` | The time a case runs at least, such as `"0.5s"`. A tuple `(full, quick)` gives separate times for full and quick runs. |
| `max_wall` | The wall time a case runs at most. |
| `min_iterations` | The iterations after which a case has run enough, regardless of time. |
| `stable` | A fraction, such as `"2%"`, that ends a case once its time per iteration is stable. |
| `iterations` | A fixed number of iterations, without calibration. |
| `in_process` | Runs all repetitions of a native case in one process. |
| `timeout` | The time after which a run is killed. |
| `memory` | The memory a run may use before it is killed. |

The same options on `Config` apply to every suite that does not set them.

## Parsers and collectors

A *parser* turns the output of one run into metrics. It is a function
`parse(stdout, stderr, returncode)` that returns a dictionary of numbers by
metric key. The dictionary can also hold:

- `"error"`, a message that fails the run;
- `"context"`, a dictionary of strings the program reported about itself,
  which `Variant(verify=...)` checks;
- `"warnings"`, a list of messages that the results show as warnings.

nbench provides these parsers:

- `native` reads the nbench protocol of harness programs.
- `gbench` reads Google Benchmark's JSON output. The time per operation
  comes from `items_per_second` when the benchmark sets it, or else from the
  real time per iteration.
- `regex(pattern, keys=None, stream="stdout", scale=None)` searches the
  output for `pattern` and takes its groups as metrics. `keys` names the
  groups in order. Without `keys`, the named groups of the pattern are used.
  `stream` is `"stdout"`, `"stderr"` or `"both"`. `scale` multiplies values,
  as in `{"rss_kb": 1 / 1024}`. The run fails if the pattern does not
  match.

```python
Command(
    "compile",
    "g++ -O2 -c {root}/big.cpp -o /dev/null -ftime-report",
    parse=regex(r"TOTAL\s*:\s*([\d.]+)", ["compile_s"], stream="stderr"),
)
```

A *collector* wraps each run of a program and adds metrics of the whole
process. `usage()` runs the program under `/usr/bin/time` and adds `wall_s`,
`user_s`, `sys_s`, `cpu_s`, `peak_mb`, `faults`, `major_faults` and
`switches`. A project can write its own collector as a subclass of
`nbench.collectors.Collector`.

## Counters

`Counters(events, source, limit)` sets the hardware counters of a suite. Set
it as `Config(counters=...)` for every suite or as a suite's `counters=`:

```python
Counters({"cycles": "cycles:u", "llc_misses": "LLC-load-misses:u"})
```

`events` maps metric keys to perf events, written as `perf stat -e` takes
them. Examples are `instructions:u`, `L1-dcache-load-misses:u`, the raw
event `r01c2:u`, the PMU event `cpu/event=0xc2,umask=0x01/u` and a vendor
event such as `ls_dmnd_fills_from_sys.dram_io_all:u`. The modifiers `u`, `k`
and `h` select user, kernel and hypervisor mode. For the harness, an event
without a modifier counts user mode only. Keys consist of `a-z`, `0-9` and
`_`, and can be at most 63 characters long. A key cannot be one that nbench
reports itself, such as `minor_faults`.

`source` selects what counts the events:

- `"harness"` means the program counts them itself, per operation. Only
  `Native` suites support it.
- `"perf"` means `perf stat` counts them around the process, per run. Any
  suite that starts a program supports it.

Without `source`, `Native` suites use the harness and `Programs` suites use
perf. Other suites count nothing unless `source` is given. Without
`events`, the source's defaults are counted: for the harness, its six
built-in counters (`instructions`, `cycles`, `branch_misses`, `l1d_misses`,
`l2_misses` and `dtlb_misses`); for perf, the first `limit` events of a
built-in list that the host supports.

A suite without `counters=` uses the config's setting, which defaults to
`Counters()`. `counters=None` turns counters off for a suite, and a native
program then runs with `--no-counters`. If a suite's own `counters=` names
a source that the suite cannot use, loading the config fails. If the
config's setting names such a source, the suite runs without counters. A
suite uses one source only, so a case's counts are either all per operation
or all per run.

For the harness, nbench translates each perf event into the numbers the
kernel expects, once per host. It asks perf (`perf stat -vv`) when perf is
installed and knows the event. Otherwise it translates generic hardware,
cache and software events by their perf names, raw `rNNNN` events and PMU
events, using the PMU's format files in sysfs. Vendor events need perf.
Events that cannot be translated produce a warning and are not counted.

`limit` (default 6) is the number of events counted at once. When a suite
asks for more, nbench runs each case once per group of `limit` events and
merges these *passes* into one run. The harness also counts at most 16
perf events in one pass. The merged run has every metric of the first pass
and the new metrics of the later passes. If a key listed in the suite's
`agree` differs between passes, the run fails, because the passes did not
do the same work. With `best-run`, all counts of a case come from the
passes of one repetition.

nbench warns about events the host does not support and about events that
perf counted only part of the time and scaled. Lower `limit` if the second
warning appears.

A counter key that has no metric definition is shown as an event count in
the cache section, per operation for the harness or per run for perf, with
`min_events=10`. A key counted by perf that has a definition keeps its
label and direction, and its unit becomes "per run".

## Metrics

`Metric` describes a metric key. Put definitions in `Config(metrics=...)`
for every suite, or in a suite's `metrics=` for that suite only:

```python
Metric("guest_instructions", "Guest instructions", "/op", better=None, noise=0)
```

A key has a meaning within its suite. For example, `instructions` is per
operation in a harness suite and per run in a perf suite. A key with `*` is
a pattern that defines a family of keys, such as `phase/*`.

| Field | Default | Description |
|---|---|---|
| `key` | | The metric's key, or a pattern with `*`. |
| `label` | the key | The name shown in reports. |
| `unit` | `""` | The unit of the recorded values, such as `"ns/op"`, `"MB"` or `"/op"`. |
| `better` | `"lower"` | `"lower"`, `"higher"` or `None`. A metric with `None` is informational: its changes have no verdict, and it never makes a gap. |
| `section` | `"other"` | The report section: `time`, `cpu`, `cache`, `memory`, `process`, `other` or `run`. |
| `noise` | `None` | The expected relative change between runs of the same program. `None` uses the threshold of the run, 3% by default. Use `0` for sizes and counts of a deterministic program. |
| `abs_tol` | `0.0` | An absolute change that is never significant, such as an instruction or two. |
| `min_events` | `None` | For an event count: a difference of fewer events over the whole run is never significant. |
| `explain` | `None` | The difference per operation at which the metric is listed as a reason for a gap. `None` never lists it. |

`min_events` handles counts that are small over a whole run. Three stray
page faults are a large relative change when a run has few faults, but
they are not a regression. For a count per operation (a unit ending in
`/op`), nbench converts the threshold with the case's number of operations.
For large counts, the relative `noise` takes over.

### Predefined metrics

nbench defines these keys:

| Key | Label | Unit | Section |
|---|---|---|---|
| `ns_per_op` | Time | ns/op | time |
| `wall_s` | Wall | s | time |
| `items_per_second` | Items per second | /s | time |
| `bytes_per_second` | Bytes per second | B/s | time |
| `p50_ns`, `p99_ns`, `p999_ns`, `p9999_ns`, `max_ns` | p50, p99, p99.9, p99.99, Maximum | ns | time |
| `timer_ns` | Timer's own cost | ns | time |
| `real_time`, `cpu_time` | Real time, CPU time | | time |
| `cycles`, `instructions` | Cycles, Instructions | /op | cpu |
| `ipc` | Instructions per cycle | | cpu |
| `branch_misses`, `l1d_misses`, `l2_misses`, `dtlb_misses` | Branch misses, L1d misses, L2 misses, dTLB misses | /op | cache |
| `dram_fills` | DRAM fills | | cache |
| `minor_faults` | Page faults | /op | memory |
| `rss_mb`, `peak_rss_mb`, `peak_mb` | RSS at end, Peak RSS | MB | memory |
| `cpu_ns` | CPU time | ns/op | process |
| `off_cpu` | Off CPU | share of wall time | process |
| `user_s`, `sys_s`, `cpu_s` | User, System, CPU | s | process |
| `faults`, `major_faults`, `switches` | Page faults, Major faults, Context switches | | process |
| `iterations`, `operations`, `threads`, `repetitions` | | | run |

Higher is better for `items_per_second`, `bytes_per_second` and `ipc`.
`timer_ns` and the keys of the `run` section are informational. Event counts
have `min_events=10`. The counts of cycles, instructions, misses and page
faults have an `explain` threshold. For each primary metric, nbench also
adds statistics of its repetitions, such as `ns_per_op_median` and
`ns_per_op_spread`.

### Overriding a definition

A definition of a key that is already defined changes only the fields it
gives:

```python
Metric("minor_faults", min_events=100)
```

This keeps the label, unit and section of `minor_faults`. If the new
definition has another unit, it drops `abs_tol` and `explain`, because
these are expressed in the old unit. A suite's definitions take precedence
over the config's, and the config's over the predefined ones.

### Renamed metrics

When a metric key changes, tell nbench the old and new names:

```python
Config(renamed={"faults": "minor_faults"})
```

nbench then reads every run, also the earlier ones, with the new key, so
trends continue across the rename. Each run records the renames. The renames
of the latest run apply to all runs, so readers without the config, such as
`nbench mcp`, see the same names.

### How values are displayed

A metric's recorded unit is the unit of its raw values. Reports scale values
to a readable unit:

- Bytes (`B`, `KiB` and up, or `kB` and up) scale up to `TiB` or `TB`.
- Times (`ns`, `us`, `ms` and `s`) scale between `ns` and `s`.
- `%`, `×` and `x` are never scaled.
- Any other unit counts things and scales with `k`, `M`, `G` and `T`. For
  example, `/op` can become `M/op`.

Text after the first `/` or space is kept, so `ns/op` scales to `µs/op`.
Values shown side by side share one scale: a table column, a chart, a
metric's row or the rows of one metric in a list. The scale puts the median
of the values between 1 and 1000 and shows the median with three significant
digits. A column therefore shows `1,206 MiB` next to `793 MiB`, not
`1.18 GiB`. The HTML report, the Markdown report and the terminal use the same
rules, defined in [python/nbench/scale.py](../python/nbench/scale.py). JSON
answers keep the raw values in the recorded unit.

## Derived metrics

nbench can compute metrics from other metrics, at two points.

### Per run

A suite's `derive` option adds metrics to each run, computed from the run's
own metrics:

```python
Command(
    "emulator",
    "{run} {root}/guest/loop.elf",
    derive={"cycles_per_guest_instruction": "cycles / guest_instructions"},
    ...
)
```

An expression can use numbers, metric keys, `+`, `-`, `*`, `/`, `**` and
parentheses. A key that is not a valid Python name is written as
`m["phase/parse"]`. If a key is missing or the expression divides by zero,
the run gets no value for the new key.

### From the results

`Config(derive=[...])` computes metrics from the aggregated results of a
run. Each item is a `Derive`, usually made by `steady_state` or
`difference`. A derivation reads one repetition per case: the repetition
with the best primary metric. It does so even when the suite uses
`aggregate="best-each"`, so that a combination of metrics, such as a
difference of two cases, does not mix repetitions. If not every repetition
has the primary metric, no repetition is the best, and nbench warns that
the derivation mixes repetitions.

#### Steady state

A program that starts, does some work and exits spends part of its run on
fixed costs, such as process startup. `steady_state(suite, base, per)`
removes them. For each case, it subtracts the metrics of a trivial base
case and divides by the difference in `per`.

This config measures how Python sums a range of numbers. The case `sum/0`
only starts Python, so it holds the fixed cost:

```python
from nbench import Command, Config, Counters, Metric, regex, steady_state, usage

config = Config(
    name="python",
    suites=[
        Command(
            "python",
            "python3 -c 'n = {n}; print(\"elements\", n); sum(range(n))'",
            values={"n": [0, 1000000, 4000000]},
            case="sum/{n}",
            parse=regex(r"^elements (\d+)", ["elements"]),
            counters=Counters(
                {"instructions": "instructions:u", "cycles": "cycles:u"}, source="perf"
            ),
            collectors=[usage()],
            metrics=[Metric("elements", "Elements", better=None, noise=0)],
        ),
    ],
    derive=[
        steady_state(
            "python",
            "sum/0",
            "elements",
            of={"instructions": "instructions_per_element", "cycles": "cycles_per_element"},
            derive={"steady_ipc": "instructions / cycles"},
            metrics=[
                Metric("steady_ipc", "Instructions per cycle, steady", better="higher", section="cpu")
            ],
        ),
    ],
)
```

After `nbench run -v py=python3`, the base case and the largest case look
like this:

```
$ nbench query case -s python -c sum/0
python/sum/0 in 20041454192b4438bc965c5ebb11664e (2026-12-17 22:30 5790131 ryzen)
  n=0
                                              py
  Wall ms                                     20
  Cycles M per run                          30.0
  Instructions M per run                    41.9
  Instructions per cycle                    1.39
  ...
$ nbench query case -s python -c sum/4000000
python/sum/4000000 in 20041454192b4438bc965c5ebb11664e (2026-12-17 22:30 5790131 ryzen)
  n=4000000
                                                     py
  Wall ms                                            50
  instructions / elements, steady                   167
  Cycles M per run                                  203
  Instructions M per run                            710
  Instructions per cycle                           3.49
  Instructions per cycle, steady                   3.85
  cycles / elements, steady                        43.3
  ...
  Elements M                                          4
```

Starting Python alone takes 41.9 million instructions. Summing four million
elements takes 710 million in total, so the sum itself takes
(710 - 41.9) million instructions for 4 million elements, or 167
instructions per element. Likewise, it takes (203 - 30.0) / 4 = 43.3 cycles
per element. The whole process runs at 3.49 instructions per cycle, but the
summing loop alone runs at 167 / 43.3 = 3.85. The startup code runs at
only 1.39 and pulls the average down.

`steady_state` takes these parameters:

| Parameter | Default | Description |
|---|---|---|
| `suite` | | The suite whose cases it reads. |
| `base` | | The case that holds the fixed cost. |
| `per` | | The metric key to divide by, such as a count of elements or guest instructions. Cases where `per` is not larger than in the base case are left out. |
| `of` | `("cycles",)` | The metrics to compute. A list of keys gives the new keys `KEY_per_PER`. A dictionary maps each key to the name of its result. |
| `derive` | `None` | A dictionary of new keys and expressions over the steady-state values. Each metric an expression names is the case's value minus the base's, divided by the difference in `per`. |
| `metrics` | `()` | `Metric` definitions of the keys it makes. |
| `name` | `"steady"` | The derivation's name. |
| `title` | `None` | The derivation's title in reports. |
| `into` | `True` | Adds the results to the suite's cases. With `False`, they form a suite of their own. |

Because each metric in a `derive` expression is a steady-state value, a
ratio of two metrics compares them after the fixed cost is removed, as
`steady_ipc` does above.

#### Differences between cases

`difference(suite, pairs, metrics)` makes a new suite whose cases are
differences between cases of `suite`. `pairs` maps a label to
`(later, earlier)` or to `(later, earlier, count)`. Each new case holds the
metrics of `later` minus those of `earlier`, divided by `count`:

```python
difference(
    "python",
    {"3M more": ("sum/4000000", "sum/1000000", 3000000)},
    ["instructions", "cycles"],
)
```

```
$ nbench query case -s costs -c "3M more"
costs/3M more in 734cbacb1e4f4fd2b5956e7709b208c3 (2026-12-17 22:30 5790131 ryzen)
                                      py
  Cycles /op                        44.3
  Instructions /op                   167
```

The new suite is named `costs` unless `name=` says otherwise. `title=`,
`primary=` and `params=`, a function that returns a case's parameters, are
optional. The suite's metrics use the config's definitions, so
`instructions` shows the predefined unit `/op`. In this example, an
operation is one element.

#### Your own derivations

`Derive(name, fn)` runs any function. `fn(results, variant)` receives the
variant's aggregated results as `results[suite][case][key]` and returns a
dictionary `{case: {key: value}}`. With `into=SUITE`, the values are added
to the cases of that suite. Without it, they form a suite named `name`.
`Derive` also takes `title`, `description`, `primary`, `metrics` and
`params`. `reads={suite: [keys]}` declares the inputs, so that nbench warns
when a variant's cases lack one of them.

## Config reference

`Config` takes only keyword arguments:

| Parameter | Default | Description |
|---|---|---|
| `name` | the root's name | The title of the reports. |
| `suites` | `()` | The suites. Suite names must be unique and cannot contain `/`. |
| `metrics` | `()` | `Metric` definitions for every suite. |
| `counters` | `Counters()` | The hardware counters of every suite that sets none. `None` counts none. |
| `variant` | `None` | A function `variant(name, value)` that returns the `Variant` for `-v NAME=VALUE`. |
| `default_variants` | `None` | A function `default_variants(run)` that returns the variants of a run without `-v`. |
| `reference` | `None` | The name of the reference variant. By default, it is the first variant. |
| `matrix` | `None` | A dictionary of keys and lists of values. Each variant runs once in each combination. |
| `build` | `None` | The steps that build a `git:REF` or `cmake:OPTIONS` variant. |
| `subst` | `None` | Substitutions available to every command. |
| `fixtures` | `None` | A dictionary of names and functions `write(path)` that write input files. |
| `derive` | `()` | Derivations computed from the aggregated results. |
| `reports` | `"build/nbench/reports"` | The reports directory, relative to the root. |
| `cache` | `"build/nbench/cache"` | The directory of extracted trees and builds, relative to the root. |
| `repetitions` | `2` | The repetitions of each case. |
| `quick_repetitions` | `3` | The repetitions of each case in a `--quick` run. |
| `min_time` | `"0.1s"` | The time each case runs at least. |
| `max_wall`, `min_iterations`, `stable`, `timeout`, `memory` | `None` | Run limits for every suite that sets none. See [Running benchmarks](running.md). |
| `threshold` | `0.03` | The relative difference past which a variant is behind (a gap) or a metric has changed, for metrics without their own `noise`. |
| `ab_metrics` | `("cycles", "instructions")` | The metrics that `nbench ab` prints next to the primary metric. |
| `machine` | `None` | The machine's name in results. By default, it is `NBENCH_MACHINE` or the host's short name. `--machine` replaces it. |
| `commit_url` | `None` | The web page of a commit, with `{commit}` for its hash. By default, it is derived from the `origin` remote. `""` turns commit links off. |
| `fail_metrics` | `None` | The metric keys or patterns whose regressions fail `--fail-on regression`. By default, every metric does. See [Comparing runs](comparing.md). |
| `renamed` | `None` | A dictionary of old and new metric keys. |
| `root` | `None` | The project root, relative to the config file. By default, it is the root of the Git repository. |
