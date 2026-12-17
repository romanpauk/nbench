# The explorer

The explorer is a self-contained HTML page that presents every run in a
reports directory.

## Opening the page

`nbench run` writes the page to `explorer.html` in the reports directory
after each run; with the default settings, its path is
`build/nbench/reports/explorer.html`. The results are embedded in the page,
which makes no network requests, so it can be opened from a local file,
attached to a CI job or distributed as a single file.

`nbench explore` regenerates the page without running anything and prints
its path:

```
$ nbench explore
/home/user/project/build/nbench/reports/explorer.html
```

| Option | Default | Description |
|---|---|---|
| `--dir PATH` | the config's reports directory | The reports directory, history or archive to show. |
| `--runs N` | `200` | Shows only the last `N` runs. `0` shows every run. |
| `-o`, `--out FILE` | `explorer.html` in the directory | The output file. |
| `-C`, `--config FILE` | | Uses this config file. |

Each run's directory also contains a `report.html`: the same page
restricted to that run, with an "every run" link back to the page of the
reports directory.

## Dimensions

Every result belongs to a variant in a run. The explorer describes results
by *dimensions*, by which it filters, compares and trends them:

- `machine` is the machine's name, taken from `--machine NAME`, the
  config's `machine`, the `NBENCH_MACHINE` environment variable or the
  host's short name, in this order of precedence.
- `branch` and `commit` are the Git branch and commit of the run. A commit
  with uncommitted changes has the suffix `+`.
- Each tag given with `--tag KEY=VALUE`, such as `governor=performance`, is
  a dimension named after its key.
- `variant` is the variant's name without its matrix cell.
- Each key of `Config(matrix=...)`, such as `compiler`, is a dimension.
- Each key of `Variant(dims={...})` is a dimension.
- A `git:REF` variant has `ref`, and a `cmake:OPTIONS` variant has
  `options`.

## The toolbar

The toolbar above the tabs applies to every tab. A control is shown only
when it offers a choice.

| Control | Description |
|---|---|
| Run | The run to show. Defaults to the latest full run. |
| Against | The comparison run. The default, "previous run", is the run `nbench query changes` compares with. "nothing" disables comparisons. |
| Machine | Restricts the runs to one machine. Shown when runs of several machines exist. |
| Branch | Restricts the runs to one branch. Shown when runs of several branches exist. |
| Runs | Restricts the runs to the last 10, 30 or 100. Shown when more than 10 runs exist. |
| quick runs | Includes quick runs. Shown when some runs are quick and others are not. |
| Values | Shows each number as an absolute value, as a ratio to its comparison value or as both. |

The machine, branch, run count and quick runs settings together define the
*scope*. Trends and the Compare tab use only the runs in scope.

Compared numbers are shaded green when better and red when worse, provided
the difference exceeds the metric's noise. The shade intensity increases
with the difference. Metrics without a better direction are not shaded.

Clicking a column header sorts the table by that column; clicking it again
reverses the order. A variant's column sorts by its ratio to the reference,
or to the base value on the Compare tab, regardless of the Values setting.

## Overview

The Overview tab summarizes the selected run:

- A tile for each suite shows the number of cases in which the reference is
  best, the geometric mean of each other variant relative to the reference
  and the number of cases with each flag. Clicking a tile opens the suite
  on the Cases tab.
- Gaps lists the cases where the reference is behind the best other variant
  by more than its noise. The list can be filtered by suite, restricted to
  a minimum ratio (1.03 by default) and sorted by ratio, suite or case. The
  last column names the counters on which the reference spends more.
- Changes lists each metric that moved past its noise since the run under
  Against, and each case that newly failed. It shows the worse changes by
  default, and optionally the better ones or all of them.
- Unsteady lists the cases whose repetitions spread widely or that were off
  the CPU for much of their time. Their times reflect the machine more than
  the code.
- Failures lists failed cases with their errors, and cases whose `agree`
  keys differ between variants.

Cases are marked with these flags:

| Flag | Meaning |
|---|---|
| gap | The reference is behind another variant. |
| worse | The primary metric is worse than in the run under Against, or the case newly failed. |
| better | The primary metric is better than in the run under Against. |
| noisy | The repetitions spread widely. |
| host | A single-threaded case was off the CPU for more than a quarter of its time. |
| error | The case failed. |

## Cases

The Cases tab has a list of suites and cases on the left, with a filter
field. `/` focuses the filter, and `j` and `k` select the next and previous
case.

### A suite

Selecting a suite shows one metric, chosen with the Metric selector, for
all its cases and variants. The table has a row for each case, a column for
each variant and a first row with the geometric mean of each column. The
best value in a row is bold. Clicking a row opens the case.

If a parameter of the cases varies, such as `threads`, a chart plots the
metric along that parameter. Along selects the parameter, and Of selects
the cases the curve follows.

### A case

Selecting a case shows its parameters and a table of all its metrics, with
one row per metric and one column per variant. Each value is the best of
the variant's repetitions, compared with the reference. A value is bold
when it is ahead of all other variants by more than the metric's noise.
Hovering over a value shows the number of repetitions and their spread.
Below the table, a strip plots each repetition of the selected metric.

Below the case, a chart follows one metric across the runs in scope.
Clicking a metric in the table selects it. Each run has a dot for its best
value, a bar for the range of its repetitions and a tick for their median.
The band is the range of the earlier runs of one variant, widened by the
larger of the metric's noise and their spread. Band of selects that
variant. Arrows mark the runs that step out of the band.

Clicking a run in the chart shows its details: its repetitions, its
off-CPU time and the change from the preceding run. Like
[`nbench query explain`](querying.md#explain), it states whether the change
exceeds the noise and the spread, whether the code or the machine caused it
and which `nbench ab` command confirms it. Links lead to the run's raw
output and to the run itself.

## Compare

The Compare tab shows one metric of a suite with a column for each value of
one dimension, such as one column per compiler. Suite and Metric select the
data, and Columns by selects the dimension.

One column is the *base value*, and the other columns show ratios to it.
The page labels this column "baseline". This documentation calls it the
base value to distinguish it from a baseline run, an earlier run that a new
run is compared with (see [Comparing runs](comparing.md)). The Baseline
selector chooses the base value.

Each row is a case. The buttons under "Same in a row" select the dimensions
held equal across a row, so that a row compares only results that differ in
the column's dimension. By default, the dimensions that describe the
variant are held equal, and the dimensions that describe the run (machine,
branch, commit and tags) are not. Each cell holds the value of the latest
run in scope that has that combination.

When the values come from several runs or machines, Values offers "Each
relative to its run's reference". This mode first divides each value by its
own run's reference variant, which cancels the drift between sessions and
machines. It is intended for times; counts and sizes are comparable as
measured.

Columns by also offers each case parameter that varies, such as
`case threads`. The table then compares the cases of the selected run that
differ only in that parameter, with one row per variant.

## Runs

The Runs tab lists every run with its date, commit, branch, machine, CPU,
tags, variants and suites. Runs outside the scope are dimmed. Clicking a
run selects it, and a link opens its `report.md`.

Below the list, the details of the selected run show the machine, the
repetitions and minimum time, the case filter and the reference. A table
lists each variant with its dimensions and substitutions, and for a variant
with an artifact, the artifact's SHA-256 hash and package. Skipped cases
and variants are listed with the reason.

## Links

The page stores the complete view state in the URL fragment, so a view can
be bookmarked, shared as a link or restored with the browser's back button:

```
explorer.html#tab=compare&suite=work&metric=ns_per_op&dim=variant&base=a&held=-
```

The principal keys are `tab`, `run`, `vs` (the run under Against), `suite`,
`case`, `metric`, `dim`, `base` and `show`. Each answer of
[`nbench query`](querying.md) has a `view` field with the URL of the view
that shows it.

## Commit links

A commit on the page links to its page in the project's repository. nbench
derives the URL from the `origin` remote when it records a run, stripping
any credentials. It uses the GitHub, GitLab and Gitea form
(`/commit/HASH`), or the Bitbucket form (`/commits/HASH`) for a Bitbucket
remote. `Config(commit_url=...)` sets another URL, with `{commit}` for the
commit's hash:

```python
Config(commit_url="https://git.example.com/project/commit/{commit}")
```

`commit_url=""` disables the links. `nbench query --json` and `nbench mcp`
return the same URL as `commit_url`.
