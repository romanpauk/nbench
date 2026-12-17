# Configuration

nbench loads `nbench_conf.py` (or `benchmarks/nbench_conf.py`) by searching
from the working directory upward. A minimal config looks like this:

```python
from nbench import *

config = Config(
    name="minimal",
    build=[cmake(targets=["bench"])],          # build steps for git:REF and cmake:OPTS variants
    suites=[
        Native("work", "{build}/bench", include="^(hash|sum)",
               params=r"^(?P<workload>[a-z]+)(?:/(?P<words>\d+))?", operation="word"),
        Native("latency", "{build}/bench", include="^latency$", primary="p99_ns"),
    ],
)
```

A **suite** describes one kind of workload and how it is measured. A **case**
is one measured item within a suite; its name encodes its parameters
(`allocation/local/16/64/threads:4`: pattern, size, batch, and thread count).
A **metric** describes one measured quantity with its unit, normalization (per
operation, per run, per guest instruction), better direction, and noise. An
operation, compiler phase, or call site belongs in the case name, not in a
metric key. If most metric keys of a suite appear in only a few cases, nbench
warns that they look like cases.

See `examples/minimal` for a complete config. Configs are Python files so that
projects can define their own parsers, fixtures, and checks. The repository
root is added to `sys.path`, so a config can import project modules.

## Variants

`-v NAME=VALUE` calls `Config(variant=...)` with the given name and value and
expects a `Variant`. If no variant function is configured, VALUE is available
as `{build}` and `{value}`.

- `git:REF` extracts the committed tree with `git archive` into the cache,
  without touching the working repository, and builds it with the config's
  build steps. The variant gets `{build}`, or `{tree}` when there are no build
  steps. Submodules, including nested submodules, are included at the commits
  pinned by the tree, taken from the local checkout or worktree. If a pinned
  commit is missing, the variant fails and names the submodule and commit to
  fetch. nbench does not fetch anything itself.
- `cmake:OPTIONS` builds the current working tree with the config's `cmake`
  step and the given options.

A `Variant` can define substitutions as keyword arguments (for example
`Variant("cpu", run="build/rvg-run --stats")` defines `{run}`), an
environment, preparation steps such as `worktree(ref)` or `cmake(...)`,
`verify(context[, variant])` against context reported by the program, `parse`
for a runner with different output, `resources={"gpu"}` to prevent two jobs
from sharing a resource, and `requires`.

`parse=parser` sets the parser for every suite that has no parser of its own;
for a `Command` suite without `parse`, it parses the runner's stats line.
`parse={suite: parser}` overrides the parser only for the named suites, with
`"*"` as the fallback parser. A `Native` or `GoogleBenchmark` suite keeps its
own protocol unless it is explicitly named.

`Config(matrix={"compiler": ["g++", "clang++"]})` combines each variant with
every value in the matrix. The resulting variants are named `this[g++]` and
compared against the reference within the same matrix cell.

## Suites

| suite | cases | how each case runs |
|---|---|---|
| `Native("name", binary)` | `binary --list` | `--run CASE` using the nbench protocol; `binary` may be a function `binary(variant) -> path`, called once per variant, that builds the program |
| `GoogleBenchmark("name", binary)` | `--benchmark_list_tests` | `--benchmark_filter=^CASE$ --benchmark_format=json` |
| `Command("name", run, values=...)` | every combination of `values`, or every entry when `run` is a dict | `sh -c`, parsed by `parse` and collectors |
| `Programs("name", {title: command})` | every program whose tools are installed | runs the program alone under `usage()` and perf stat |
| `Python("name", cases, measure)` | names, or `{name: parameters}` | `measure(case, variant)` inside the nbench process |

A single run can report sub-cases (for example `latency/malloc` from a harness
case) or several cases from a Python measure (`{"cases": {name: metrics}}`).
Several suites can select cases from one program with `include`.

Common suite options:

- `include` — regex selecting the program's cases to run
- `params` — parses a case's parameters, either as a regex with named groups
  or `params(name) -> dict`; `NAME:VALUE` components are also parameters
- `metrics` — metric definitions for this suite, applied before the config's
  definitions
- `operation` — noun for what one operation is, used in unit descriptions
  (for example, "per element")
- `group`, `alone` (regex of cases that must run alone), and `placement`
- run limits: `min_time` (`{regex: (full, quick)}`), `max_wall`,
  `min_iterations`, `stable`, `iterations`, `in_process`, `timeout`, and
  `memory`; see [Running](running.md)
- `quick`, `repetitions`, and `aggregate` (`best-run` keeps all metrics from
  the repetition with the best primary metric; `best-each` keeps the best of
  each metric independently)
- `agree` — metric keys that must agree across variants for a case; `derive`
  computes per-run metrics from an expression
- `variants` — a list of variant names or a predicate selecting which variants
  run this suite
- `requires`, `counters`, `collectors`, `parse`, `primary` (the ranking metric;
  defaults to `ns_per_op` or `wall_s`), `env`, and `exit_codes` (`None` when
  the runner's exit status follows the guest program)

Parsers are `native`, `gbench`, `regex(pattern, keys, stream, scale)`, or any
function `fn(stdout, stderr, returncode) -> dict`. Collectors include `usage()`
(from `/usr/bin/time`: wall time, user/system time, peak memory, faults, and
context switches) or a project-defined `collectors.Collector`.

`Config(derive=[...])` computes values from aggregated results. Each
derivation uses one repetition per case: the repetition with the best primary
metric, as `best-run` does, regardless of the suite's `aggregate` setting.
With `best-each`, every metric can come from a different repetition, so a
combination of metrics (for example, one case minus a base case, or a ratio of
two metrics) could mix runs. For that reason, a `best-each` suite reports each
metric's individual best, and its steady state is computed from the best run.
If no repetition is best (not every run has the primary metric), nbench warns
that the derivation mixes repetitions.

`steady_state(suite, base, per, of={"cycles": "cycles_steady"})` adds metrics
to the suite's cases by subtracting a trivial case's fixed cost and dividing
by `per`. `difference(suite, {label: (later, earlier, count)}, metrics,
params=...)` creates a suite of differences between cases.
`Derive(name, fn, into=suite)` supports either form; `reads={suite: [keys]}`
declares the inputs for warnings when a variant lacks a key.

A steady state's `derive={key: expression}` is evaluated from the steady-state
values: each named metric is the case's metric minus the base's, per unit. A
ratio of two metrics therefore compares both after subtracting the fixed cost.
Define the resulting metrics with `metrics=[Metric(...)]`.

```python
steady_state("pipeline", "hello", "guest_instructions", of={"cycles": "cycles_steady"},
             derive={"frontend_bound": "frontend_slots / (8 * cycles)",
                     "retiring": "ops_retired / (8 * cycles)"},
             metrics=[Metric("frontend_bound", "Front-end bound", "of dispatch slots",
                             section="time"),
                      Metric("retiring", "Retiring", "of dispatch slots",
                             better="higher", section="time")])
```

## Counters

`Counters(events, source, limit=6)` configures hardware counters either as
`Config(counters=...)` or as a suite's `counters=`. `events` maps metric keys
to perf events accepted by `perf stat -e` (for example `"instructions:u"`,
`"L1-dcache-load-misses:u"`, `"r01c2:u"`,
`"cpu/event=0xc2,umask=0x01/u"`, or a vendor event such as
`"ls_dmnd_fills_from_sys.dram_io_all:u"`). Event modifiers select user (`u`),
kernel (`k`), and hypervisor (`h`) modes; user mode is the default. Counter keys
may contain `a-z`, `0-9`, and `_`.

`source` selects who counts the events:

- `"harness"`: the program itself via its counters, reported per operation
  (available to `Native` suites)
- `"perf"`: `perf stat` around the process, reported per run (available to any
  suite that launches a process)

If `source` is omitted, `Native` suites use `"harness"` and `Programs` suites
use `"perf"`; other suites count no events by default. If `events` is omitted,
the source's defaults are used: the harness's six counters, or the first
`limit` common events supported by the host.

A suite without `counters=` inherits the config's setting (default:
`Counters()`). `counters=None` disables counters for the suite and passes
`--no-counters` to the harness. If a suite explicitly requests a source it
cannot use, config loading fails; if the config-level setting cannot be used,
the suite runs without counters. A suite uses exactly one source, so a case's
counters never mix whole-process and per-operation measurements.

For the harness source, nbench resolves each perf event once per host. It uses
perf itself (`perf stat -vv`) when installed and able to resolve the event;
otherwise it resolves generic hardware, cache, and software events by perf's
names, raw `rNNNN` events, and `PMU/TERM=VALUE,.../` events using the PMU's
format files under sysfs. A program run through WSL on Windows counts events
by name (`cycles` only). Unknown events produce a warning and are not counted.

If more events are requested than `limit` (at most 16 for the harness), nbench
runs the command once per group of `limit` events and merges the passes into
one run. The resulting run contains all metrics from the first pass plus the
additional metrics from later passes. A key in `agree` whose value differs
between passes fails the run, because the passes did not execute identical
work; other metrics repeated in later passes (such as a runner's own speed)
keep the first pass's value. `best-run` selects all counts for a case from one
repetition's passes. When perf counts several events, each event is counted
for the whole run rather than sharing a hardware counter with another event.
Events unsupported by the host, or events that shared a counter and were
scaled from partial runtime, produce warnings. An undefined count is reported
as an event count in the cache section with `min_events=10`, normalized per
operation (or per run for perf).

## Metrics

`Metric(key, label, unit, better="lower"|"higher"|None, section, noise,
abs_tol, min_events, explain)` defines a metric in `Config(metrics=...)` or a
suite's `metrics=`. A key has suite-specific meaning: `instructions` is per
operation in a harness suite and per run in a perf suite. A key containing `*`
defines a family such as `phase/*`.

- `noise` is the expected relative variation between identical runs (`0` for
  deterministic sizes and counts).
- `abs_tol` is an absolute difference that is never considered significant.
- `min_events`, together with a relative `noise`, avoids treating a small
  number of events over a whole run as a regression. For counts per operation
  (`/op`), the threshold is converted using the case's operation count. For
  example, three stray page faults should not look like a regression solely
  because their relative difference is large.
- `explain` is the per-operation difference threshold at which a metric is
  listed as an explanation for a gap.

Common metric keys (time, cycles, instructions, cache and TLB misses, faults,
resident memory, and process times) are predefined; event counts default to
`min_events=10`. Overriding an existing key changes only the supplied fields:
`Metric("minor_faults", min_events=100)` keeps all other fields. If the new
definition uses a different unit, `abs_tol` and `explain` are dropped because
they are unit-dependent.

A metric's recorded unit is the unit of its raw values; displayed values may
be scaled to a more readable unit. Bytes (`B`, `KiB`, ..., or `kB`, ...) are
scaled up to TiB; times (`ns`, `us`, `ms`, `s`) are scaled from ns to s; other
units are scaled with k, M, G, T (so `/op` can become `M/op`, and
`M guest instructions/s` can become `G guest instructions/s`). Text after `/`
or a space is preserved (`ns/op`). Values shown side by side share one scale:
a table column, a chart, a metric's row, or rows of the same metric in a list.
The scale places the median between 1 and 1000 and shows enough decimals to
give the median three significant digits, so `1,206 MiB` appears next to
`793 MiB` rather than `1.18 GiB`. The HTML report, Markdown report, and terminal
output use the same rules (`python/nbench/scale.py`). JSON and the agent
interface keep raw values in the recorded unit.

Renamed metrics can be handled with `Config(renamed={"faults":
"minor_faults"})`. Every run, including older ones, is read using the new key,
so trends remain continuous. Runs record the rename mapping, and the latest
run's mappings apply to all runs, so readers without the config (an imported
run, `nbench mcp`) see the same names.
