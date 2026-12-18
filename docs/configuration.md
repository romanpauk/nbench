# Configuration

A benchmark configuration is a Python file named `nbench_conf.py`. It
defines the suites, the variants, the hardware counters and the metric
definitions of a project. The command line is described in
[Running benchmarks](running.md).

## A complete example

[examples/minimal/nbench_conf.py](../examples/minimal/nbench_conf.py)
configures the harness program
[examples/minimal/bench.cpp](../examples/minimal/bench.cpp) (see
[Writing benchmarks](writing-benchmarks.md)). Without comments, it reads:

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

The file must assign a `Config` to the module-level variable `config`. All
classes it uses are exported by the `nbench` package.

The two suites run the same program and partition its cases with `include`:
`work` takes the cases matching `^(hash|sum|parallel|own)`, and `latency`
takes the single case `latency`. `{build}` is the variant's build
directory: the `VALUE` of `-v a=build/a`, or the directory that
`cmake(targets=["nbench_example"])` produces for a variant that requests a
build (`-v new=git:main` or `-v new=cmake:`). For `sum/4096`, the named groups of `params` yield
`workload=sum` and `words=4096`; `threads:2` in `parallel/threads:2` is
parsed as a `NAME:VALUE` parameter. The `Metric` entry defines the key
`words_read`, which the program reports and nbench does not predefine, as
informational (`better=None`). The `latency` suite runs each case for at
least 0.5 s and ranks variants and repetitions by `p99_ns` instead of the
native default `ns_per_op`.

`nbench list` prints the cases of each suite. The bracketed word is the
placement of the case, described in [Running benchmarks](running.md):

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

nbench searches the working directory and then each parent directory, up to
the root of the Git repository. In each directory, it tries these paths in
order:

- `nbench_conf.py`
- `benchmarks/nbench_conf.py`
- `benchmark/nbench_conf.py`
- `bench/nbench_conf.py`

`-C` or `--config` specifies the file explicitly:

```
$ nbench run -C examples/minimal/nbench_conf.py -v a=build/a -v b=build/b
```

The project root is the root of the Git repository that contains the
config, or the config's directory outside a repository. `Config(root=...)`
overrides it with a path relative to the config file. Relative paths in the
config, such as the reports directory, are resolved against the project
root.

The config is executed as ordinary Python. nbench prepends the config's
directory and the project root to `sys.path`, so the config can import
modules of the project, such as custom parsers or checks.

## Suites, cases and metrics

A *suite* is a set of cases measured the same way. It defines how cases are
enumerated, how a case is run and how its output is parsed. Both suites of
the example enumerate their cases with `nbench_example --list`.

A *case* is one measured item of a suite. Its name encodes its parameters:
`sum/4096` sums a block of 4096 words, and `parallel/threads:2` runs the
`parallel` workload on two threads. A case can report sub-cases, which are
separate cases in the results. The `latency` case reports `latency/mix`,
which holds the percentiles of single calls.

A *metric* is a quantity measured for a case, such as `ns_per_op` or
`instructions`. Each metric has a unit, a better direction and an expected
noise. See [Metrics](#metrics).

An *operation* is the unit by which per-operation metrics are normalized.
For `sum/4096`, one operation is one word summed, so `ns_per_op` is the
time per word. The suite option `operation` names the unit in reports, as
in `operation="element"`.

Whatever distinguishes two measurements belongs in the case name, not in
the metric key: an operation, a compiler phase or a call site is a case.
nbench warns when most metric keys of a suite occur in only a few of its
cases, since such keys are likely cases.

## Variants

A *variant* is one build or setup under comparison, such as one of two
builds of a program or one of two allocators. Each case runs under each
variant. One variant is the *reference*, against which the others are
compared. The reference is the first variant unless
`Config(reference=NAME)` or `nbench run --reference NAME` selects another.

### Variants on the command line

`-v NAME=VALUE` adds a variant. Without a variant factory in the config,
`VALUE` is substituted for `{build}` and `{value}`. If `VALUE` names a file,
the report records its hash. In the example, `{build}` is the build
directory:

```
$ nbench run -v a=build/a -v b=build/b
```

Two forms of `VALUE` cause nbench to build the variant with the steps in
`Config(build=...)`:

- `git:REF` builds a Git commit. nbench extracts the commit's tree into its
  cache with `git archive`, leaving the working tree untouched, and runs the
  build steps in the extracted tree. The variant's commands receive the
  build directory as `{build}`, or the tree as `{tree}` when the config has
  no build steps. Submodules, including nested ones, are extracted at the
  commits the tree pins. They are taken from the local checkout and not
  fetched. If a pinned commit is missing, the variant fails with an error
  that names the submodule and the commit to fetch.
- `cmake:OPTIONS` builds the project root with the config's `cmake` steps
  and the given configure options appended. Without a `cmake` step in the
  config, `cmake()` with default settings is used. `-v new=cmake:` builds
  the working tree as is, including uncommitted changes.

```
$ nbench run -v base=git:main -v new=cmake:
$ nbench run -v O2=cmake:-DCMAKE_CXX_FLAGS=-O2 -v O3=cmake:-DCMAKE_CXX_FLAGS=-O3
```

A `git:REF` variant has the dimension `ref`, and a `cmake:OPTIONS` variant
has the dimension `options`. The [explorer](explorer.md) uses dimensions to
compare and trend results.

Without `-v`, nbench calls `Config(default_variants=...)` if it is set. The
function receives the run, whose `quick` attribute indicates a quick run,
and returns a list of `Variant` objects or `(name, value)` pairs.

### Build steps

`cmake()` configures and builds a CMake project and returns `{build}`, the
build directory.

| Parameter | Default | Description |
|---|---|---|
| `source` | `None` | The source tree, as a template. Defaults to the extracted tree of a `git:REF` variant, otherwise the project root. |
| `options` | `()` | Configure arguments, such as `-DNAME=VALUE`. |
| `preset` | `None` | A configure preset, run in the source tree. |
| `build_dir` | `None` | The preset's build directory, relative to the source. Required with `preset`. |
| `targets` | `()` | The targets to build. An empty list builds all targets. |
| `build_type` | `"Release"` | The value of `CMAKE_BUILD_TYPE`. |

Without a preset, the build directory is located in nbench's cache, keyed by
source tree, commit, options and build type. It persists between runs, so
subsequent builds are incremental. Ninja is used when installed.

`worktree(ref)` extracts a commit as `git:REF` does and returns `{tree}` and
`{commit}`, the commit's short hash. It is intended for a variant's
`prepare` steps.

### Variant factories

`Config(variant=...)` assigns another meaning to `VALUE`. It is a function
that receives the name and the value and returns a `Variant`. This config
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
template `{build}` (or `{tree}`) as the value, which nbench substitutes once
the build exists.

`Variant` takes these parameters:

| Parameter | Default | Description |
|---|---|---|
| `name` | | The variant's name in reports and in `--reference`. |
| `env` | `{}` | Environment variables for the variant's commands. A value of `None` unsets the variable. Values are templates. |
| `artifact` | `None` | A file that identifies the variant. The report records its SHA-256 hash and the package that owns it. |
| `prepare` | `()` | Steps that run once before the run, such as `worktree(ref)` or `cmake(...)`. Each returns substitutions. |
| `verify` | `None` | A function `verify(context)` or `verify(context, variant)` that checks what the program reported about itself. It returns `None` or `True` on success, otherwise an error message. |
| `parse` | `None` | A parser for this variant's runs, or a dictionary of parsers by suite name. See [Parsers](#parsers-and-collectors). |
| `resources` | `()` | Resource names, such as `{"gpu"}`. Runs that name the same resource never run concurrently. |
| `requires` | `None` | A shell command that must succeed, or a function that must return true. Otherwise the variant is skipped. |
| `dims` | `{}` | Dimensions that describe the variant, such as `{"allocator": "jemalloc"}`. |
| `**subst` | | Any other keyword argument is a substitution: `Variant("old", run="build/old/run")` defines `{run}`. |

`verify` receives the context lines the program printed, which a harness
program emits with `NBENCH_CONTEXT`. A variant can thus check that the
allocator the program reports is the one it preloaded. A failed check fails
the run.

### Substitutions

Commands, binaries, environment values and `requires` are templates. nbench
substitutes these names in braces:

| Name | Value |
|---|---|
| `{root}` | The project root. |
| `{out}` | The run's report directory. |
| `{python}` | The Python interpreter that runs nbench. |
| `{variant}` | The variant's name. |
| `{value}`, `{build}` | The `VALUE` of `-v NAME=VALUE` when the config has no variant factory. |
| `{build}` | The build directory produced by `cmake()`. |
| `{tree}`, `{commit}` | The tree and the short commit hash produced by `worktree()` or `git:REF`. |
| `{KEY}` | Each key of `Config(subst=...)`, of `Variant(**subst)`, of `Config(matrix=...)` and of a `Command` suite's `values`. |
| `{NAME}` | The path of each fixture in `Config(fixtures=...)`. |

`Config(fixtures={"words": write_words})` defines an input file. When a
command of the run contains `{words}`, nbench calls `write_words(path)` once
per run, before the first case runs.

Braces that do not enclose a known name are left unchanged, so a command
such as `awk '{print $1}'` needs no escaping.

### Parsers per variant

`Variant(parse=parser)` replaces the parser of every suite that does not
define its own. In practice, this applies to `Command` suites without
`parse=`, such as a suite that reads the statistics line of a runner.
Suites whose programs implement a known protocol (`Native` and
`GoogleBenchmark`) keep their parser.

`Variant(parse={"sim": parser})` replaces the parser of the suite `sim`
only, even if that suite defines its own. The key `"*"` matches every suite
without a parser of its own.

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
is both a substitution, here `{compiler}`, and a dimension. Each variant is
compared with the reference of its own cell, so `new[clang++]` is compared
with `base[clang++]`.

## Suites

The suite types differ in how they enumerate and run cases:

| Suite | Cases | How a case runs |
|---|---|---|
| `Native(name, binary)` | `binary --list`. | `binary --run CASE`, parsed with the nbench protocol. |
| `GoogleBenchmark(name, binary)` | `binary --benchmark_list_tests` | `binary --benchmark_filter=^CASE$ --benchmark_format=json`. |
| `Command(name, run, values=...)` | One case per combination of `values`, or one per entry when `run` is a dictionary. | `sh -c` with the command, parsed by the suite's parser and collectors. |
| `Programs(name, {title: command})` | One case per program whose tools are installed. | The program alone on the machine, under `/usr/bin/time` and `perf stat`. |
| `Python(name, cases, measure)` | A list of names or a dictionary of names and parameters, or a function `cases(variant)` that returns either. | `measure(case, variant)` inside the nbench process. |

`Native` runs the cases of a program that implements the nbench protocol,
which programs built with the harness do. `Native` and `GoogleBenchmark`
take `args=[...]`, extra arguments for every invocation of the program. A
`Native` suite's `binary` can also be a function `binary(variant)` that
returns the program's path. nbench calls it once per variant before listing
the cases, so the function can build the program.

`Command` takes these parameters in addition to the common ones:

| Parameter | Default | Description |
|---|---|---|
| `run` | | The command, as a template, or a dictionary of case names and commands. A command given as a tuple `(command, tool, ...)` is skipped when one of the tools is not installed. |
| `values` | `None` | A dictionary of names and lists of values. Each combination is one case, and the values are substitutions in `run`. A list of dictionaries yields one case per dictionary instead. |
| `quick_values` | `None` | The values for `--quick` runs. |
| `case` | `None` | The case name, as a template of the values. Defaults to the values joined with `/`. |
| `threads` | `1` | The number of threads a case runs, as a number or a template such as `"{t}"`. |
| `discard_output` | `False` | Redirects standard output to `/dev/null`, for programs whose metrics come from standard error or from collectors. |

The primary metric of a `Command` suite is `wall_s`, which the `usage()`
collector provides. Such a suite needs `collectors=[usage()]` or an
explicit `primary=`.

`Programs` is a `Command` suite for whole programs. Each program runs alone
on the machine with its output discarded; `usage()` measures it and perf
counts its hardware events.

`Python` calls `measure(case, variant)`, which returns a dictionary of
metrics. Nested dictionaries are flattened, with keys joined by `/`. The
key `"error"` fails the case. A result of the form
`{"cases": {name: metrics}}` reports several cases from one call.
`variant.values` holds the variant's substitutions. `jobs=N` runs up to `N`
measurements concurrently in threads. Python suites run after all other
suites, and their repetitions default to 1.

### Common suite options

Every suite type takes these keyword arguments:

| Option | Default | Description |
|---|---|---|
| `title` | the name | The suite's name in reports. |
| `description` | `""` | A description shown in reports. |
| `include` | `None` | A regular expression. The suite takes only the program's cases whose names match it. |
| `params` | `None` | Extracts a case's parameters from its name: a regular expression with named groups, or a function `params(name)` that returns a dictionary. Name parts of the form `NAME:VALUE` are parameters as well. |
| `operation` | `None` | The unit of one operation, such as `"element"`. Reports use it in units, as in "ns per element". |
| `metrics` | `()` | `Metric` definitions for this suite. They take precedence over the config's. |
| `primary` | `"ns_per_op"` | The metric that ranks variants and repetitions. It is `wall_s` for `Command` and `Programs` and none for `Python`. |
| `aggregate` | `"best-run"` | How repetitions are reduced to one result. `"best-run"` takes every metric from the repetition with the best primary metric. `"best-each"` takes the best value of each metric independently. |
| `repetitions` | `None` | The number of repetitions for this suite. It overrides the config's value, and `-r` overrides it. |
| `quick` | `None` | The cases of a `--quick` run: `None` for all cases, `False` for none, a list of names or a regular expression. |
| `group` | first name part | A function that returns the group of a case, under which reports show it. |
| `alone` | `None` | A regular expression of cases that run alone on the machine. |
| `placement` | `None` | `"core"`, `"group"` or `"alone"` for every case. Defaults to a placement derived from the case's threads. |
| `variants` | `None` | The variants that run this suite: a list of names, or a predicate on a variant. |
| `requires` | `None` | A shell command that must succeed, or a function that must return true. Otherwise the suite is skipped. |
| `agree` | `()` | Metric keys on which every run of a case must agree across variants, such as a hash of the output. A disagreement is reported as a failure. |
| `derive` | `None` | A dictionary of new metric keys and expressions over each run's metrics. See [Derived metrics](#derived-metrics). |
| `counters` | the config's | A `Counters` object, or `None` for no counters. See [Counters](#counters). |
| `collectors` | `()` | Collectors that wrap each run, such as `usage()`. |
| `parse` | `None` | A parser that replaces the suite type's own. |
| `env` | `{}` | Environment variables for every run of the suite. |
| `exit_codes` | `(0,)` | The exit statuses of a successful run. `None` accepts any status, for a runner that propagates the status of the program it runs. |

The following options limit how long a case runs and which resources it may
use. Each takes a single value or a dictionary of regular expressions and
values, in which case the first entry whose expression matches the case
name applies. [Running benchmarks](running.md) describes them together with
the command-line options that override them:

| Option | Description |
|---|---|
| `min_time` | The minimum time a case runs, such as `"0.5s"`. A tuple `(full, quick)` sets separate times for full and quick runs. |
| `max_wall` | The maximum wall time of a case. |
| `min_iterations` | The number of iterations after which a case has run long enough, regardless of time. |
| `stable` | A fraction, such as `"2%"`, at which a case ends once its time per iteration is stable. |
| `iterations` | A fixed number of iterations, without calibration. |
| `in_process` | Runs all repetitions of a native case in one process. |
| `timeout` | The time after which a run is killed. |
| `memory` | The memory limit of a run, past which it is killed. |

The same options on `Config` apply to every suite that does not set them.

## Parsers and collectors

A *parser* converts the output of one run into metrics. It is a function
`parse(stdout, stderr, returncode)` that returns a dictionary of numbers by
metric key. The dictionary can also contain:

- `"error"`, a message that fails the run;
- `"context"`, a dictionary of strings the program reported about itself,
  which `Variant(verify=...)` checks;
- `"warnings"`, a list of messages that the results show as warnings.

nbench provides these parsers:

- `native` parses the nbench protocol of harness programs.
- `gbench` parses the JSON output of Google Benchmark. The time per
  operation is derived from `items_per_second` when the benchmark sets it,
  otherwise from the real time per iteration.
- `regex(pattern, keys=None, stream="stdout", scale=None)` searches the
  output for `pattern` and takes its groups as metrics. `keys` names the
  groups in order; without `keys`, the named groups of the pattern are
  used. `stream` is `"stdout"`, `"stderr"` or `"both"`. `scale` multiplies
  values, as in `{"rss_kb": 1 / 1024}`. The run fails if the pattern does
  not match.

```python
Command(
    "compile",
    "g++ -O2 -c {root}/big.cpp -o /dev/null -ftime-report",
    parse=regex(r"TOTAL\s*:\s*([\d.]+)", ["compile_s"], stream="stderr"),
)
```

A *collector* wraps each run of a program and adds process-level metrics.
`usage()` runs the program under `/usr/bin/time` and adds `wall_s`,
`user_s`, `sys_s`, `cpu_s`, `peak_mb`, `faults`, `major_faults` and
`switches`. Custom collectors subclass `nbench.collectors.Collector`.

## Counters

`Counters(events, source, limit)` configures the hardware counters of a
suite, either for every suite as `Config(counters=...)` or for one suite as
its `counters=`:

```python
Counters({"cycles": "cycles:u", "llc_misses": "LLC-load-misses:u"})
```

`events` maps metric keys to perf events in the syntax of `perf stat -e`:
`instructions:u`, `L1-dcache-load-misses:u`, the raw event `r01c2:u`, the
PMU event `cpu/event=0xc2,umask=0x01/u` or a vendor event such as
`ls_dmnd_fills_from_sys.dram_io_all:u`. The modifiers `u`, `k` and `h`
select user, kernel and hypervisor mode. For the harness, an event without
a modifier counts user mode only. Keys consist of `a-z`, `0-9` and `_` and
are at most 63 characters long. A key must not collide with a key that
nbench reports itself, such as `minor_faults`.

`source` selects the counting mechanism:

- `"harness"`: the program counts the events itself, per operation. Only
  `Native` suites support it.
- `"perf"`: `perf stat` counts the events around the process, per run. Any
  suite that starts a program supports it.

Without `source`, `Native` suites use the harness, `Programs` suites use
perf and other suites count nothing. Without `events`, the source's
defaults are counted: for the harness, its six built-in counters
(`instructions`, `cycles`, `branch_misses`, `l1d_misses`, `l2_misses` and
`dtlb_misses`); for perf, the first `limit` events of a built-in list that
the host supports.

A suite without `counters=` inherits the config's setting, which defaults
to `Counters()`. `counters=None` disables counters for a suite, and a
native program then runs with `--no-counters`. If a suite's own `counters=`
names a source the suite cannot use, loading the config fails; if the
config's setting does, the suite runs without counters. A suite uses a
single source, so the counts of a case are either all per operation or all
per run.

For the harness, nbench translates each perf event into the encoding the
kernel expects, once per host. It queries perf (`perf stat -vv`) when perf
is installed and knows the event. Otherwise it translates generic hardware,
cache and software events by their perf names, raw `rNNNN` events and PMU
events, the latter using the PMU's format files in sysfs. Vendor events
require perf. Events that cannot be translated produce a warning and are
not counted.

`limit` (default 6) is the number of events counted simultaneously. When a
suite requests more, nbench runs each case once per group of `limit` events
and merges these *passes* into one run. The harness additionally counts at
most 16 perf events per pass. The merged run has every metric of the first
pass and the new metrics of the later passes. If a key listed in the
suite's `agree` differs between passes, the run fails, because the passes
did not perform the same work. With `best-run`, all counts of a case come
from the passes of one repetition.

nbench warns about events the host does not support and about events that
were multiplexed and therefore scaled. Lowering `limit` avoids the
multiplexing.

A counter key without a metric definition is shown as an event count in the
cache section, per operation for the harness or per run for perf, with
`min_events=10`. A perf-counted key with a definition keeps its label and
direction, and its unit becomes "per run".

## Metrics

`Metric` defines the presentation and comparison of a metric key.
Definitions in `Config(metrics=...)` apply to every suite, and definitions
in a suite's `metrics=` to that suite only:

```python
Metric("guest_instructions", "Guest instructions", "/op", better=None, noise=0)
```

A key is scoped to its suite: `instructions` is per operation in a harness
suite and per run in a perf suite. A key containing `*` is a pattern that
defines a family of keys, such as `phase/*`.

| Field | Default | Description |
|---|---|---|
| `key` | | The metric's key, or a pattern with `*`. |
| `label` | the key | The name shown in reports. |
| `unit` | `""` | The unit of the recorded values, such as `"ns/op"`, `"MB"` or `"/op"`. |
| `better` | `"lower"` | `"lower"`, `"higher"` or `None`. A metric with `None` is informational: its changes have no verdict, and it never produces a gap. |
| `section` | `"other"` | The report section: `time`, `cpu`, `cache`, `memory`, `process`, `other` or `run`. |
| `noise` | `None` | The expected relative change between runs of the same program. `None` uses the run's noise threshold, 3% by default. `0` suits sizes and counts of a deterministic program. |
| `abs_tol` | `0.0` | An absolute change that is never significant, such as one or two instructions. |
| `min_events` | `None` | For an event count: a difference of fewer events over the whole run is never significant. |
| `explain` | `None` | The difference per operation at which the metric is listed as a reason for a gap. `None` never lists it. |

`min_events` suppresses small absolute differences in counts. Three stray
page faults are a large relative change in a run with few faults, but not a
regression. For a per-operation count (a unit ending in `/op`), nbench
scales the threshold by the case's number of operations. For large counts,
the relative `noise` dominates.

### Predefined metrics

nbench predefines these keys:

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
`timer_ns` and the keys of the `run` section are informational. Event
counts have `min_events=10`. The counts of cycles, instructions, misses and
page faults have an `explain` threshold. For each primary metric, nbench
also adds statistics over its repetitions, such as `ns_per_op_median` and
`ns_per_op_spread`.

### Overriding a definition

A definition of an already defined key overrides only the fields it sets:

```python
Metric("minor_faults", min_events=100)
```

The label, unit and section of `minor_faults` are retained. If the new
definition changes the unit, `abs_tol` and `explain` are dropped, because
they are expressed in the old unit. Suite definitions take precedence over
config definitions, which take precedence over predefined ones.

### Renamed metrics

`Config(renamed=...)` maps old metric keys to new ones:

```python
Config(renamed={"faults": "minor_faults"})
```

nbench reads every run, including earlier ones, with the new key, so trends
continue across the rename. Each run records the renames, and the renames
of the latest run apply to all runs. Readers without the config, such as
`nbench mcp`, therefore see the same keys.

### How values are displayed

The recorded unit of a metric is the unit of its raw values. Reports scale
values to a readable unit:

- Bytes (`B`, `KiB` and up, or `kB` and up) scale up to `TiB` or `TB`.
- Times (`ns`, `us`, `ms` and `s`) scale between `ns` and `s`.
- `%`, `×` and `x` are never scaled.
- Any other unit is treated as a count and scales with `k`, `M`, `G` and
  `T`, so `/op` can become `M/op`.

Text after the first `/` or space is preserved, so `ns/op` scales to
`µs/op`. Values displayed together share one scale: a table column, a
chart, a metric's row or the rows of one metric in a list. The scale places
the median of the values between 1 and 1000 and shows the median with three
significant digits. A column therefore shows `1,206 MiB` next to `793 MiB`,
not `1.18 GiB`. The HTML report, the Markdown report and the terminal apply
the same rules, defined in
[python/nbench/scale.py](../python/nbench/scale.py). JSON answers contain
the raw values in the recorded unit.

## Derived metrics

Derived metrics are computed from other metrics, either per run or from the
aggregated results.

### Per run

A suite's `derive` option adds metrics to each run, computed from that
run's metrics:

```python
Command(
    "emulator",
    "{run} {root}/guest/loop.elf",
    derive={"cycles_per_guest_instruction": "cycles / guest_instructions"},
    ...
)
```

An expression consists of numbers, metric keys, `+`, `-`, `*`, `/`, `**`
and parentheses. A key that is not a valid Python identifier is written as
`m["phase/parse"]`. If a key is missing or the expression divides by zero,
the run has no value for the new key.

### From the results

`Config(derive=[...])` computes metrics from the aggregated results of a
run. Each item is a `Derive`, usually created by `steady_state` or
`difference`. A derivation reads one repetition per case: the repetition
with the best primary metric. This holds even for suites with
`aggregate="best-each"`, so that a combination of metrics, such as a
difference of two cases, does not mix repetitions. If not every repetition
has the primary metric, there is no best repetition, and nbench warns that
the derivation mixes repetitions.

#### Steady state

A program that starts, performs work and exits spends part of its run on
fixed costs such as process startup. `steady_state(suite, base, per)`
removes them: for each case, it subtracts the metrics of a trivial base
case and divides by the difference in `per`.

This config measures how Python sums a range of integers. The case `sum/0`
only starts the interpreter and thus holds the fixed cost:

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

The base case and the largest case after `nbench run -v py=python3`:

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

Interpreter startup costs 41.9 million instructions. Summing four million
elements costs 710 million in total, so the summation itself costs
(710 - 41.9) million instructions for 4 million elements, or 167
instructions per element. Likewise, it costs (203 - 30.0) / 4 = 43.3 cycles
per element. The whole process runs at 3.49 instructions per cycle, but the
summation loop alone runs at 167 / 43.3 = 3.85; the startup code runs at
1.39 and lowers the average.

`steady_state` takes these parameters:

| Parameter | Default | Description |
|---|---|---|
| `suite` | | The suite whose cases it reads. |
| `base` | | The case that holds the fixed cost. |
| `per` | | The metric key to divide by, such as a count of elements or guest instructions. Cases where `per` is not larger than in the base case are omitted. |
| `of` | `("cycles",)` | The metrics to compute. A list of keys yields the new keys `KEY_per_PER`. A dictionary maps each key to the name of its result. |
| `derive` | `None` | A dictionary of new keys and expressions over the steady-state values. Each metric an expression references is the case's value minus the base's, divided by the difference in `per`. |
| `metrics` | `()` | `Metric` definitions of the keys it produces. |
| `name` | `"steady"` | The derivation's name. |
| `title` | `None` | The derivation's title in reports. |
| `into` | `True` | Adds the results to the suite's cases. With `False`, they form a separate suite. |

Because each metric in a `derive` expression is a steady-state value, a
ratio of two metrics compares them with the fixed cost removed, as
`steady_ipc` does above.

#### Differences between cases

`difference(suite, pairs, metrics)` creates a suite whose cases are
differences between cases of `suite`. `pairs` maps a label to
`(later, earlier)` or `(later, earlier, count)`. Each new case holds the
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

The new suite is named `costs` unless `name=` is given. `title=`,
`primary=` and `params=`, a function that returns a case's parameters, are
optional. The suite's metrics use the config's definitions, so
`instructions` has the predefined unit `/op`; here, one operation is one
element.

#### Custom derivations

`Derive(name, fn)` runs an arbitrary function. `fn(results, variant)`
receives the variant's aggregated results as `results[suite][case][key]`
and returns a dictionary `{case: {key: value}}`. With `into=SUITE`, the
values are added to the cases of that suite; otherwise they form a suite
named `name`. `Derive` also takes `title`, `description`, `primary`,
`metrics` and `params`. `reads={suite: [keys]}` declares the inputs, so
that nbench warns when a variant's cases lack one of them.

## Config reference

`Config` takes keyword arguments only:

| Parameter | Default | Description |
|---|---|---|
| `name` | the root's name | The title of the reports. |
| `suites` | `()` | The suites. Suite names must be unique and must not contain `/`. |
| `metrics` | `()` | `Metric` definitions for every suite. |
| `counters` | `Counters()` | The hardware counters of every suite that sets none. `None` disables counters. |
| `variant` | `None` | A function `variant(name, value)` that returns the `Variant` for `-v NAME=VALUE`. |
| `default_variants` | `None` | A function `default_variants(run)` that returns the variants of a run without `-v`. |
| `reference` | `None` | The name of the reference variant. Defaults to the first variant. |
| `matrix` | `None` | A dictionary of keys and lists of values. Each variant runs once per combination. |
| `build` | `None` | The steps that build a `git:REF` or `cmake:OPTIONS` variant. |
| `subst` | `None` | Substitutions available to every command. |
| `fixtures` | `None` | A dictionary of names and functions `write(path)` that write input files. |
| `derive` | `()` | Derivations computed from the aggregated results. |
| `reports` | `"build/nbench/reports"` | The reports directory, relative to the root. |
| `cache` | `"build/nbench/cache"` | The directory of extracted trees and builds, relative to the root. |
| `repetitions` | `2` | The repetitions of each case. |
| `quick_repetitions` | `3` | The repetitions of each case in a `--quick` run. |
| `min_time` | `"0.1s"` | The minimum time each case runs. |
| `max_wall`, `min_iterations`, `stable`, `timeout`, `memory` | `None` | Run limits for every suite that sets none. See [Running benchmarks](running.md). |
| `threshold` | `0.03` | The noise threshold: the relative difference past which a variant is behind (a gap) or a metric has changed, for metrics without their own `noise`. |
| `ab_metrics` | `("cycles", "instructions")` | The metrics that `nbench ab` prints next to the primary metric. |
| `machine` | `None` | The machine's name in results. Defaults to `NBENCH_MACHINE` or the host's short name. `--machine` overrides it. |
| `commit_url` | `None` | The URL of a commit's web page, with `{commit}` for its hash. Derived from the `origin` remote by default. `""` disables commit links. |
| `fail_metrics` | `None` | The metric keys or patterns whose regressions fail `--fail-on regression`. Defaults to every metric. See [Comparing runs](comparing.md). |
| `renamed` | `None` | A dictionary of old and new metric keys. |
| `root` | `None` | The project root, relative to the config file. Defaults to the root of the Git repository. |
