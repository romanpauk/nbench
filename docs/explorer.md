# The explorer

The explorer is a single HTML page that shows every run in a reports
directory. This page describes what it shows and how to use it.

## Opening the page

`nbench run` writes the page as `explorer.html` in the reports directory
after each run, so with the default settings you open
`build/nbench/reports/explorer.html` in a browser. The results are embedded
in the page, which makes no network requests. You can open it from a file,
attach it to a CI job or send it to someone.

`nbench explore` writes the page again without running anything, and
prints its path:

```
$ nbench explore
/home/user/project/build/nbench/reports/explorer.html
```

| Option | Default | Description |
|---|---|---|
| `--dir PATH` | the config's reports directory | The reports directory, history or archive to show. |
| `--runs N` | `200` | Shows only the last `N` runs. `0` shows every run. |
| `-o`, `--out FILE` | `explorer.html` in the directory | Where to write the page. |
| `-C`, `--config FILE` | | Uses this config file. |

Each run's directory also holds a `report.html`. It is the same page with
only that run, and it links back to the reports directory's page under
"every run".

## Dimensions

Every result belongs to a variant in a run. The explorer describes it with
*dimensions*, which it uses to filter, compare and follow results:

- `machine` is the machine's name. It comes from `--machine NAME`, the
  config's `machine`, the `NBENCH_MACHINE` environment variable or the
  host's short name, in this order.
- `branch` and `commit` are the Git branch and commit of the run. A commit
  with uncommitted changes ends with `+`.
- Each tag given with `--tag KEY=VALUE`, such as `governor=performance`, is
  a dimension named after its key.
- `variant` is the variant's name, without its matrix cell.
- Each key of `Config(matrix=...)`, such as `compiler`, is a dimension.
- Each key of `Variant(dims={...})` is a dimension.
- A `git:REF` variant has `ref`, and a `cmake:OPTIONS` variant has
  `options`.

## The toolbar

The toolbar above the tabs sets what every tab shows. A control appears
only when it has a choice to offer.

| Control | Description |
|---|---|
| Run | The run to show. The default is the latest full run. |
| Against | The run to compare with. The default, "previous run", is the run `nbench query changes` compares with. "nothing" turns comparisons off. |
| Machine | Shows only the runs of one machine. It appears when there are runs of several machines. |
| Branch | Shows only the runs of one branch. It appears when there are runs of several branches. |
| Runs | Shows only the last 10, 30 or 100 runs. It appears when there are more than 10 runs. |
| quick runs | Includes quick runs. It appears when some runs are quick and others are not. |
| Values | Shows each number as an absolute value, as a ratio to what it is compared with or as both. |

The machine, branch, number of runs and quick runs together form the
*scope*. Trends and the Compare tab use only the runs in scope.

Numbers that are compared with something are shaded green when they are
better and red when they are worse, if the difference is larger than the
metric's noise. The larger the difference, the stronger the shade. A metric
without a better direction is not shaded.

Clicking a column header sorts the table by that column, and clicking it
again reverses the order. A variant's column sorts by its ratio to the
reference, or to the base value on the Compare tab, whatever the Values
setting shows.

## Overview

The Overview tab summarizes the selected run. It has these parts:

- A tile for each suite. A tile shows how many cases the reference is the
  best in, the geometric mean of each other variant relative to the
  reference and how many cases have each flag. Clicking a tile opens the
  suite on the Cases tab.
- Gaps lists the cases where the reference is behind the best other
  variant by more than its noise. You can filter by suite, set the smallest
  ratio to show (1.03 by default) and sort by ratio, suite or case. The last
  column names the counters on which the reference spends more.
- Changes lists each metric that moved past its noise since the run under
  Against, and each case that newly failed. It shows the worse changes by
  default, and the better ones or all of them on request.
- Unsteady lists the cases whose repetitions spread widely or that were off
  the CPU for much of their time. Their times say more about the machine
  than about the code.
- Failures lists failed cases with their errors, and cases on whose `agree`
  keys the variants disagree.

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

The Cases tab has a list of suites and cases on the left. Type in the
filter field to find cases. Press `/` to move to the filter, and `j` and `k`
to move to the next and previous case.

### A suite

Selecting a suite shows one metric for all its cases and variants. The
Metric selector chooses the metric. The table has a row for each case and a
column for each variant, and a first row with the geometric mean of each
column. The best value in a row is bold. Clicking a row opens the case.

If a parameter of the cases varies, such as `threads`, a chart shows the
metric along that parameter. Along chooses the parameter, and Of chooses
which cases the curve follows.

### A case

Selecting a case shows its parameters and a table of all its metrics, one
row per metric and one column per variant. Each value is the best of the
variant's repetitions, compared with the reference. A value is bold when it
is ahead of all other variants by more than the metric's noise. Hovering
over a value shows the number of repetitions and their spread. Below the
table, a strip shows each repetition of the selected metric.

Below the case, a chart follows one metric over the runs in scope.
Clicking a metric in the table selects it. Each run has a dot for
its best value, a bar for the range of its repetitions and a tick for
their median. The band shows the range of the earlier runs of one variant,
widened by the metric's noise or by their spread, whichever is larger.
Band of chooses that variant. Arrows mark the runs that step out of the
band.

Clicking a run in the chart shows its details: its repetitions, its time
off the CPU and what changed from the run before. Like
[`nbench query explain`](querying.md#explain), it says whether the change
exceeds the noise and the spread, whether the code or the machine caused it
and which `nbench ab` command confirms it. Links lead to the run's raw
output and to the run itself.

## Compare

The Compare tab shows one metric of a suite with a column for each value of
one dimension, for example one column per compiler. Suite and Metric choose
what to show, and Columns by chooses the dimension.

One column is the *base value*, and the other columns show ratios to it.
The page labels this column "baseline". This documentation calls it the
base value to keep it apart from a baseline run, which is an earlier run
that a new run is compared with (see [Comparing runs](comparing.md)). The
Baseline selector chooses the base value.

Each row is a case. The buttons under "Same in a row" choose the dimensions
that are held equal across a row, so that a row compares only results that
differ in the column's dimension. By default, the dimensions that describe
the variant are held equal and the dimensions that describe the run, such
as the machine, branch, commit and tags, are not. Each cell holds the value
of the latest run in scope that has that combination.

When the values come from several runs or machines, Values offers "Each
relative to its run's reference". It first divides each value by its own
run's reference variant, which cancels the drift between sessions and
machines. Use it for times. Counts and sizes compare as measured.

Columns by also offers each case parameter that varies, such as
`case threads`. The table then compares the cases of the selected run that
differ only in that parameter, with one row per variant.

## Runs

The Runs tab lists every run with its date, commit, branch, machine, CPU,
tags, variants and suites. Runs outside the scope are dimmed. Clicking a
run selects it, and a link opens its `report.md`.

Below the list, the selected run's details show the machine, the repetitions
and minimum time, the case filter and the reference. A table lists each
variant with its dimensions and its substitutions. For a variant with an
artifact, it also shows the artifact's SHA-256 hash and package. Cases or
variants the run skipped are listed with the reason.

## Links

The page keeps everything you select in the address, after the `#`. You
can bookmark a view, send it as a link or use the browser's back button
to return to the previous view:

```
explorer.html#tab=compare&suite=work&metric=ns_per_op&dim=variant&base=a&held=-
```

The most useful keys are `tab`, `run`, `vs` (the run under Against),
`suite`, `case`, `metric`, `dim`, `base` and `show`. Each answer of
[`nbench query`](querying.md) has a `view` field with the address of the
page that shows it.

## Commit links

A commit on the page links to its page in the project's repository. nbench
derives the address from the `origin` remote when it records a run, and
leaves out any credentials in the remote. It forms the address the way
GitHub, GitLab and Gitea show a commit (`/commit/HASH`), or the way
Bitbucket does (`/commits/HASH`) for a Bitbucket remote. To use another
address, set it in the config, with `{commit}` for the commit's hash:

```python
Config(commit_url="https://git.example.com/project/commit/{commit}")
```

`commit_url=""` turns the links off. `nbench query --json` and `nbench mcp`
return the same link as `commit_url`.
