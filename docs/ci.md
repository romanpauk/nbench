# Running in CI

This page describes how to keep runs between CI builds, how to compare a CI
run with earlier runs and how to move runs between machines. It ends with
the GitHub Actions workflow in
[examples/github/bench.yml](../examples/github/bench.yml).

## Histories

A CI job usually starts with an empty workspace, so the reports directory of
earlier builds is gone. A history keeps runs between builds. It comes in two
forms:

- A history directory holds one file per run. Each file holds a run's
  `results.json`, compressed with zstd, and is named after the run's start
  time and id, as in `2026-12-17-222901.285607-0d12dab0d650.json.zst`. Run
  directories can sit beside these files.
- An archive is a single `.tar.zst` file that holds all runs, compressed as
  one stream. It is usually about half the size of the separate files,
  because runs repeat the same keys, cases and variants. CI artifacts use this
  form.

Commands that read runs accept a history directory or an archive wherever
they accept a reports directory. These are `nbench run --baseline`,
`nbench query --dir`, `nbench explore --dir`, `nbench mcp --dir`,
`nbench import`, `nbench export` and `nbench history`.

`nbench history add` adds runs to a history or an archive, and creates it if
it does not exist yet. It reads run directories, `results.json` files, run
files, reports directories, histories and archives. A run that the history
already has, by its id, is not added again:

```
$ nbench history add build/nbench/reports --to ci/history.tar.zst
added 2026-12-17-222855.634374-138ba37f60d0
added 2026-12-17-222901.285607-0d12dab0d650
added 2026-12-17-222907.597841-0255b5c333f3
added 2026-12-17-222914.749594-b625703fd428
4 runs added to ci/history.tar.zst
$ nbench history add build/nbench/reports --to ci/history.tar.zst
0 runs added to ci/history.tar.zst
```

A `--to` path that contains `.tar` must end in `.tar.zst`, and is written as
an archive. Any other path is a history directory.

`nbench history prune` removes old runs from a history or an archive. It
leaves run directories alone.

```
$ nbench history prune ci/history.tar.zst --runs 3
left out 2026-12-17-222855.634374-138ba37f60d0
1 runs left out of ci/history.tar.zst
```

| Option | Description |
|---|---|
| `--days N` | Remove the runs that are older than `N` days. |
| `--keep BRANCH` | Keep the runs of this branch, however old they are. Can be repeated. |
| `--runs N` | After applying `--days`, remove the oldest runs until at most `N` remain. |

## Comparing with a baseline in CI

Give the history to `--baseline` and name the run to compare with:

```sh
nbench run --baseline ci/history.tar.zst --baseline-run branch:main --fail-on regression
```

The output then starts with the history and the chosen run:

```
against ci/history.tar.zst (2026-12-17 22:29 c786cd0 main ryzen): 40 metrics changed past their noise: 28 worse, 12 better, 0 other
the baseline: run b625703fd42841f7aa65efd770275aed, a full run of c786cd0+, the same commit (c786cd0)
judged (instructions): 0 worse, 0 better, 0 other past their noise
...
```

`--baseline-run` accepts the same run names as `nbench query`.
`branch:main` is the latest run of the branch `main`, and
`branch:main,machine:ci` also requires the machine `ci`. A commit or a run
id names a single run. A run named this way is used even if its gate failed.
Without `--baseline-run`, nbench chooses the latest run on the same machine
whose selection covers the new run's, as
[Comparing](comparing.md#choosing-the-baseline) describes. The cases run with
the baseline's iteration counts when it has them.

`--fail-on regression` fails the job when any metric gets worse.
`--fail-metrics`, or `fail_metrics` in the config, limits the gate to the
named metrics, while the output still lists every change. See
[Gates](comparing.md#gates).

CI systems often check out a commit without a branch. nbench then takes the
branch name from the environment. On GitHub Actions, it uses
`GITHUB_HEAD_REF` for a pull request and `GITHUB_REF_NAME` for a push to a
branch. On GitLab, it uses `CI_MERGE_REQUEST_SOURCE_BRANCH_NAME` or
`CI_COMMIT_BRANCH`.

Runs are compared with runs of the same machine. Set `NBENCH_MACHINE`, or the
config's `machine`, to the same name in every build, because the host names
of CI runners change.

## Importing and exporting runs

`nbench import` copies runs into the reports directory, for example the runs
of another machine or of a CI artifact. It reads run directories,
`results.json` files, run files, reports directories, histories and
archives. A run that the reports directory already has, by its id, is
skipped. After importing, nbench writes the explorer page again. `--dir`
imports into another reports directory than the config's:

```
$ nbench import ci/history.tar.zst --dir ../imported
imported ../imported/2026-12-17-222901.285607-0d12dab0d650
imported ../imported/2026-12-17-222907.597841-0255b5c333f3
imported ../imported/2026-12-17-222914.749594-b625703fd428
3 runs imported
../imported/explorer.html
```

A run that comes from a file gets a directory named after its start time and
id. A run directory keeps its name. If a directory of that name exists
already, the machine name is appended.

`nbench export` writes the explorer's packed data of a run, a reports
directory or a history to a file. `--runs N` limits it to the last `N` runs.
The explorer's development fixtures are made this way. See
[The explorer](explorer.md).

```
$ nbench export ci/history.tar.zst -o ci/runs.b64
ci/runs.b64: 8352 bytes
```

To view a history, write an explorer page from it. By default, the page
shows the last 200 runs, and `--runs 0` shows all of them:

```
$ nbench explore --dir ci/history.tar.zst -o ci/explorer.html
ci/explorer.html
```

## GitHub Actions

[examples/github/bench.yml](../examples/github/bench.yml) is a complete
workflow. Copy it to `.github/workflows/bench.yml` in your repository.

The workflow measures the pushes to one branch, called the kept branch, and
every pull request. The kept branch is the repository's default branch,
unless the repository variable `NBENCH_BRANCH` names another one. Pushes to
other branches are not measured.

Each build of the kept branch does the following:

1. It downloads the `nbench-history` artifact of the latest earlier build of
   the kept branch that has one.
2. It runs `nbench run` against the latest run of the kept branch in that
   history, with `--fail-on regression`.
3. It adds its run to the history, prunes runs older than 365 days and keeps
   at most 1000 runs, and uploads the history as `nbench-history` again. It
   does this even when the gate failed.

A pull request downloads the same history and compares its run with the
latest run of the kept branch. It fails on a regression and does not change
the history.

Both kinds of build upload `nbench-explorer`, an explorer page with the
history and the new run.

The workflow sets `NBENCH_MACHINE` to `ci`, so all its runs count as runs of
the same machine. Artifacts expire after 90 days, which is why every build
of the kept branch uploads the history again.

## Shared and self-hosted runners

Times on a shared runner vary with whatever else runs on the same machine.
Instruction counts and other event counts stay comparable there, where the
runner allows hardware counters at all. On a shared runner, judge only
counts, for example with `fail_metrics=["instructions"]` in the config.

For stable times, use a self-hosted runner that runs nothing else during
the benchmark, and set `runs-on` in the workflow to it. Give it a fixed name
with `NBENCH_MACHINE`, so that its runs are compared only with each other.
