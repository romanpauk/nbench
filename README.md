# nbench

Runner and reports for comparing workloads.

A project describes its workloads (suites of cases) and the things it compares
(variants) in `nbench_conf.py`; nbench runs every case under every variant in
fresh processes, pinned to the host's cores, repeats them, keeps the best
repetition, and writes a report relative to a reference variant. A variant can
be an allocator chosen by `LD_PRELOAD`, a build of a git commit, a CMake option,
a different runner of the same programs, or a compiler.

Two parts:

- `nbench` (Python 3.14+, standard library only): the runner, `nbench run`,
  `ab`, `list`, `report`, `diff`, and `query`: answers from the results, as text
  or JSON, for people, scripts and agents.
- `cpp/include/nbench/bench.hpp` (C++17; header-only, or a static or shared
  library): a harness for cases, with no heap, exceptions, RTTI or C++ library
  code out of line. nbench also runs
  Google Benchmark programs, shell commands, and Python functions.

```sh
pip install git+https://github.com/romanpauk/nbench   # or: uv add --dev git+https://...
nbench run                          # the config's default variants
nbench run -v old=build-a -v new=build-b
nbench run -v base=git:main -v new=cmake:     # builds both with the config's build steps
nbench run --quick --filter 'larson|rolling'
nbench ab -v old=/tmp/old.so -v new=build/libx.so -c 'case/a;case/b' -r 5
nbench diff build/nbench/reports/latest build/nbench/reports/2026-11-16-1200-abc1234
nbench run --machine zen5 --tag governor=performance
nbench import ../ci-artifacts/reports      # runs of other machines, on one page
nbench query changes                # what moved past its noise since the previous run
nbench query explain -s alloc -c 'larson/threads:4' --json
```

## A config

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

### Variants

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

### Suites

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
`min_iterations`, `stable`, `iterations` and `in_process` (how long a case runs;
see below), `timeout` and `memory` (what a run may take before it is killed),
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

### Counters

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

### Metrics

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

## Running

Every case runs in a fresh process per variant, with address randomization off,
the variants' order rotated between repetitions. Runs go side by side on
separate physical cores: a single-thread run takes one core, at most half the
cores of a last-level cache group at once; a run with more threads takes a whole
group; a run with more threads than a group, or marked alone, takes the machine.
`--serial` runs one at a time. `nbench ab` runs chosen cases one at a time,
interleaved, and prints the best of each; it is how one change is judged on a
host whose speed drifts between minutes.

How long a case runs is set by the command line, else by its suite, else by the
config, each replacing the one after it:

| option | a case has run enough |
|---|---|
| `--min-time 5ms` | once it ran this long, unpaused |
| `--max-wall 50ms` | once it ran this long in wall time, paused or not (default: ten times its minimum time) |
| `--stable 2%` | once two spans in a row of a millisecond agree on its time per iteration within this (to a part per million: `0.1%`): a steady case ends in milliseconds; of a case of several threads, two attempts in a row |
| `--min-iterations 1000` | after these iterations, whatever its time: counts (instructions) need no more |
| `--iterations N` | after N iterations, not calibrated: the limits above mean nothing then, and nbench passes none |
| `--budget 30s` | the programs' runs in all take about this long: each gets its share of the cores' time, half of it its minimum time, most of it its wall time |
| `-r N` | N repetitions, in place of the suite's |
| `--in-process` | the repetitions of a native case in one process, one after another, rather than a process each interleaved with the other variants' |
| `--calibrate` | every case calibrates its iterations anew, rather than running those of the run it is compared with (below) |

Python suites measure as their functions do: the budget and the limits are of
the programs nbench runs.

### Runs that compare

A case's count per operation (instructions, misses, faults) holds what it
does once (a first fill of a cache, a first frame, an index built lazily)
over its iterations, so it is the same number only for the same
iterations. Calibrated by time, a case's iterations follow the machine's
speed and load (under load, tenfold between runs, and a count per
operation by several percent with them). So a case runs the
iterations of the run it is compared with: `--baseline`'s, else the run
that `nbench query changes` compares it with by default (the latest of its
machine, and branch, that covers what it asks for: below), and calibrates
only when

- that run has no iterations of it (a case new since, or one that failed
  there, or a suite whose programs do not calibrate: commands, Python),
- its suite's limits (`min_time`, `max_wall`, `min_iterations`, `stable`,
  of the command line, the suite and the config, as given) changed since,
- that run's iterations took more than its wall time now, or less than a
  tenth of its minimum time (its code, or the host, sped up or slowed down
  that much),
- or `--calibrate` asks for every case anew.

A case of fixed `iterations` runs those, as it always did. Quick and full
runs share iterations (a minimum time of `(full, quick)` is one limit as
given): a quick run after a full one runs the full one's, which a quick
run's wall time holds. The run says how many cases ran the iterations of
which run; its results list the cases that calibrated anew though that run
had them, with why (`calibrated`, and report.md's "Calibrated anew").

Which runs compare: per operation, two results of the same iterations. The
harness runs one loop for iterations it is given and for those it
calibrates, the same instructions an iteration (calibrating adds a clock
read at each of its few checks), and places main's frame where it always
is whatever the command line holds (below), so a count of calibrated
iterations compares with one of the same iterations given. A program built
with an older header ran two loops (the given one an instruction or two an
iteration more): rebuild it. A case of other iterations is not compared per
operation; its other values (memory, a program's own counts) are, and
changes lists it as resized. A run of an nbench before this, which
calibrated every case, is compared as it always was, its changes saying so
(`counts_kept` false). A case of several threads runs attempts until one
has run enough and reports the last, warm; given its iterations it runs
one attempt: their counts of what the threads do once differ by the noise
of such a case.

A gate's run (`--fail-on`) records what the gate decided (`gate`: its
`fail_on`, whether it `failed`, the run it was compared with). The run of a
gate that failed is never the run another is compared with by default (the
previous run of `query changes`, `--baseline previous` or a reports
directory, the iterations a run keeps, the explorer's run compared with),
so that a regression run again does not become the new normal: the
baseline line names each it left out (`skipped ID: its gate failed`), and
`latest` does not move to it. Named, it is used: `--baseline-run ID`, its
directory as `--baseline`, `--against ID`, as any run named is (no option
of its own: naming a run is how one is chosen). A later run without a gate,
or a gate that passed, is a baseline as always; a run recorded before runs
kept the gate's decision is taken as accepted.

A run records what it was asked to run (`selection`: the suites of `-s`,
the cases of `-f`, quick or full, the variants), and how its iterations
were found (`sizing`: the run they came from, `--calibrate`, each suite's
limits). A run's selection covers another's when it took every case the
other asks for: no suite or case filter, or the same; full, or quick as
the other; every variant of the other's. The run compared with by default
is the latest of the machine (and branch) whose selection covers this
run's, else the latest, so that a run of chosen suites is compared with the
latest run of every suite, not with a run of other suites after it; and
what a run lacks of another is gone only when it asked for it, else it is
outside its selection. A run recorded before runs kept their selection is
taken as the latest, as before, and its suites are not called gone.

What a case's counts depend on, then: its code and its iterations (above);
where its data and stack are, which the harness holds still for the main
thread: the environment, the program's path, its arguments (and on Linux
the working directory, as `PWD`) are on the stack above main's frame, and
`NBENCH_MAIN` places main's frame at one offset in a page (`nbench::entry`)
whatever they hold, so that a case whose work follows where its stack is
in a line or a page (a buffer aligned on the way) counts the same under
any of them (unplaced, one such case took four counts as the environment
grew by 16 bytes at a time, and cases of a real project moved by 7
instructions an operation with a period of 64 bytes). Address
randomization is off (setarch -R), so the heap and the mappings start
where they did. Not held: the stacks of threads (the harness's and a
case's own, each mapped where nothing of the process's size moves them),
what the program's own code places (a change of the code moves its
layout: that is a change of the code), and a program with a main of its
own, which calls `nbench::entry(argc, argv)` rather than `nbench::main` to
have it. On Windows the environment and the command line are not on the
stack; `nbench::entry` places the frame all the same (its variable
`alloca` probes the stack through MinGW's `___chkstk_ms`, of libgcc,
linked in).

What a run of a program may take before nbench kills it is set the same way
(`timeout` and `memory` in Config and Suite, a value or `{regex: value}`):

| option | a run is killed, and fails with this as its error |
|---|---|
| `--timeout 10m` | still running after this: "timed out after 600 s". A native program's run gets twenty times its wall time, at least five minutes, unless set; other suites' none; `0` for none |
| `--memory 4G` | using more memory than this, swap included (K, M, G, T are powers of 1024): "over the memory limit of 4 GiB" |

A run is a session of its own, so a timeout kills what it started too, and so
does stopping nbench. The memory limit is a cgroup's (`systemd-run --user
--scope`, cgroup v2): where there is none, a run with a memory limit stops
before it starts, as its results would not be of what was asked.

### Windows programs, from WSL

nbench in WSL runs a Native suite's Windows build (a MinGW-w64 build of the
harness, below) as it runs a Linux one: a program whose file is a Windows
image (`MZ`), where WSL's interop runs it, is one. WSL starts it on Windows,
outside WSL's Linux, so what reaches a Linux process does not reach it:

- taskset: the program pins itself to the CPUs the scheduler chose
  (`--cpus 4`); and setarch -R: its address randomization is its image's,
  so build it with `-Wl,--disable-dynamicbase` (its image and stack are then
  where they were the last time; the heap is not quite);
- a cgroup: a memory limit for its suite stops the run before it starts;
- the environment: a suite's or variant's variables reach it only as
  `WSLENV` names them.

A timeout kills it: killing the WSL process that started it ends it. It runs
from any path of WSL's (its working directory is then `\\wsl.localhost\...`)
or of Windows' (`/mnt/c/...`), and takes some 60 ms more to start. The CPU
numbers are WSL's, given to Windows as its own: WSL's virtual machine has as
many CPUs as Windows has logical processors (unless `.wslconfig` gives it
fewer), but its CPUs are not pinned to them, and its topology in /sys (cores,
caches) is the VM's, which says one cache of all; on a Ryzen 9 9950X both
number a core's two siblings alike (2k, 2k+1) and nbench's groups of eight
cores are the chiplets, but check your host's (Sysinternals coreinfo). The
VM's CPUs float over all of Windows', so a Linux program run beside a
Windows one may share its core: compare the two with `--serial`.

A run's directory (`build/nbench/reports/DATE-COMMIT/`, `-2`, `-3`... after
the name of a run of the same second; `latest` links the last full run) holds `report.md`, `report.html` (the explorer of that run),
`results.json` (aggregates, metric definitions, the run), `results.csv` (every
run) and `raw/` (every run's output). The markdown report gives the variants and
host, a summary, the **gaps** (cases where the reference's best is worse than
another variant's by more than the threshold and its own noise, with the
counters where it spends more), every suite by group and metric section, scaling
over `threads:N`, disagreements, warnings, noisy cases, failures and skipped
cases. A warning names what the config asks for and does not get: a `derive`
expression or a derivation's metric that no run of a variant has (a variant
whose parser does not give the key), so that a column of "–" says why.

### The explorer

`explorer.html` in the reports directory, rewritten after every run (and by
`nbench explore`), is one page of every run there. Every result is a variant in
a run, with **dimensions**: the run's `machine` (`--machine NAME`, the config's
`machine`, `NBENCH_MACHINE`, else the host's short name), `branch`, `commit` and
tags (`--tag governor=performance`), and the variant's name (`variant`), its
matrix cell (`compiler=clang++`) and its own `Variant(dims={...})`; `git:REF`
adds `ref`. The bar above the tabs picks the run, the run it is compared with
(by default the one before it), the scope (machine, branch, the last N runs,
quick runs), and how every number shows: its value, relative to what it is
compared with, or both. In each mode a number is tinted green where better
and red where worse, deeper the further off. A table sorts by a column's header:
a variant's column by its ratio to the reference (to the baseline in
Compare), whichever way the numbers show. A commit links to its page in the
repository: the `origin` remote's web page (GitHub, GitLab, Gitea, Bitbucket;
credentials in the remote are left out), or the config's
`commit_url="https://git.example/p/commit/{commit}"`; runs recorded before
take the latest run's. Answers of `nbench query --json` and the agent
interface give it as `commit_url`.

- **Overview**: one run: each suite's geometric means against the reference,
  the gaps (as many as there are, by suite and ratio), what changed past its
  noise since the run compared with, unsteady cases and failures.
- **Cases**: the suites and their cases on the left. A suite shows a metric of
  every case under every variant, and a curve along a case parameter (time
  along `threads` is scaling). A case shows every metric with each repetition,
  and a metric over the runs: each run's best, the range of its repetitions,
  and a band of the earlier runs give or take their noise, with the steps out of
  it marked. A run on the trend shows what changed from the run before it,
  whether the counters moved with the time (the code or the host), and the
  `nbench ab` command that settles it.
- **Compare**: one metric, its columns by one dimension (variant, compiler,
  machine, branch, commit, a tag, run, or a case parameter: `case threads` is
  scaling), one value of it the baseline (1×). Each row is a case with what
  is chosen under "Same in a row" the same across it, so a row compares only
  results that differ in the columns' dimension. By default what the variant
  is stays the same and what the run is (machine, branch, commit, tags) does
  not; each is a chip to switch. A value is the latest run's of its row and
  column; when they come from more than one run or machine, each can first be
  divided by its own run's reference, which cancels the drift between
  sessions and machines (the only way their times compare).
- **Runs**: every run with its dimensions, its variants and its failures.

The view is in the address (`#tab=compare&dim=compiler&...`), so a link shows it.
The results are packed in the page (columns of numbers, gzip, unpacked by the
browser), and it loads nothing from the network. `nbench export -o FILE` writes
the packed results alone. `nbench import PATH...` copies runs into the reports
directory: run directories, `results.json` files, or another reports directory
(another machine's, a CI artifact's), each once by its id, and rewrites the
explorer.

`nbench run --baseline latest` (or `previous`: the run `query changes`
would compare it with, or a report directory) lists what changed past
each metric's noise since then; `--fail-on error|regression` sets the exit status
for CI. `nbench diff A B [--pair OLD=NEW]` does the same for two reports.
The lines, in order: how many metrics changed (`against BASELINE (...): N
metrics changed past their noise: ...`); the baseline (`the baseline: run
ID, a quick run of COMMIT, 3 commits before it (HEAD)`: the same commit, N
commits before, or not before it, where the project is a git repository;
and whether it was asked for less than this run; then `skipped ID: its
gate failed` for each failed gate's run the choice left out); the changes of the
metrics `--fail-on regression` judges, every one, each with the noise it
moved past (`judged (instructions): 3 worse, 0 better, 0 other past their
noise`); what was not compared, by name (`not compared: 1 new, 2 gone, 1 of
other iterations`, then `new`, `gone` and `resized` lines, a resized case
with its iterations before and now and why it calibrated anew); then the 60
largest changes of every metric (all of them when every metric is judged);
and last `N worse of KEYS, which --fail-on regression judges`. A case or
suite gone is listed, not failed; `--fail-gone` fails it too.

### Questions

`nbench query WHAT` answers from the runs of the reports directory, as text or
`--json`: the same records an agent gets.

| WHAT | answers |
|---|---|
| `runs` | what has been measured: each run's id, date, commit, branch, machine, tags, variants, suites |
| `changes` | what moved past its noise from `--against` (default: the previous run on the machine, one that covers the run's selection first) to `--run`: worse, better, or changed (no better way), and cases that newly failed; what was not compared (`uncompared`: new, gone, resized); with the config, the changes of its `fail_metrics` first, every one (`judged`), and how the earlier run's commit stands to the later's (`relation`) |
| `gaps` | where a reference is behind the best variant compared with it, with the counters where it spends more |
| `case -s S -c C` | every metric of a case under every variant, against the reference, with repetitions and what stands out |
| `trend -s S -c C [-m M]` | a metric of a case over the runs, each with the range of its repetitions and the noise band of the runs before; steps out of it marked |
| `compare -s S [--dim D]` | a metric along a dimension against a baseline value, the others held equal |
| `explain -s S -c C` | why a metric moved: past its noise and its repetitions' spread or not; the code (instructions), layout or memory (cycles), or the host; and the `nbench ab` command that confirms it |

A run is named the same way everywhere: `latest`, `latest-full`, `previous`,
`-1`, `-2`... from the latest, an id or commit prefix, or `branch:NAME`,
`machine:NAME`. An answer names runs by id, and its `runs` gives each one's
date, commit, branch and machine once. Numbers are raw, with their `unit` and
which way is `better`; the reference's own value says `"reference": true` (a
baseline's `"base": true`) where the others give their `ratio`, so a ratio of
`null` is only one that cannot be (against 0). `explain`'s `real` is true or
false when the repetitions' spread is known, null when only each run's best
was kept. Every answer has `view`, the explorer page showing it, and lists are
limited (`--limit`, `--offset`) with their total.

### Agents

`nbench mcp` gives the same questions as tools of a Model Context Protocol
server (stdio, read-only), for an agent tracking a project's numbers. Each tool
is one of `runs`, `changes`, `gaps`, `case`, `trend`, `compare`, `explain`, with
the parameters above; it answers from the reports directory as it is at each
call, so runs made meanwhile are there. In Claude Code, from the project's root:

```sh
claude mcp add nbench -- nbench mcp            # or: -- uv run nbench mcp
```

or, for everyone working on the project, in its `.mcp.json`:

```json
{"mcpServers": {"nbench": {"command": "nbench", "args": ["mcp"]}}}
```

With `--allow-run` the agent can measure too: `start_run` and `start_ab` start
`nbench run` or `nbench ab` as a job in the background, `job` gives its state,
the end of its log and, when it is done, the run's id (to ask `changes` or
`gaps` of) or an ab's cases under each variant; `jobs` lists them and
`cancel_job` stops one. They build and run the project's code, so they are off
unless allowed. A job runs in a process of its own, which outlives the agent's
session, one at a time (two measurements at once disturb each other), and is
kept in the reports directory's `.jobs/`; `nbench jobs [ID]` shows them.

### CI

A build keeps its runs between builds as a history: a directory of run files
(`RUN.json.zst`, a run's `results.json` alone, a few to a hundred KB), or one
archive (`history.tar.zst`, its runs compressed as one stream, about half
that), which is what a CI artifact holds. Every command that reads runs reads
these too (`query --dir`, `explore --dir`, `mcp`, `run --baseline`).

```sh
nbench history add build/nbench/reports --to ci/history.tar.zst   # a run once, by its id
nbench history prune ci/history.tar.zst --days 365 --keep main --runs 1000
nbench run --baseline ci/history.tar.zst --baseline-run branch:main --fail-on regression
nbench explore --dir ci/history.tar.zst -o ci/explorer.html       # the last 200 runs
```

`--baseline-run` names a run as queries do (`branch:main`, a commit, whole or a
prefix, an id); without it, the latest run of this machine. A regression of
any metric fails `--fail-on regression`; `--fail-metrics instructions,phase/*`
(or the config's `fail_metrics`) judges only those, and every change is still
listed. A name that matches no metric is an error, not a filter that never
fails. `nbench query changes --metrics ...` and the agent interface's
`metrics` filter the same way. A run in a
detached checkout takes its branch from the CI (GitHub's and GitLab's
variables). Without `--baseline-run`, the baseline is the latest run of
this machine whose selection covers the run's, else the latest of this
machine, else the latest, of runs not of a failed gate; its cases run the
baseline's iterations.

`examples/github/bench.yml` is a GitHub Actions workflow: each build of the
kept branch (the default branch, or the repository variable `NBENCH_BRANCH`)
takes the previous build's `nbench-history` artifact, adds its run, prunes it
and keeps it again; a pull request compares its run with the kept branch's
latest, fails on a regression and keeps the explorer page of both. Times on a
shared runner move with whatever else it runs: a self-hosted runner, named by
`NBENCH_MACHINE`, gives comparable times; counts hold on any.

## The harness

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

### Protocol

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

## Tests

```sh
cmake -S . -B build && cmake --build build && ctest --test-dir build
PYTHONPATH=python python3 -m unittest discover -s python/tests
```

A build tree's tests check the form its options choose, and no other; CI
builds a tree of each (header-only, static, shared, freestanding static,
freestanding without perf, without perf):

```sh
cmake -S . -B build/static -DNBENCH_HEADER_ONLY=OFF && cmake --build build/static
ctest --test-dir build/static
```

`consumer` uses nbench as another project does (`cpp/tests/consumer`), by
`add_subdirectory` and `FetchContent`, header-only and static: it builds and
runs, installs nothing of nbench, registers none of its tests, and builds no
library nothing links. Only the header-only tree runs it.

`unit` tests the harness's C++ in its process (`cpp/tests/unit_*.cpp`), with
[ntest](https://github.com/romanpauk/ntest), nbench's sibling, which the
tests alone fetch (pinned; `-DFETCHCONTENT_SOURCE_DIR_NTEST=PATH` takes a
checkout instead): `Line`'s JSON (escapes, integers, reals of 15 digits,
nesting, lines longer than its buffer), `Context`, `Counters`' names and
specs and why one is refused or not counted, `Histogram`'s buckets and
quantiles, `Policy`, a run's `State` (its loop, fixed or calibrated, left
early, paused; operations, counts and values; failures), the case options
and names, the platform's text and CPU lists, and `nbench::main` of cases of
its own: `--list`, `--run`, `--filter`, the table, repetitions, threads, the
keys a case may not take, `--counter` and every usage error, its output
captured by pipes. Of every form, freestanding on Linux (x86_64, aarch64,
riscv64); header-only, `namespace detail`'s text and reserved keys too.

Hosted, `harness` builds the example with `-fno-exceptions -fno-rtti
-nostdlib++` and strict warnings, checks its undefined symbols (and the
library's, and that a shared one needs no C++ library) and counts its
allocations; `harness_counters` checks `--counter`; `harness_main` runs cases
of `nbench::main`'s main; `harness_abi_tag` (a library, with perf) that a
program compiled without perf does not link with it; `harness_no_perf`
(without perf) that the counters are said uncounted. Freestanding,
`freestanding` builds a program with hooks and runs it, counting with perf or,
without, by its hooks; `freestanding_linux` checks the one without the C
library (x86_64 and aarch64 Linux, with perf): no undefined symbol, perf's
counters, faults, memory and `--cpus`, and `freestanding_linux_counters` its
`--counter` as `harness_counters` does. Where `x86_64-w64-mingw32-g++` is
found, a hosted tree makes the example and `cpp/tests/protocol.cpp` for Windows
too (`build/windows/*.exe`, the example also after `<windows.h>`; a tree of a
library links the harness static), and `harness_windows` checks the example's
undefined symbols (and the harness's object's) and the DLLs it imports, and
runs it where the host runs Windows programs (WSL, Wine), else is skipped; the
Python tests run the Windows builds as they run the Linux ones, and `nbench
run` of them from WSL;
`python` runs the runner end to end on commands, a Python suite and the example,
checks the results packed in its pages, and runs the cases at the protocol's
edges of `cpp/tests/protocol.cpp`.

The development tools are pinned in `pyproject.toml` (the `dev` group; nbench
itself needs only the standard library):

```sh
uv sync --group dev
uv run ruff check python cpp/tests && uv run ruff format python cpp/tests   # lint, format
uv run mypy                       # types: the core (store, model, analysis,
                                  # query, history) annotated throughout
uv run coverage run -m unittest discover -s python/tests && uv run coverage combine \
  && uv run coverage report       # branches, nbench's own processes too; 80% at least
uv run pre-commit install         # the same before each commit
```

`overhead` measures nbench's own cost with nbench itself: `examples/overhead/bench.cpp`
is built twice, as a program of cases (`overhead/empty`, one mix per iteration,
64 mixes per iteration) and with the same loops without the harness
(`-DOVERHEAD_RAW`); `examples/overhead/nbench_conf.py` runs both as two suites,
"Through the harness" and "Without the harness", and reports their
instructions per operation. Run it with
`nbench run -C examples/overhead/nbench_conf.py` (or
`PYTHONPATH=python python3 -m nbench run -C examples/overhead/nbench_conf.py`).

`.github/workflows/ci.yml` runs all of these on changes and daily: the
harness's tests in a tree of each form, by GCC 14/15 and Clang 20/22 on Ubuntu
26.04 x86_64 and arm64, a MinGW-w64 cross build's Windows checks, and the
explorer's types, tests, build (the committed page must be what the source
builds) and browser tests.

## Inside

One reading of results, several front ends:

| module | |
|---|---|
| `store.py` | the reports directory: finding, loading (and upgrading) and importing runs |
| `model.py` | the runs as one model: runs, entries (a variant in a run, with its dimensions and reference), suites of cases, metric definitions |
| `analysis.py` | what is computed from it: noise, changes, gaps, explanations, noise bands, comparisons |
| `query.py` | the questions, answered as plain records; naming runs, `view` links |
| `cli.py`, `present.py` | `nbench query`, `diff`, `run --baseline` as text or JSON |
| `mcp.py` | `nbench mcp`: each question a tool, its schema from the query's signature |
| `jobs.py` | measurements started for an agent: `nbench run` or `ab` in a process of their own, kept in `.jobs/` |
| `report/` | report.md, and the explorer's data: the model packed (`dataset.py`) |
| `explorer/` | the explorer: `src/data/model.ts` reads the packed model, `src/analysis` holds the page's copy of the analysis' rules |

A metric's definition is the latest run's that defines it, for every run.

## The explorer's source

The page is an application in `explorer/` (TypeScript, Preact, Observable Plot),
built by Vite into one HTML file, `python/nbench/report/explorer.html`, which is
committed: nbench needs neither Node nor the network to write a page. The data
goes in its `nbench-data` slot.

```sh
cd explorer && npm ci
npm run dev        # http://localhost:5173/?fixture=nalloc: the fixtures in public/fixtures
npm run build      # type check, build, install into python/nbench/report/explorer.html
npm test           # the analysis, on the fixtures, against test/vectors.json
npx playwright install chromium-headless-shell && npm run e2e   # every view in a browser; screenshots in e2e/screens
```

A fixture is `nbench export -o explorer/public/fixtures/NAME.b64` of a reports
directory. `python3 python/tests/vectors.py` writes `explorer/test/vectors.json`: what
`python/nbench/analysis.py` computes from each fixture (changes, explanations, noise
bands, comparisons, flags), which the page's analysis must compute too. A test
fails when the file is not what the script writes, so a rule changed in one
language is changed in both. `src/data` unpacks the results into suites, cases and variants,
`src/analysis` is what is computed from them (changes, gaps, bands, comparisons),
`src/state` the view in the address and `src/ui` the tabs.

### Versions

Every run is kept the same way, small: `results.json` is compact JSON, each
value to six significant digits (a hundred times finer than the least noise of
any metric; the digits past it are noise, which no compression shrinks), and
the primary metric's median, worst, spread and noise are left out where its
every repetition is kept, which gives them back on loading. `nbench import`
keeps what it imports so too.

`results.json` carries `"schema"`, the version of its shape (`store.SCHEMA`);
the explorer's packed data carries its own (`dataset.SCHEMA`, which
`explorer/src/data/schema.ts` reads). What only adds, such as a key, a metric or a
field of a definition, keeps the version: readers ignore what they do not
know, and `store.fill` gives older documents what they lack (the page takes
added fields as optional). A change of shape or meaning raises it, with a step
in `store.STEPS` from the version before (a run's `selection`, `sizing`,
`gate` and `calibrated` were added so: a run without them is read as
recorded before them); `python/tests/schemas` keeps a document of
every version, and each must keep loading. A run of a newer version than
nbench reads is left out with a warning; data of another version than the page
reads is refused, saying to write the page again with `nbench explore`.
Answers of `nbench query --json` and of `nbench mcp` only gain fields.
