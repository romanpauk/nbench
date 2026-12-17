# Querying results

`nbench query` answers questions about the runs in a reports directory:
which metrics changed since the previous run, where the reference variant
is behind, how a metric developed over time and why it moved. `nbench mcp`
exposes the same questions to agents over MCP.

The examples on this page are taken from three runs of the
[minimal example](configuration.md#a-complete-example) with two builds,
`a` and `b`. Paths in the output are shortened.

## Usage

`changes` reports the metrics that moved since the previous run:

```
$ nbench query changes
fc795da2ae4d43cfa5c2a96da3807a2e (2026-12-17 22:28 5790131 ryzen) against 0dd2e5b9facd4eb284a324cc14fde4cb (2026-12-17 22:28 5790131 ryzen)
105 metrics changed past their noise: 48 worse, 57 better, 0 other
0dd2e5b9facd4eb284a324cc14fde4cb is of the same commit
  worse   latency/latency/mix [a] max_ns: 3.34 -> 1,351 µs (+40342%)
  worse   work/hash [a] dtlb_misses: 0.000003 -> 0.000008 /op (+172%)
  worse   latency/latency/mix [a] p9999_ns: 81.6 -> 208.1 ns (+155%)
  worse   work/sum/4096 [a] off_cpu: 0.191 -> 0.475 share of wall time (+148%)
  ...
  better  latency/latency [b] off_cpu: 0.466 -> 0 share of wall time (-100%)
  better  latency/latency/mix [b] max_ns: 10,737,400 -> 340 ns (-100%)
  ... 55 more (--offset 50)
build/nbench/reports/explorer.html#run=fc795da2ae4d43cfa5c2a96da3807a2e&vs=0dd2e5b9facd4eb284a324cc14fde4cb
```

The header names the two runs, counts the changes and states how the
commits of the runs relate. Each subsequent line is one metric of one case
under one variant, with its earlier value, its current value and the
relative change. The last line is the [explorer](explorer.md) view of the
same comparison.

These runs were made on a loaded machine, so many metrics moved without a
code change. [`explain`](#explain) distinguishes such changes from real
ones.

`nbench query` reads the reports directory of the config it finds, as
`nbench run` does. `--dir DIR` reads another reports directory and requires
no config.

## Naming runs

Every option that takes a run accepts these names:

| Name | Run |
|---|---|
| `latest` | The latest run. |
| `latest-full` | The latest run that was not `--quick`. |
| `previous` | The default comparison run: the latest earlier run on the same machine and branch that covers the same cases. A full run is never compared with a quick run, and runs whose gate failed are skipped. |
| `-1`, `-2`, ... | Runs counted back from the latest. `-1` is the latest run and `-2` the one before it. |
| `ID` | A run's id, or a unique prefix of it. |
| `COMMIT` | The latest run of a commit, given by a prefix of its hash. |
| `branch:NAME` | The latest run on a branch. |
| `machine:NAME` | The latest run on a machine. |
| `branch:NAME,machine:NAME` | The latest run on a branch and machine. |

`-r` or `--run` selects the run a question is about. It defaults to
`latest` for `changes` and `gaps`, and to the latest run that has the case
for `case` and `explain`. `-a` or `--against` selects the comparison run
and defaults to `previous`.

## Questions

### runs

`runs` lists the measured runs, latest first, with their id, date, commit,
branch, machine and variants:

```
$ nbench query runs
fc795da2ae4d43cfa5c2a96da3807a2e  2026-12-17 22:28  5790131  master  ryzen  a, b
0dd2e5b9facd4eb284a324cc14fde4cb  2026-12-17 22:28  5790131  master  ryzen  a, b
37fc7b3413a94695bb6d3cae338305df  2026-12-17 22:28  5790131  master  ryzen  a, b
```

`--machine`, `--branch` and `--last N` filter the list. `--no-quick`
excludes quick runs.

### changes

`changes` lists the metrics that moved past their noise from the run
`--against` to the run `--run`. Each change has the verdict `worse`,
`better` or `changed`; a metric without a better direction gets `changed`.
Cases that failed in the later run but not in the earlier one are listed as
well. Changes are sorted worse first, then by magnitude.

`--verdict` filters by verdict. `--metrics` filters by a comma-separated
list of metric keys or patterns and excludes failures. `-s` filters by
suite:

```
$ nbench query changes -r -1 -a -3 --metrics ns_per_op --verdict worse --limit 3
fc795da2ae4d43cfa5c2a96da3807a2e (2026-12-17 22:28 5790131 ryzen) against 37fc7b3413a94695bb6d3cae338305df (2026-12-17 22:28 5790131 ryzen)
11 metrics changed past their noise: 5 worse, 6 better, 0 other
37fc7b3413a94695bb6d3cae338305df is of the same commit
  worse   latency/latency [a] ns_per_op: 20.8 -> 47.2 ns/op (+127%)
  worse   work/sum/4096 [a] ns_per_op: 0.279 -> 0.384 ns/op (+38%)
  worse   work/own/threads:4 [b] ns_per_op: 301 -> 359 ns/op (+19%)
  ... 2 more (--offset 3)
build/nbench/reports/explorer.html#run=fc795da2ae4d43cfa5c2a96da3807a2e&vs=37fc7b3413a94695bb6d3cae338305df
```

`changes` also reports the cases it did not compare. A case is `new` when
only the later run has it and `gone` when only the earlier run has it. A
case is `resized` when the two runs ran it with different iteration counts,
so its per-operation counts are not comparable.
[Comparing runs](comparing.md) explains the role of iteration counts.

When nbench finds the project's config, the answer has two additional
parts. The line after the summary, `relation` in JSON, states how the
commits of the two runs relate, such as `the same commit`. If the config
sets `fail_metrics`, `judged` lists every change of those metrics, first
and unabridged, as a `--fail-on regression` gate would judge them.

### gaps

`gaps` lists the cases where the reference variant is behind the best other
variant by more than the noise threshold and the metric's noise, largest
first:

```
$ nbench query gaps
fc795da2ae4d43cfa5c2a96da3807a2e (2026-12-17 22:28 5790131 ryzen): 3 gaps
    1.17x  work/hash: a 3.22 vs b 2.74 ns/op
    1.15x  work/parallel/threads:2: a 1.74 vs b 1.51 ns/op
    1.06x  work/parallel/threads:4: a 1.57 vs b 1.48 ns/op
build/nbench/reports/explorer.html#run=fc795da2ae4d43cfa5c2a96da3807a2e
```

A gap is measured on the suite's primary metric. In JSON, each gap also
lists the counters on which the reference spends more. `--min-ratio 1.1`
restricts the list to gaps of at least 1.1x.

### case

`case` shows every metric of one case under every variant. Each value other
than the reference's is followed by its ratio to the reference:

```
$ nbench query case -s work -c sum/4096
work/sum/4096 in fc795da2ae4d43cfa5c2a96da3807a2e (2026-12-17 22:28 5790131 ryzen)  [host, worse]
  workload=sum words=4096
                                                 a                     b
  Time ns/op                                 0.384           0.473 1.23x
  Cycles /op                                 0.949           1.212 1.28x
  Instructions /op                            1.25            4.00 3.19x
  Branch misses /op                       0.000264        0.000285 1.08x
  ...
  CPU time ns/op                             0.202           0.247 1.22x
  Off CPU share of wall time                 0.475           0.478 1.01x
build/nbench/reports/explorer.html#tab=cases&run=fc795da2ae4d43cfa5c2a96da3807a2e&suite=work&case=sum%2F4096
```

The second line holds the case's parameters. The bracketed words are flags:
`gap` (the reference is behind), `worse` or `better` (the primary metric
moved since the previous run), `noisy` (the repetitions spread widely),
`host` (the case was off the CPU for more than a quarter of its time) and
`error`. In JSON, each value also carries the spread of its repetitions and
the repetitions themselves.

### trend

`trend` follows one metric of one case across runs, oldest first. It
defaults to the suite's primary metric under the reference variant; `-m`
and `--variant` select others:

```
$ nbench query trend -s work -c hash
work/hash Time ns/op of a over 3 runs (noise 3.0%, 0 steps)
  2026-12-17 22:28 5790131   ryzen              2.76  reps 2.76..2.81
  2026-12-17 22:28 5790131   ryzen              2.75  reps 2.75..4.37  band 2.68..2.85
  2026-12-17 22:28 5790131   ryzen              3.22  reps 3.22..3.31  band 1.92..3.59
build/nbench/reports/explorer.html#tab=cases&run=fc795da2ae4d43cfa5c2a96da3807a2e&suite=work&case=hash&metric=ns_per_op&line=a
```

Each line is one run: its best value, the range of its repetitions and the
noise band of the preceding runs. A value outside the band is a *step*. The
third run is slower but remains within the band, which the wide spread of
the second run's repetitions has widened. `--last N`, `--machine` and
`--branch` filter the runs. `--quick` includes quick runs.

### compare

`compare` shows one metric of a suite along one dimension, such as the
variant, a matrix key, the machine, the branch, the commit or a tag. One
value of the dimension is the base value, and every other value is shown as
a ratio to it:

```
$ nbench query compare -s work
work Time ns/op by variant against a
  geometric mean                                      1x         1.28x
                                                       a             b
  hash                                              3.22        0.852x
  sum/64                                            0.15         4.24x
  sum/4096                                          0.38         1.23x
  sum/65536                                         0.29          1.7x
  parallel/threads:1                                2.07         1.41x
  parallel/threads:2                                1.74        0.868x
  parallel/threads:4                                1.57        0.944x
  own/threads:2                                    302.5         1.08x
  own/threads:4                                    357.2         1.01x
build/nbench/reports/explorer.html#tab=compare&suite=work&metric=ns_per_op&dim=variant&base=a&held=-
```

`--dim` selects the dimension and `--base` its base value. Each row is a
case, and each cell is the value from the latest run that has that
combination. `--held` is a comma-separated list of the dimensions that must
be equal across a row. By default, the dimensions that describe the variant
are held and the dimensions that describe the run are not.

Times from different runs or machines drift. `--mode norm` first divides
each value by the value of its own run's reference variant, which cancels
the drift. Counts and sizes are comparable without normalization. The
[explorer's Compare tab](explorer.md#compare) shows the same table.

### explain

`explain` determines whether a metric of a case changed between two runs
beyond noise, and attributes the cause:

```
$ nbench query explain -s work -c sum/4096
work/sum/4096 Time of a: 0.234 -> 0.384 ns/op, 0dd2e5b9facd4eb284a324cc14fde4cb (2026-12-17 22:28 5790131 ryzen) -> fc795da2ae4d43cfa5c2a96da3807a2e (2026-12-17 22:28 5790131 ryzen)
  Time +64%: past its noise (±3.0%); its repetitions spread 60%.
  Same instructions and cycles: the host (frequency, descheduling), not the code.
  Off CPU 47% of the time (was 19%): the host took the CPU.
  cause: host
  confirm: nbench ab -s work -c 'sum/4096' -r 8
```

`explain` first tests whether the change exceeds the metric's noise, then
whether it exceeds the spread of the case's repetitions. If the change is
past the noise, the counters determine its cause:

- `code`: the instruction count changed, so the code performs more or less
  work.
- `layout`: the instruction count is unchanged but the cycle count changed,
  which points to memory layout, caches or memory.
- `host`: the instruction and cycle counts are unchanged, or the case spent
  substantially more time off the CPU. The machine was slower, not the
  code.
- `unknown`: the suite has no counters to distinguish these causes.

The last line is the `nbench ab` command that confirms the change by
running both versions interleaved in one session. When the two runs are of
different commits, the command builds both with `git:REF` variants. In this
example, both runs are of the same commit and the off-CPU time accounts for
the change.

## Options

| Option | Questions | Description |
|---|---|---|
| `-r`, `--run RUN` | `changes`, `gaps`, `case`, `explain` | The run the question is about. |
| `-a`, `--against RUN` | `changes`, `explain` | The comparison run. Defaults to `previous`. |
| `-s`, `--suite NAME` | all but `runs` | The suite. `changes` and `gaps` use it as a filter. |
| `-c`, `--case NAME` | `case`, `trend`, `explain` | The case. |
| `-m`, `--metric KEY` | `trend`, `compare`, `explain` | The metric. Defaults to the suite's primary metric. |
| `--variant NAME` | `trend`, `explain` | The variant. Defaults to the reference. |
| `--verdict V` | `changes` | Only changes with the verdict `worse`, `better` or `changed`. |
| `--metrics KEY,...` | `changes` | Only these metric keys or patterns, such as `phase/*`. |
| `--min-ratio R` | `gaps` | Only gaps of at least `R` times. |
| `--dim D` | `compare` | The dimension of the columns. |
| `--base VALUE` | `compare` | The dimension's base value. |
| `--held D,...` | `compare` | The dimensions held equal across a row. `''` holds none. |
| `--mode MODE` | `compare` | `base` compares values as measured. `norm` first divides each by its run's reference. |
| `--machine NAME`, `--branch NAME` | `runs`, `trend`, `compare` | Only runs of this machine or branch. |
| `--last N` | `runs`, `trend`, `compare` | Only the last `N` runs. |
| `--quick` | `trend`, `compare` | Includes quick runs. |
| `--no-quick` | `runs` | Excludes quick runs. |
| `--limit N`, `--offset N` | lists | Shows `N` items starting at the given offset. The default limit is 50. |
| `--json` | all | Prints the answer as JSON. |
| `--dir DIR` | all | Reads this reports directory instead of the config's. |
| `-C`, `--config FILE` | all | Uses this config file. |

## JSON answers

`--json` prints the answer as one JSON object, the same record that
`nbench mcp` returns:

```
$ nbench query gaps --json --limit 1
{
 "run": "fc795da2ae4d43cfa5c2a96da3807a2e",
 "runs": {
  "fc795da2ae4d43cfa5c2a96da3807a2e": {
   "date": "2026-12-17 22:28",
   "commit": "5790131",
   "commit_url": "https://github.com/romanpauk/nbench/commit/5790131",
   "dirty": false,
   "branch": "master",
   "machine": "ryzen",
   "quick": false,
   "selection": {
    "suites": "",
    "filter": "",
    "quick": false,
    "variants": [
     "a",
     "b"
    ]
   }
  }
 },
 "total": 3,
 "offset": 0,
 "items": [
  {
   "suite": "work",
   "case": "hash",
   "metric": "ns_per_op",
   "unit": "ns/op",
   "better": "lower",
   "reference": "a",
   "value": 3.21837,
   "best_other": "b",
   "other_value": 2.74323,
   "ratio": 1.173,
   "counters": [],
   "view": "build/nbench/reports/explorer.html#tab=cases&run=fc795da2ae4d43cfa5c2a96da3807a2e&suite=work&case=hash"
  }
 ],
 "view": "build/nbench/reports/explorer.html#run=fc795da2ae4d43cfa5c2a96da3807a2e"
}
```

All answers follow these conventions:

- Runs are referenced by id. The `runs` object describes each run once:
  its date, commit, commit URL, branch, machine and selection.
- Numbers are raw values in the metric's recorded unit, accompanied by
  `unit` and `better`. They are not scaled for display.
- A change, such as `change` in `changes` and `explain`, is a fraction:
  `0.64` denotes an increase of 64%.
- A value compared with a reference or base value has a `ratio`. The
  reference's own value has `"reference": true` instead, and the base value
  in `compare` has `"base": true`. A `ratio` of `null` cannot be computed,
  as when the reference is 0.
- `view` is the explorer URL that shows the answer.
- A list has `total` and `offset` and holds at most `--limit` items.

In `explain`, `past_noise` indicates whether the change exceeds the
metric's noise, and `real` whether it also exceeds the spread of the
repetitions. `real` is `null` when the runs retained only the best
repetition, so the spread is unknown.

A question that cannot be answered, such as one about a nonexistent case,
prints an error object and exits with status 2:

```
$ nbench query case -s work -c nosuch --json
{"error": "no case 'nosuch' in work; it has 9 cases"}
```

## Agents

`nbench mcp` is a Model Context Protocol (MCP) server that exposes the
questions of `nbench query` as tools to agents such as Claude Code. It
communicates over stdio and only reads the reports directory. Each answer
reflects the directory at the time of the call, including runs added while
the server is running.

To register the server with Claude Code, run in the project root:

```sh
claude mcp add nbench -- nbench mcp
```

If nbench is installed with uv, register `uv run nbench mcp` instead. To
register it for all contributors to the project, add it to `.mcp.json` in
the project root:

```json
{"mcpServers": {"nbench": {"command": "nbench", "args": ["mcp"]}}}
```

The tools are `runs`, `changes`, `gaps`, `case`, `trend`, `compare` and
`explain`. Their parameters have the names of the `Query` methods in
[python/nbench/query.py](../python/nbench/query.py), which largely match
the long options above: `suite`, `case`, `run`, `against`, `metric` and so
on. `metrics` and `held` are lists of strings instead of comma-separated
text. The answers are the JSON records described above, except that the
`relation` and `judged` parts of `changes` are added by the command line
only.

`--dir DIR` serves another reports directory.

### Measuring from an agent

`--allow-run` additionally enables tools that start measurements:

```sh
claude mcp add nbench -- nbench mcp --allow-run
```

These tools build and run the project's code and are therefore disabled by
default:

| Tool | Description |
|---|---|
| `start_run` | Starts `nbench run` with the given `variants`, `suites`, `filter`, `quick`, `repetitions`, `reference` and `tags`. |
| `start_ab` | Starts `nbench ab` with the given `variants`, `cases`, `suites` and `repetitions`. |
| `job` | Returns a job's state and the last 30 lines of its log. A finished run job also has the id of its run, which `changes` and `gaps` accept. A finished `ab` job has the results of each case. |
| `jobs` | Lists the jobs. |
| `cancel_job` | Stops a running job. |

Each measurement is a *job*. A job runs in a separate process, so it
survives the end of the agent's session. Only one job runs at a time,
because concurrent measurements disturb each other; starting a second job
while one is running is an error. A job's state is `running`, `done`,
`failed`, `cancelled` or `lost`; `lost` means its process disappeared.

With `--allow-run`, the server uses the reports directory of the config,
and `--dir` must name the same directory. Jobs are stored in its `.jobs`
subdirectory. `nbench jobs` lists them, `nbench jobs ID` shows one with its
log and `nbench jobs --cancel ID` stops one:

```
$ nbench jobs
20261217-223100-c527a3  run  done       2026-12-17 22:31:00  c6682762dd37424cadad817d7ba75d4c
$ nbench jobs 20261217-223100-c527a3
20261217-223100-c527a3 run done run c6682762dd37424cadad817d7ba75d4c
6 cases run the iterations of run fc795da2ae4d43cfa5c2a96da3807a2e, 2 calibrate anew
4 cases in 2 suites, 2 variants: 24 runs side by side -> build/nbench/reports/2026-12-17-223100-5790131-quick
...
```
