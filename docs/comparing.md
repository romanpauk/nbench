# Comparing variants and runs

nbench compares results at two levels. Within a run, each variant is
compared with the reference. Across runs, a new run is compared with a
baseline, an earlier run of the same benchmarks. Both comparisons use the
following definitions:

- A *variant* is a build or execution setup compared within a run, named
  with `-v NAME=VALUE`.
- The *reference* is the variant against which the other variants of a run
  are compared. It defaults to the first variant; `--reference` or the
  config's `reference` overrides it.
- A *baseline* is an earlier run against which a new run is compared.
- A *repetition* is one execution of a case under one variant.
- A *gate* is the exit status set by `--fail-on`, which fails a CI job when a
  run regresses.
- The *primary metric* of a suite ranks variants and repetitions. It
  defaults to the time per operation.

The examples use the project from the [README](../README.md#example). nbench
prints absolute paths; they are shortened here.

## Comparing variants

Every report compares the variants of its run with the reference. In
`report.md`, the reference's column contains absolute values and the other
columns contain ratios to the reference:

```
| case | base | new |
|---|---:|---:|
| `hash` | **1.30** | 1.72 |
```

Ratios are computed as value / reference, independent of the metric's better
direction. The best value of the primary metric in each row is set in bold.
With a config `matrix`, each variant is compared with the reference of its
own matrix cell. Matrices are described in [Configuration](configuration.md).

The report also lists gaps. A gap is a case in which the reference is worse
than another variant by more than the run's threshold, the metric's noise and
the reference's own noise. For each gap, the report lists the counters on
which the reference spends noticeably more per operation.

### nbench ab

Host speed can drift over the duration of a run. `nbench ab` measures only
the selected cases, one process at a time in interleaved order, and is
intended to confirm small differences between variants:

```
$ nbench ab -v base=git:main -v new=cmake: -c 'hash;sum/4096'
preparing base
preparing new
2 cases in 1 suites, 2 variants: 12 runs one at a time -> build/nbench/cache/ab/last

raw output: build/nbench/cache/ab/last
work/hash
  base           Time     1.27 ns/op  Cycles       7.00 /op  Instructions       14.0 /op  spread 3.5%
  new            Time     2.18 ns/op  Cycles      12.00 /op  Instructions       18.0 /op  x1.717  spread 1.7%
work/sum/4096
  base           Time    0.174 ns/op  Cycles      0.947 /op  Instructions       1.25 /op  spread 2.8%
  new            Time    0.172 ns/op  Cycles      0.946 /op  Instructions       1.25 /op  x0.988  spread 2.4%
```

`-c` takes a `;`-separated list of case names, or of suite and case names
joined with `/`. Each name must match a case exactly.

The order of the variants rotates with each repetition. `nbench ab` runs
three repetitions unless `-r` is given and prints the best repetition of each
variant. Each variant calibrates its own iteration count, because `ab`
compares times.

Each line shows the primary metric and the metrics listed in the config's
`ab_metrics`, which default to `cycles` and `instructions`. `x1.717` is the
primary metric relative to the first variant. `spread` is the amount by which
the worst repetition was worse than the best one.

`nbench ab` writes its results to `build/nbench/cache/ab/last`, replacing
them on each invocation. It exits with status 1 if a case fails or the
variants disagree. Of the options in
[Running](running.md#options-of-nbench-run), it accepts all except `-f`,
`--quick`, `--serial`, `--out` and `--threshold`. It accepts none of the
comparison options on this page.

## Comparing with a baseline

`--baseline` compares each case of a new run with an earlier run of it, its
baseline, and lists every metric that changed by more than its noise. The noise of a metric is the variation
expected between runs of the same program. It is taken from the metric's
definition, or from the run's threshold if the definition specifies none.
For the primary metric, it is at least the distance between the best and the
median repetition.

In the following example, the working tree adds another multiplication to
`mix()`. The run is compared with the previous run and fails if instructions
regress:

```
$ nbench run -v base=git:main -v new=cmake: --baseline previous --fail-on regression --fail-metrics instructions
preparing base
preparing new
8 cases run the iterations of run 0d12dab0d65040f69f6049076bd7e016
4 cases in 1 suites, 2 variants: 16 runs side by side -> build/nbench/reports/2026-12-17-222907-c786cd0

build/nbench/reports/2026-12-17-222907-c786cd0/report.md
build/nbench/reports/2026-12-17-222907-c786cd0/report.html
build/nbench/reports/explorer.html
against build/nbench/reports (2026-12-17 22:29 c786cd0 main ryzen): 58 metrics changed past their noise: 7 worse, 51 better, 0 other
the baseline: run 0d12dab0d65040f69f6049076bd7e016, a full run of c786cd0+, the same commit (c786cd0)
judged (instructions): 1 worse, 0 better, 0 other past their noise
  worse   work/hash [new] instructions: 18 -> 22 /op (+22%), past its noise of 3%
every metric, all 58 changes:
  worse   work/hash [new] cycles: 12.1 -> 17.0 /op (+41%)
  worse   work/hash [new] ns_per_op: 2.41 -> 3.15 ns/op (+31%)
  worse   work/hash [new] cpu_ns: 2.41 -> 3.15 ns/op (+31%)
  worse   work/hash [new] instructions: 18 -> 22 /op (+22%)
...
1 worse of instructions, which --fail-on regression judges
nbench: the gate failed: run 0255b5c333f34f5c96cb54120a831ab5 is not a baseline unless named (--baseline-run, or its directory)
```

The numerous changes in cache misses and times are caused by other load on
the host. Instructions per operation are stable, which is why the gate judges
only them.

After the report paths, the output consists of these parts:

1. A summary of the changes and, when every case was compared with one run,
   that run's date, commit, branch and machine.
2. The baseline line. It shows the baseline's id, whether it was a quick or a
   full run, its commit and the relation of that commit to the current one:
   `the same commit`, `N commits before it` or `not before it`. A `+` after
   the commit indicates uncommitted changes in its working tree. If a run
   named as the baseline selected fewer cases than this run, the line states
   so. When the cases were compared with several runs, the line
   `the baselines: of each case the latest run that holds it, N runs:` is
   followed by one such line for each run, with the number of cases compared
   with it. When no earlier run holds a case of this run, the line reads
   `the baselines: none, no earlier run holds a case of this run`.
3. One `skipped ID: its gate failed` line for each run that was excluded as a
   baseline of some case because its gate failed.
4. With `--fail-on regression`, or when judged metrics are named, every
   change of the judged metrics, each with the noise that it exceeded.
5. The cases that were not compared, grouped by reason. See
   [What is compared](#what-is-compared).
6. The largest changes of every metric, at most 60. This part is omitted when
   the gate judges every metric, because part 4 already lists them.
7. When `--fail-metrics` or the config's `fail_metrics` names the judged
   metrics, the number of them that regressed.

A case present in the baseline but absent from the new run is listed as
gone. It fails the gate only with `--fail-gone`.

### Options

These options of `nbench run` control the comparison with a baseline:

| Option | Default | Description |
|---|---|---|
| `--baseline previous\|latest\|PATH` | None. | Compare each case with its baseline. See [Choosing the baseline](#choosing-the-baseline). |
| `--baseline-run RUN` | See below. | The one run to use for every case when the baseline holds several runs. |
| `--fail-on never\|error\|regression` | `never` | When to exit with status 1. See [Gates](#gates). |
| `--fail-metrics KEY,...` | The config's `fail_metrics`, else every metric. | The metrics whose regression fails `--fail-on regression`. Patterns such as `phase/*` are allowed. |
| `--fail-gone` | Off. | Also fail `--fail-on regression` when a case or suite of the baseline is missing from the run. |
| `--calibrate` | Off. | Calibrate every case again instead of reusing the iteration counts of the baseline. |

### Choosing the baseline

`--baseline` accepts these values:

- `previous` takes the runs of the reports directory, and gives each case
  its own baseline by the rules below.
- `latest` is the run to which the `latest` link in the reports directory
  points. If the link does not exist, each case is compared with nothing. A run with
  `-s`, `-f`, `--case`, `--case-stdin`, `--quick` or `--out` does not move
  the link, so a run of some cases is compared with the latest run of all.
- A run directory, a `results.json` file or a run file from a history is used
  as is.
- A reports directory, a history directory or a history archive holds
  multiple runs. Each case gets its own baseline among them by the rules
  below, as with `previous`.

`--baseline-run` names one run within a baseline that holds multiple runs,
the baseline of every case. It accepts the run names of `nbench query`, such
as `branch:main`, a commit or a run id. See [Queries](querying.md).

Otherwise, the baseline of a case under a variant is the latest earlier run
that holds a result of it, without an error, under a variant of the same
name (or, when both runs have one variant each, under its only variant), of
these runs:

- Runs on the same machine. If no run was made on that machine, any run.
- Not a quick run when the new run is a full run.
- Not a run whose gate failed (see [Gates](#gates)).

The cases of one run can therefore compare with different runs. A run of a
few cases, as a build system or a checker makes it of the cases that its
changes affect, compares each case with the last run that measured it,
whichever other cases ran with it. A case that no earlier run holds has no
baseline: it is listed as `new` under `not compared`, its line of
`run --json` says `"compared": false`, and the gate does not judge it. Without
any earlier run, nbench runs, compares nothing and says so on the baseline
line.

A case absent from the new run is reported as gone when the latest earlier
run whose selection covers the new run's holds it. The *selection* of a run
records what it was asked to run: its `-s` and `-f` patterns, whether it was
quick and its variants. One run's selection covers another's if it requested
every case that the other requests, that is, if all of these conditions
hold:

- It has no suite filter, or the same one as the other run.
- It has no case filter, or the same one as the other run.
- It is a full run, or both runs are quick.
- It has every variant of the other run.

## Iteration counts

The per-operation counts of a case, such as instructions or cache misses,
include work that happens once per run of the case, such as the initial cache
fill or the lazy construction of an index. Dividing by the iteration count
amortizes that work, so per-operation counts are comparable only between
runs with the same iteration count.

Calibration derives the iteration count from the elapsed time, so the count
varies with the speed and load of the machine. Under load it can vary by an
order of magnitude, and per-operation counts can then shift by several
percent.

For this reason, a case reuses the iteration counts of the run that it is
compared with. That is its baseline if `--baseline` is given. Otherwise it is
the run that `nbench query changes` compares with: the latest run on the same
machine and branch that shares a suite with this run and whose gate did not
fail. A full run never takes the counts of a quick run. Among these runs,
nbench prefers the latest one whose selection covers this run's. The run
prints the source of its iteration counts, counting each case under each
variant:

```
8 cases run the iterations of run 138ba37f60d04418801720a9af436dc2
```

With baselines from several runs, the line names each of them, and the
run's metadata lists their ids under `sizing.from`.

A case calibrates again in these situations:

- The earlier run has no iteration count for it, because the case is new,
  failed there or belongs to a suite that does not calibrate, such as a
  Command or Python suite.
- The run limits of its suite changed on the command line, in the suite or
  in the config.
- Its earlier iteration count would now exceed its wall-clock limit, or take
  less than a tenth of its minimum time, because the speed of the code or the
  host changed.
- `--calibrate` is given.

A case with fixed iterations always runs its fixed count. Quick and full runs
share iteration counts, because a minimum time of `(full, quick)` is a single
setting. A quick run after a full run therefore uses the full run's counts,
provided they fit the quick run's wall-clock limit.

The run lists the cases that calibrated again, with the reason:

```
$ nbench run -v base=git:main -v new=cmake: -f hash --min-time 50ms --baseline previous
...
0 cases run the iterations of run b625703fd42841f7aa65efd770275aed, 2 calibrate anew
...
not compared: 2 of other iterations
  resized work/hash [base]: 7.68937e+07 iterations, now 3.94859e+07 (the limits of its suite changed since)
  resized work/hash [new]: 4.47629e+07 iterations, now 2.30085e+07 (the limits of its suite changed since)
```

`nbench ab` does not reuse iteration counts.

### What is compared

Per-operation counts are compared only between results with the same
iteration count. A case with a different count is still compared on values
that do not depend on it, such as memory and the program's own values, and is
listed as resized.

The harness uses the same loop for fixed and calibrated iteration counts.
Apart from the clock reads of calibration, both execute the same
instructions per iteration, so a calibrated run and a run with fixed
iterations yield comparable counts.

A multi-threaded case runs attempts with increasing iteration counts until
one has run long enough, and reports the last attempt, which ran warmed up.
With fixed iterations it runs a single attempt. Counts of work that each
thread performs once can then differ within normal noise.

## Gates

`--fail-on` determines when `nbench run` exits with status 1:

| Value | The run fails when |
|---|---|
| `never` | Never. This is the default, even when cases fail. |
| `error` | A case fails, or the variants disagree on a metric that the suite's `agree` lists. |
| `regression` | As with `error`, or a judged metric got worse than in the baseline by more than its noise. With `--fail-gone`, also when a case or suite of the baseline is gone. |

The judged metrics are those of `--fail-metrics`, else those of the config's
`fail_metrics`, else every metric. The other changes are still listed. A
metric name that matches no metric of the run's suites is an error, also in
a run of cases that do not report it. `nbench query changes
--metrics` and the agent interface accept the same names.

On a shared or loaded machine, times vary with the load. Judge counts such
as `instructions` there, as in the example above.

A run with `--fail-on error` or `--fail-on regression` records the gate's
decision in its `results.json`, under `gate` in its metadata: `fail_on`,
`failed`, and `against`, the ids of the runs that its cases were compared
with. A run whose
gate failed is not used as a baseline by default:

- `nbench query changes` skips it, and so does the choice of each case's
  baseline by `--baseline previous` or a reports directory or history given
  to `--baseline`.
- Later runs do not reuse its iteration counts.
- The explorer does not compare with it by default.
- The `latest` link is not moved to it.

A later run then reports it on the baseline line:

```
the baseline: run 0d12dab0d65040f69f6049076bd7e016, a full run of c786cd0+, the same commit (c786cd0)
skipped 0255b5c333f34f5c96cb54120a831ab5: its gate failed
```

A run whose gate failed is still used when named explicitly: with
`--baseline-run ID`, with its directory as `--baseline` or with `--against
ID` in `nbench query`. A later run without a gate, or with a gate that
passed, becomes a baseline as usual.

## nbench diff

`nbench diff BASE NEW` compares two stored runs. Each argument is a run
directory, a `results.json` file or a run file from a history. The output has
the same parts as that of `--baseline`:

```
$ nbench diff build/nbench/reports/2026-12-17-222901-c786cd0 build/nbench/reports/2026-12-17-222907-c786cd0 --fail-on regression --fail-metrics instructions --limit 5
58 metrics changed past their noise: 7 worse, 51 better, 0 other
judged (instructions): 1 worse, 0 better, 0 other past their noise
  worse   work/hash [new] instructions: 18 -> 22 /op (+22%), past its noise of 3%
every metric, the 5 largest of 58 changes:
  worse   work/hash [new] cycles: 12.1 -> 17.0 /op (+41%)
  worse   work/hash [new] ns_per_op: 2.41 -> 3.15 ns/op (+31%)
  worse   work/hash [new] cpu_ns: 2.41 -> 3.15 ns/op (+31%)
  worse   work/hash [new] instructions: 18 -> 22 /op (+22%)
  worse   work/sum/65536 [base] rss_mb: 4.13 -> 4.27 MB (+3.5%)
1 worse of instructions
```

By default, each variant is compared with the variant of the same name.
`--pair OLD=NEW` compares variant `OLD` of `BASE` with variant `NEW` of `NEW`
instead and can be repeated. With the same run on both sides, it compares two
variants of one run:

```
$ nbench diff build/nbench/reports/latest build/nbench/reports/latest --pair base=new
2 metrics changed past their noise: 1 worse, 1 better, 0 other
not compared: 4 of other iterations
  resized work/hash [new]: 7.68937e+07 iterations, now 4.47629e+07
  resized work/sum/64 [new]: 2.50133e+07 iterations, now 2.48543e+07
  resized work/sum/4096 [new]: 138443 iterations, now 138757
  resized work/sum/65536 [new]: 8253 iterations, now 8238
every metric, all 2 changes:
  worse   work/sum/4096 [base -> new] off_cpu: 0.000235 -> 0.000346 share of wall time (+47%)
  better  work/sum/65536 [base -> new] off_cpu: 0.000411 -> 0 share of wall time (-100%)
```

Each variant calibrates independently, so the two variants ran different
iteration counts and their per-operation counts are not compared.

| Option | Default | Description |
|---|---|---|
| `--pair OLD=NEW` | Variants with the same name. | Compare variant `OLD` of `BASE` with variant `NEW` of `NEW`. |
| `--threshold FRACTION` | The threshold recorded in `NEW`. | The noise of metrics whose definition gives none. |
| `--limit N` | 200 | List at most the `N` largest changes of every metric. |
| `--fail-on never\|regression` | `never` | With `regression`, exit with status 1 when a judged metric got worse. |
| `--fail-metrics KEY,...` | Every metric. | The metrics that `--fail-on regression` judges. `nbench diff` does not read the config, so `fail_metrics` does not apply. |
| `--fail-gone` | Off. | Also fail when a case or suite of `BASE` is missing from `NEW`. |

`nbench diff` does not fail because a case failed. `nbench query changes`
compares runs by name instead of by path; see [Queries](querying.md).
