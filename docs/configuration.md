# Configuration

```python
# nbench_conf.py (or benchmarks/nbench_conf.py), found from the working directory up
from nbench import *

config = Config(
    name="minimal",
    build=[cmake(targets=["bench"])],          # how git:REF and cmake:OPTS variants build
    suites=[
        Native("work", "{build}/bench", include="^(hash|sum)",
               params=r"^(?P<workload>[a-z]+)(?:/(?P<words>\d+))?", operation="word"),
        Native("latency", "{build}/bench", include="^latency$", primary="p99_ns"),
    ],
)
```

**A suite** is one kind of workload, measured one way, with one set of metrics.
**A case** is one measured thing in it, named by its parameters
(`allocation/local/16/64/threads:4`: pattern, size, batch, threads). **A metric**
is a quantity of a case, with a unit, a normalization (per operation, per run,
per guest instruction), a better direction and its noise. What tells cases apart
(an operation, a compiler phase, the call a latency is of) belongs in the case:
when most metric keys of a suite appear in few of its cases, the run warns that
they look like cases.

`examples/minimal` is a complete one. A config is Python so that a project
can keep its own parsers, fixtures and checks there; the root of its repository
is on `sys.path`, so it can import the project's modules.

## Variants

`-v NAME=VALUE` passes VALUE to `Config(variant=...)`, a function returning a
`Variant`; without one, VALUE becomes `{build}` and `{value}`.

- `git:REF`: the commit's tree (extracted with `git archive` into the cache; the
  repository is not touched), built by the config's `build` steps. The factory
  gets `"{build}"` (or `"{tree}"` without build steps). The commit's submodules,
  nested ones too, are in the tree at the commits it pins, taken from their
  repositories as this checkout has them (a worktree's too); a pinned commit
  that is not there fails the variant, naming the submodule and the commit to
  fetch. nbench fetches nothing.
- `cmake:OPTIONS`: the working tree built with the config's `cmake` step and
  these options added.

```python
def allocator(name, path):
    return Variant(name, artifact=path,
                   env={"LD_PRELOAD": path or None},               # None unsets
                   verify=lambda ctx: None if same_file(ctx["allocation_provider"], path)
                                      else "served by " + ctx["allocation_provider"],
                   requires="{bench} --benchmark_list_tests")      # else the variant is skipped
```

A `Variant` takes substitutions as keywords (`Variant("cpu", run="build/rvg-run
--stats")` makes `{run}`), an environment, `prepare` steps (`worktree(ref)`,
`cmake(...)`), `verify(context[, variant])` against what the program reported
about itself, `parse` for a runner whose output differs, `resources={"gpu"}`
that no two running jobs share, and `requires`. `parse=parser` parses every
suite that has no parser of its own (a `Command` without `parse`: the runner's
stats line in each); `parse={suite: parser}` replaces the parser of the suites
it names, and its `"*"` is the parser of every suite that has none of its own.
A `Native` or `GoogleBenchmark` suite keeps its protocol unless the dict names
it.
`Config(matrix={"compiler": ["g++", "clang++"]})` crosses every variant with each
value, named `this[g++]`, each compared with the reference of its own cell.

## Suites

| suite | cases | a run |
|---|---|---|
| `Native(name, binary)` | `binary --list` | `--run CASE`, the nbench protocol; `binary` may be `binary(variant) -> path`, called once per variant, which builds the program |
| `GoogleBenchmark(name, binary)` | `--benchmark_list_tests` | `--benchmark_filter=^CASE$ --benchmark_format=json` |
| `Command(name, run, values=...)` | each combination of values (or a list of them), or each entry of `run` when it is a dict | `sh -c`, parsed by `parse` and collectors |
| `Programs(name, {title: command})` | each program whose tools are installed | alone, under `usage()` and perf stat (counters) |
| `Python(name, cases, measure)` | names, or `{name: parameters}` | `measure(case, variant)` in the nbench process |

One run can report several cases: a harness case's sub-cases
(`latency/malloc`), or a Python measure's `{"cases": {name: metrics}}` (each
operation a program counts). Several suites can take their cases from one
program with `include`.

Options every suite takes: `include` (regex of the program's cases the suite
takes), `params` (a case's parameters: a regex with named groups or
`params(name) -> dict`; `NAME:VALUE` parts of a name are parameters too),
`metrics` (Metric definitions of this suite's keys, before the config's),
`operation` (what an operation is: units per operation say "per element"), `group`, `alone` (regex of cases that run alone),
`placement`, `min_time` (`{regex: (full, quick)}`), `max_wall`,
`min_iterations`, `stable`, `iterations` and `in_process` (how long a case runs; see
[Running](running.md)), `timeout` and `memory` (what a run may take before it is killed),
`quick`, `repetitions`,
`agree` (keys every run of a case must agree on across variants), `derive`
(`{"cycles_per_instr": "cycles / guest_instructions"}` per run), `variants`
(names or a predicate), `requires`, `counters`, `collectors`, `parse`, `primary` (the metric
that ranks; `ns_per_op` or `wall_s` by default), `aggregate` (`best-run` keeps
every metric of the repetition best by primary; `best-each` the best of each),
`env`, and `exit_codes` (`None` for runners that pass on their guest's status).

Parsers: `native`, `gbench`, `regex(pattern, keys, stream, scale)`, or any
`fn(stdout, stderr, returncode) -> dict`. Collectors: `usage()`
(`/usr/bin/time`: wall, user, system, peak memory, faults, switches), or a
`collectors.Collector` of the project's.

`Config(derive=[...])` computes values from the aggregated results, each case's
from one repetition: the best by primary, as `best-run` keeps it, whatever the
suite's `aggregate`. Under `best-each` every metric is its own best, often of
another repetition, and a difference of two (a case less the base, slots over
cycles) would mix runs; so a `best-each` suite shows each metric's best, and its
steady state is of the best run. When no repetition is best (not every run has
the primary), the run warns that a derivation mixes them.
`steady_state(suite, base, per, of={"cycles": "cycles_steady"})` (each case less a
trivial program's fixed cost, per unit) adds metrics to the suite's cases;
`difference(suite, {label: (later, earlier, count)}, metrics, params=...)` makes a
suite of differences of cases; `Derive(name, fn, into=suite)` does either
(`reads={suite: [keys]}` names what it needs, for the warning when a variant
has none of a key).

A steady state's `derive={key: expression}` is computed from it: each metric the
expression names is the case's less the base's, per unit, so a ratio of two is
theirs past the fixed cost; `metrics=[Metric(...)]` defines what it makes.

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

`Counters(events, source, limit=6)`, as `Config(counters=...)` or a suite's
`counters=`, are the hardware counters of each run. `events` is `{metric key:
perf event}`, any event `perf stat -e` takes (`"instructions:u"`,
`"L1-dcache-load-misses:u"`, `"r01c2:u"`, `"cpu/event=0xc2,umask=0x01/u"`, a
vendor's `"ls_dmnd_fills_from_sys.dram_io_all:u"`), counting the modes of its
modifier's `u`, `k` and `h` (`u` without one); keys are of `a-z`, `0-9` and
`_`. `source` is what counts them: `"harness"`, the program itself (a `Native`
suite's), per operation; or `"perf"`, `perf stat` around the program (any
suite that runs one), the whole process per run. Without a source, a `Native`
suite's are the harness's and a `Programs` suite's perf's; other suites count
none. Without events, the source's own: the harness's six (below), or the
first `limit` of a list of common ones that the host's perf counts.

A suite without `counters=` takes the config's (by default `Counters()`), and
`counters=None` counts none (the harness gets `--no-counters`). A suite's own
of a source it cannot count with stops the config; the config's leave it
counting none. A suite counts with one source: a case's counts are never
partly of the whole process and partly per operation.

For the harness, nbench resolves each event to the `perf_event_attr` it opens
(`--counter KEY=TYPE:CONFIG[:CONFIG1[:CONFIG2]]/MODES`), once on a host: perf's
own (`perf stat -vv`), where perf is installed and knows the event; else the
kernel's generic hardware, cache and software events by perf's names, a raw
`rNNNN`, or `PMU/TERM=VALUE,.../` by the PMU's formats in sysfs. An event of a
PMU of each kind of core (a hybrid CPU) is one counter, of their sum. A program
that WSL runs on Windows counts by name (`cycles`). An event neither knows is
warned of, and not counted.

More events than `limit` (16 at most for the harness) run the command once per
group of `limit` (passes; `nbench list` shows them), and a repetition is every
pass, merged into one run: every metric of the first pass, and the counts each
later pass adds. A key of `agree` that passes give differently fails the run
(they did not run the same work); other metrics a later pass gives again (a
runner's speed) are the first pass's. So `best-run` takes all of a case's
counts from the passes of one repetition. perf counts each event the whole run
rather than sharing one of the core's counters. An event the host does not
count, and one that shared a counter (scaled from part of the run), is warned
of. A key counted that nothing defines is a count of events (`min_events=10`)
in the cache section, per operation (per run of perf).

## Metrics

`Metric(key, label, unit, better="lower"|"higher"|None, section, noise, abs_tol,
min_events, explain)`, in `Config(metrics=...)` or a suite's `metrics=`, where a key means
what it means in that suite (`instructions` per operation in one, per run in
another: perf's counters are per run). A key with `*` defines a family (`phase/*`). `noise` is the relative
change between runs of the same program (0 for sizes and counts of a
deterministic program); `abs_tol` an absolute change that never counts;
`min_events`, for a count of events, a difference of fewer events over the
whole run that never counts (a count per operation, `/op`, is converted by
the case's operations): small counts move by large fractions, so a relative
noise alone cannot tell three stray page faults from a regression;
`explain` the per-operation difference that lists a metric as a reason for a
gap. The common keys (time, cycles, instructions, cache and TLB misses, faults,
resident memory, process times) are defined already, the counts of events
with `min_events=10`. A definition of a key defined already changes only what
it gives: `Metric("minor_faults", min_events=100)` keeps the rest (one of
another unit keeps neither `abs_tol` nor `explain`, which are in the unit).

The unit is the one the values are recorded in; they are shown in one of
their size. Bytes (`B`, `KiB`.., or `kB`..) go up to TiB, times (`ns`, `us`,
`ms`, `s`) from ns to s, and every other unit, or none, counts with k, M, G,
T (`/op` becomes `M/op`, `M guest instructions/s` can become
`G guest instructions/s`); whatever follows a `/` or a space is kept
(`ns/op`). Numbers shown side by side share one scale: a column, a chart, a
metric's row, the rows of one metric in a list. It puts their median between
1 and 1000 and gives every number the decimals that show the median to three
digits, so `1,206 MiB` sits beside `793 MiB`, not beside `1.18 GiB`. The page,
the Markdown report and the terminal answers write numbers alike
(`python/nbench/scale.py`); the JSON and the agent interface keep them raw, in the
recorded unit.

A metric renamed is `Config(renamed={"faults": "minor_faults"})`: every run,
older ones too, is read by the new name, so its trend goes on. Runs record
the renames, and the latest run's apply to every run, so readers without the
config (an imported run, `nbench mcp`) read the same.
