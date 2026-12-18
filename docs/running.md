# Running benchmarks

[Configuration](configuration.md) describes `nbench_conf.py`, the file that
these commands read.

## Running a benchmark

`nbench run` runs every suite of the config under each variant and writes a
report. A suite is a set of cases measured the same way, typically the cases
of one benchmark program. A variant is a build or execution setup compared
within a run. Each variant is named with `-v NAME=VALUE`:

```sh
nbench run -v old=build-a -v new=build-b         # two existing builds
nbench run -v base=git:main -v new=cmake:        # a commit and the working tree, built by nbench
nbench run                                       # the config's default variants
```

`git:REF` and `cmake:OPTIONS` build the variant with the config's build
steps. Any other value is passed to the config's variant function or
substituted for `{build}` in the suite's commands. Without `-v`, nbench uses
the config's `default_variants`. Variants are described in detail in
[Configuration](configuration.md).

The reference is the first variant unless `--reference` or the config's
`reference` names another one. The report compares every other variant with
the reference.

`nbench list` prints the cases that each suite would run, without running
them. The placement of each case is shown in brackets; placements are
described in [Execution model](#execution-model):

```
$ nbench list -v main=build
work (native, 4 cases, primary ns_per_op): main
  hash [core]
  sum/64 [core]
  sum/4096 [core]
  sum/65536 [core]
```

`-s REGEX` selects the suites whose names match. `-f REGEX` selects the cases
whose name, or suite name and case name joined with `/`, matches. `--quick`
runs only the cases that each suite declares as quick and uses the config's
`quick_repetitions`. `nbench list` accepts the same options.

```sh
nbench run --quick -f 'larson|rolling'
nbench run -s alloc -f 'threads:4$'
```

`--case NAME` selects the case of exactly this name, given as the case name
or as the suite name and case name joined with `/`. It can be repeated.
`--case-stdin` reads such names from standard input, one per line; a `\r`
before the newline is ignored and empty lines are skipped. The names need no
escaping. A name that matches no case of the selected suites is an error
that names it, and no case runs. `--case` and `--case-stdin` can be
combined with each other but not with `-f`:

```sh
nbench run --case work/hash --case 'work/sum/4096'
printf 'work/hash\nlatency/latency\n' | nbench run --case-stdin
```

The run records the names as the case filter `^(NAME|NAME...)$` of its
selection, with the names sorted, so two runs of the same names have the
same selection. With `--baseline previous`, each case is compared with the
last run that measured it, whichever cases ran with it. See
[Choosing the baseline](comparing.md#choosing-the-baseline).

## Commands

| Command | Description |
|---|---|
| `nbench run` | Runs the selected suites under each variant and writes a report. |
| `nbench ab -c CASES` | Runs a few cases one process at a time in interleaved order and prints the results. See [Comparing](comparing.md#nbench-ab). |
| `nbench list` | Prints the cases that each suite would run and where they would run; with `--json`, the program and source location of each. |
| `nbench report DIR` | Writes `report.md` and `report.html` of a run directory again from its `results.json`. |
| `nbench diff BASE NEW` | Prints what changed between two runs. See [Comparing](comparing.md#nbench-diff). |
| `nbench explore` | Writes `explorer.html`, a page with every run of a reports directory or history. See [The explorer](explorer.md). |
| `nbench import PATH...` | Copies runs from other machines or from CI into the reports directory. See [CI](ci.md#importing-and-exporting-runs). |
| `nbench export PATH -o FILE` | Writes the explorer's packed data of a run, a reports directory or a history to a file. See [CI](ci.md#importing-and-exporting-runs). |
| `nbench history add` | Adds runs to a history directory or archive. See [CI](ci.md#histories). |
| `nbench history prune` | Removes old runs from a history directory or archive. See [CI](ci.md#histories). |
| `nbench query WHAT` | Answers questions about stored runs, as text or JSON. See [Queries](querying.md). |
| `nbench mcp` | Serves the questions of `nbench query` to agents over the Model Context Protocol. See [Queries](querying.md). |
| `nbench jobs [ID]` | Lists, shows or cancels the measurements that `nbench mcp --allow-run` started. See [Queries](querying.md). |

`nbench COMMAND --help` lists the options of each command. `nbench report`
also accepts `--threshold`, the fraction by which the reference must be worse
before the report lists a gap.

## Options of nbench run

`nbench run`, `nbench ab` and `nbench list` share most of these options.
Options specific to comparisons are described in
[Comparing](comparing.md#options).

| Option | Default | Description |
|---|---|---|
| `-C`, `--config FILE` | `nbench_conf.py` or `benchmarks/nbench_conf.py` | The config file. nbench searches the current directory and its parents up to the root of the Git repository. |
| `-v`, `--variant NAME=VALUE` | The config's `default_variants`. | A variant to run. Repeat the option for each variant. |
| `--reference NAME` | The config's `reference`, else the first variant. | The variant that the others are compared with. |
| `-s`, `--suite REGEX` | All suites. | Run only the suites whose names match. |
| `-f`, `--filter REGEX` | All cases. | Run only the cases whose names match. Not in `nbench ab`. |
| `--case NAME` | All cases. | Run only the case of exactly this name or suite/name. Repeat the option for each case. Not with `-f`, not in `nbench ab`. |
| `--case-stdin` | Off. | Also run the cases named on standard input, one per line, as with `--case`. Not in `nbench ab`. |
| `--quick` | Off. | Run the suites' quick cases with the config's `quick_repetitions`. Not in `nbench ab`. |
| `-r`, `--repetitions N` | The config's `repetitions`, which is 2. In `nbench ab`, 3. | Run each case `N` times under each variant. This replaces the suites' own counts. |
| `--serial` | Off. | Run one process at a time. Only in `nbench run`. |
| `--cpus LIST` | The CPUs that nbench may use. | Use only these CPUs. The list has the form that `taskset -c` takes, such as `0-7,16-23`. |
| `--out DIR` | A new directory in the reports directory. | Write the run to this directory. Only in `nbench run`. |
| `--threshold FRACTION` | The config's `threshold`, which is 0.03. | A gap must be larger than this fraction. It is also the noise of metrics whose definition gives none. Only in `nbench run`. |
| `--machine NAME` | The config's `machine`, else `NBENCH_MACHINE`, else the host name. | The name of the machine in the results. Runs are compared with runs of the same machine. |
| `--tag KEY=VALUE` | None. | Record a dimension of the run, such as `governor=performance`. Repeat the option for each tag. |
| `--json` | Off. | Print JSON lines instead of text. See [Output for tools](#output-for-tools). Only in `nbench run` and `nbench list`. |

The options in [Run limits](#run-limits) and
[Timeouts and memory limits](#timeouts-and-memory-limits) also apply to all
three commands.

A run that `--out` writes outside the reports directory does not appear on
the explorer page. A run with `-s`, `-f`, `--case`, `--case-stdin`,
`--quick` or `--out` does not update the `latest` link, and neither does a
run whose gate failed.

## Output for tools

A tool that runs selected cases, such as a build system or a checker, lists
the cases with `nbench list --json`, runs some of them by name with
`--case` or `--case-stdin` and reads each case's outcome with
`nbench run --json`. Each prints one JSON object per line. Objects gain
fields over time; readers ignore fields they do not know.

### nbench list --json

`nbench list --json` prints one line for each case under each variant that
has it, in the order of the text listing, and then one line for each case,
suite or variant that is skipped. The paths in this example are shortened:

```
$ nbench list -v main=build --json
{"suite":"work","case":"hash","name":"work/hash","variant":"main","program":"/src/build/nbench_example","file":"/src/examples/minimal/bench.cpp","line":28}
{"suite":"work","case":"sum/64","name":"work/sum/64","variant":"main","program":"/src/build/nbench_example","file":"/src/examples/minimal/bench.cpp","line":47}
...
{"suite":"latency","case":"latency","name":"latency/latency","variant":"main","program":"/src/build/nbench_example","file":"/src/examples/minimal/bench.cpp","line":72}
```

| Field | Description |
|---|---|
| `suite` | The suite. |
| `case` | The case name. |
| `name` | The suite and case name joined with `/`, which `--case` selects exactly. |
| `variant` | The variant under which the case is listed. |
| `program` | The absolute path of the program that runs the case, for `Native` and `GoogleBenchmark` suites. Absent for other suites. |
| `file`, `line` | Where the case is registered, where the suite gives it: for a `Native` suite, the [source location](writing-benchmarks.md#source-locations) that the program's `--list` reports, as the compiler wrote `__FILE__`; for a `Python` suite, the definition of its measure function. Absent for the other suites. |

A skipped case, suite or variant is a line `{"skipped": {"suite": SUITE,
"case": CASE, "variant": VARIANT, "reason": TEXT}}`; `case` is `*` for a
whole suite. Listing runs no case. It prepares the variants as `nbench run`
does, which builds `git:REF` and `cmake:OPTIONS` variants.

### nbench run --json

`nbench run --json` prints the lines of each case of the run when the run
has finished, followed by one summary line. The text output, including the
report paths and the comparison with the baseline, goes to standard error.
For each case, the run prints one line for each failure of the case, then
one end line:

```
$ nbench run -v base=git:main -v new=cmake: --baseline previous --fail-on regression --fail-metrics instructions --json
{"failure":"work/hash","variant":"new","text":"work/hash [new] instructions: 18 -> 22 /op (+22%), past its noise of 3%","metric":"instructions","was":18,"now":22,"change":0.222222,"noise":0.03,"file":"/src/examples/minimal/bench.cpp","line":28}
{"end":"work/hash","suite":"work","case":"hash","outcome":"failed","compared":true,"against":["0d12dab0d65040f69f6049076bd7e016"]}
{"end":"work/sum/64","suite":"work","case":"sum/64","outcome":"passed","compared":true,"against":["0d12dab0d65040f69f6049076bd7e016"]}
...
{"run":"0255b5c333f34f5c96cb54120a831ab5","out":"/src/build/nbench/reports/2026-12-17-222907-c786cd0","against":["0d12dab0d65040f69f6049076bd7e016"],"cases":9,"passed":8,"failed":1,"gone":0,"status":1}
```

A failure line has `failure`, the suite and case name, and `text`, a line
of nbench's text output. These fail a case:

- An error of the case under a variant, with `variant`. The text is
  `SUITE/CASE [VARIANT] error: TEXT`.
- Variants that disagree on a key of the suite's `agree`. The text names
  the key and the values of each variant.
- With `--fail-on regression`, a judged metric that got worse than in the
  baseline by more than its noise, with `variant`, `metric`, `was`, `now`,
  `change` and `noise` as in [`query changes`](querying.md#json-answers).
  Without `--fail-on regression`, a worse metric fails no case.

The errors and changes of a case's sub-cases, such as `latency/mix`, are
failures of the case. A failure line also has `file` and `line`, the
case's source location under its variant (under the reference for a
disagreement), where `nbench list --json` gives one.

The end line has `end`, the suite and case name, `suite`, `case` and
`outcome`, which is `failed` if the case has a failure line and `passed`
otherwise. With `--baseline`, it also has `against`, the ids of the runs
that the case was compared with under its variants (its baselines, see
[Choosing the baseline](comparing.md#choosing-the-baseline)), and
`compared`, which is `false` when no earlier run holds the case: it was
compared with nothing, and no regression of it can fail the gate. The
summary line has `run`, the id of the run, `out`, its directory, `against`,
with `--baseline`, the ids of the runs that its cases were compared with, the counts
`cases`, `passed` and `failed`, `gone`, the number of cases and suites of
the baseline that are gone, and `status`, the exit status of `nbench run`.
With `--fail-gone`, gone cases fail the run but no case of it.

## Execution model

Every repetition of a case under a variant runs in a new process. A
repetition is one execution of a case under one variant. nbench queues the
repetitions of a case under all variants before those of the next case, and
rotates the order of the variants with each repetition so that no variant
always runs first.

Each process is pinned to its CPUs with `taskset` and runs with ASLR disabled
through `setarch -R`, so that the heap and the memory mappings start at the
same addresses in every run. Both tools are used only when they are
installed.

Processes run concurrently on separate physical cores. nbench groups cores
by shared last-level cache and assigns each case one of three placements:

- `core` places a single-threaded case on one physical core. Other
  single-threaded cases can run in the same cache group, but nbench occupies
  at most half of the group's cores at a time, so that neighbouring cases
  leave each other some cache capacity and memory bandwidth.
- `group` gives a multi-threaded case an entire cache group. No other case
  runs in that group concurrently.
- `alone` gives a case the entire machine. Cases with more threads than the
  largest cache group has cores receive this placement.

nbench runs all `core` cases first, then all `group` cases and then all
`alone` cases. A suite's `alone` option is a regular expression matching
cases that always run alone, and its `placement` option sets one placement
for all its cases. If the system reports a single last-level cache for more
than eight cores, as virtual machines often do, nbench assumes groups of
eight cores.

`--serial` runs one process at a time. It is intended for cases that disturb
each other even on separate cores, such as cases that share memory bandwidth
or a device.

`--in-process` runs all repetitions of a case sequentially in one process of
a native program. By default, each repetition runs in its own process,
interleaved with the other variants. The suite option `in_process` has the
same effect for one suite.

## Run limits

A Native suite runs each case until it has run long enough and determines
the iteration count required for that. This process is called calibration.
A Google Benchmark suite does the same through Google Benchmark's own
options. The following options define when a case has run long enough:

| Option | Default | Description |
|---|---|---|
| `--min-time TIME` | The config's `min_time`, which is `0.1s`. | The case runs at least this long, not counting time when it is paused. |
| `--max-wall TIME` | Ten times the minimum time. | The case stops after this much wall-clock time, including time when it is paused. |
| `--min-iterations N` | None. | The case stops after `N` iterations, however long they took. |
| `--stable FRACTION` | None. | The case stops when two consecutive spans of at least 1 ms agree on the time per iteration within this fraction, such as `2%` or `0.1%`. |
| `--iterations N` | None. | Every case runs exactly `N` iterations, without calibration. |
| `--budget TIME` | None. | All processes of the run together take about this long. |

Times accept the suffixes `ns`, `us`, `ms`, `s`, `m` and `h`, as in `500ms`
or `10m`. A number without a suffix is in seconds.

A case stops at whichever of the minimum time, the minimum iterations, the
stability criterion or the wall-clock limit it reaches first. The wall-clock
limit matters for cases that pause the timer for setup work, because the
minimum time does not count paused time.

`--min-iterations` is suited to comparisons of counts such as instructions.
Counts are accurate after a short run, so the case does not need to run for
the full minimum time.

`--stable` compares spans within the loop of a single-threaded case. A
multi-threaded case runs in attempts of increasing iteration counts, and
`--stable` compares consecutive attempts.

With `--iterations`, the other limits do not apply and nbench passes no limit
options to the program. A suite or a harness case can also fix its
iterations.

`--budget` divides the given time among the processes of the run. Each
process receives a share of the core time equal to the budget multiplied by
the number of cores and divided by the number of processes. nbench uses half
of the share as the minimum time and 80% of it as the wall-clock limit. A
`--min-time` or `--max-wall` given on the command line takes precedence.
nbench prints the computed minimum time:

```
$ nbench run -v main=build --budget 2s
budget 2s: 8 runs on 16 cores, 2000.0 ms each
...
```

Each limit can be set on the command line, in a suite or in the config. A
suite's setting overrides the config's, and the command line overrides both.
In a suite or the config, `min_time` can also be a pair `(full, quick)`,
with one time for full runs and one for `--quick` runs. Several settings can
depend on the case name through `{regex: value}`. See
[Configuration](configuration.md).

Only Native suites use all of these limits. A Google Benchmark suite uses the
minimum time, the minimum iterations and fixed iterations. A Command,
Programs or Python suite runs each case once per repetition, regardless of
its duration.

When a run is compared with an earlier run, its cases run the iteration
counts of that run instead of calibrating again.
[Comparing](comparing.md#iteration-counts) explains the rationale and the
conditions under which nbench calibrates anyway. `--calibrate` forces every
case to calibrate again.

## Timeouts and memory limits

| Option | Default | Description |
|---|---|---|
| `--timeout TIME` | See below. | Kill a process that is still running after this time. `0` turns the timeout off. |
| `--memory SIZE` | None. | Kill a process that uses more memory than this, including swap. `0` turns the limit off. |

A process that times out fails its repetition with `timed out after 600 s`.
A process that exceeds the memory limit fails its repetition with `over the
memory limit of 4 GiB`. The other cases of the run continue.

A process of a Native suite has a timeout even if none is set. The default is
twenty times the wall-clock limit multiplied by the number of repetitions
that the process runs, and at least five minutes. A case with fixed
iterations has no default timeout, and neither do the other kinds of suites.

Sizes accept the suffixes `K`, `M`, `G` and `T`, which are powers of 1024.
`4G` is 4 GiB.

`timeout` and `memory` can also be set in the config or a suite, as a single
value or as `{regex: value}` by case name. They follow the same precedence as
the run limits.

Each process runs in its own session, so a timeout also kills the processes
that the case started. The memory limit places each process in its own
cgroup through `systemd-run --user --scope`, which requires the systemd user
manager and cgroup v2. If nbench cannot create such a cgroup, a run with a
memory limit stops with an error before any case runs. `--memory 0` then
runs it without the limit.

## Environment and stack placement

The counts of a case, such as instructions per operation, depend on its code
and iteration count. They can also depend on the alignment of its data and
stack relative to cache lines and pages. A stack buffer that the case aligns,
or two accesses 4 KiB apart, can take different paths depending
on the stack address.

On Linux, the environment, the program path and the arguments are stored on
the stack above the frame of `main`. Their size therefore shifts every frame
of the main thread. The environment includes `PWD`, so the length of the
working directory's path also has an effect.

`NBENCH_MAIN` places the frame of `main` at a fixed offset within a page
through `nbench::entry`, independent of what lies above it. With ASLR
disabled, the main thread's stack addresses then do not depend on the
environment, the path or the arguments. A program that defines its own
`main` must call `nbench::entry(argc, argv)` instead of `nbench::main` to
obtain the same placement. [examples/environment](../examples/environment/)
measures how counts change with the size of the environment, with and
without this placement.

This placement covers only the main thread. The stacks of threads started by
the harness or by a case are mapped at addresses that can move with the
layout of the process. The layout of memory managed by the program's own code
also changes when that code changes, which is a change in the code under
test.

## The run directory

Each run has its own directory in the reports directory, which is
`build/nbench/reports` under the repository root unless the config's
`reports` specifies otherwise. The directory name consists of the date, time
and commit, as in `2026-12-17-222855-c786cd0`. A quick run has the suffix
`-quick`. When two runs would receive the same name, the second receives the
suffix `-2`, the third `-3` and so on.

A run directory contains these files:

| File | Contents |
|---|---|
| `report.md` | The report: the variants, the host, a summary, gaps, a table per suite and group of metrics, thread scaling, disagreements, warnings, noisy cases, failures and skipped cases. |
| `report.html` | The explorer page for this run. |
| `results.json` | The aggregated results, the metric definitions and the run's metadata. The other commands read the run from this file. |
| `results.csv` | Every repetition of every case, one row each. |
| `raw/` | The output of every process, in one file per process under `raw/SUITE/`, named after the variant, the repetition and the case. |
| `prepare.log` | The output of the steps that built the variants, if any. |

The reports directory also contains `explorer.html`, which shows every run,
and `latest`, a link to the latest complete run.

A gap is a case in which the reference is worse than another variant by more
than the threshold, the metric's noise and the reference's own noise. For
each gap, the report lists the counters that account for the additional
work. See [Comparing](comparing.md#comparing-variants).

A warning names a requirement of the config that a run did not meet. A
`derive` expression or a derived metric may need a value that no run of a
variant reports, because its parser does not produce that key. The warning
then explains why a column has no values.

## Windows programs from WSL

Under WSL, nbench can run a Windows build of a Native suite's program, such
as a MinGW-w64 build of [the harness](building.md). A program whose file
starts with `MZ` is treated as a Windows image and started through WSL
interop. The program can reside on the WSL file system or on a Windows drive
such as `/mnt/c/...`.

Windows starts the process outside of Linux, so some Linux mechanisms do not
apply to it:

- `taskset` cannot pin the process. nbench passes the CPUs to the program
  with `--cpus`, and the program sets its own affinity.
- `setarch -R` has no effect. Link the program with
  `-Wl,--disable-dynamicbase` so that the image and the stack remain at fixed
  addresses. The heap layout can still vary.
- A cgroup cannot limit its memory. A run with a memory limit stops with an
  error before any case runs.
- Only the environment variables listed in `WSLENV` reach the program.

A timeout kills the WSL process that started the Windows process. When the
program resides on the WSL file system, its working directory appears to it
as a `\\wsl.localhost\...` path.

The CPU numbers that nbench sees are those of the WSL virtual machine, which
exposes each Windows logical processor as a CPU unless `.wslconfig` limits
them. These virtual CPUs are not pinned to physical ones, and `/sys` reports
a single cache for all of them. Verify the actual topology on the host, for
example with Sysinternals `coreinfo`, before relying on nbench's cache
groups. A Linux program running alongside a Windows program can be scheduled
on the same physical core, so use `--serial` when comparing them.
