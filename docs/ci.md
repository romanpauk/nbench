# Running in CI

A complete GitHub Actions workflow is provided in
[examples/github/bench.yml](../examples/github/bench.yml).

## Histories

A CI job typically starts with an empty workspace, so the reports directory
of earlier builds is not available. A *history* preserves runs between
builds. It exists in two forms:

- A history directory contains one file per run. Each file holds a run's
  `results.json`, compressed with zstd, and is named after the run's start
  time and id, as in `2026-12-17-222901.285607-0d12dab0d650.json.zst`. Run
  directories can coexist with these files.
- An archive is a single `.tar.zst` file that contains all runs, compressed
  as one stream. It is typically about half the size of the separate files,
  because runs repeat the same keys, cases and variants. CI artifacts use
  this form.

Every command that reads runs accepts a history directory or an archive in
place of a reports directory: `nbench run --baseline`, `nbench query --dir`,
`nbench explore --dir`, `nbench mcp --dir`, `nbench import`, `nbench export`
and `nbench history`.

`nbench history add` adds runs to a history or an archive and creates it if
it does not exist. It reads run directories, `results.json` files, run files,
reports directories, histories and archives. Runs already present in the
history, identified by run id, are not added again:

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

A `--to` path that contains `.tar` must end in `.tar.zst` and is written as
an archive. Any other path denotes a history directory.

`nbench history prune` removes old runs from a history or an archive. Run
directories are not affected.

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

Pass the history to `--baseline` and name the run to compare with:

```sh
nbench run --baseline ci/history.tar.zst --baseline-run branch:main --fail-on regression
```

The output then begins with the history and the selected run:

```
against ci/history.tar.zst (2026-12-17 22:29 c786cd0 main ryzen): 40 metrics changed past their noise: 28 worse, 12 better, 0 other
the baseline: run b625703fd42841f7aa65efd770275aed, a full run of c786cd0+, the same commit (c786cd0)
judged (instructions): 0 worse, 0 better, 0 other past their noise
...
```

`--baseline-run` accepts the run names of `nbench query`. `branch:main` is
the latest run of branch `main`, and `branch:main,machine:ci` additionally
requires machine `ci`. A commit or a run id names a single run. A run named
this way is used even if its gate failed, and it is the baseline of every
case. Without `--baseline-run`, each case is compared with the latest run on
the same machine that holds it and whose gate did not fail, as described in
[Comparing](comparing.md#choosing-the-baseline). The cases run with their
baselines' iteration counts where available.

`--fail-on regression` fails the job when any metric regresses.
`--fail-metrics`, or `fail_metrics` in the config, restricts the gate to the
named metrics; the output still lists every change. See
[Gates](comparing.md#gates).

CI systems often check out a commit in detached HEAD state. nbench then takes
the branch name from the environment: on GitHub Actions from
`GITHUB_HEAD_REF` for a pull request and `GITHUB_REF_NAME` for a push to a
branch, on GitLab from `CI_MERGE_REQUEST_SOURCE_BRANCH_NAME` or
`CI_COMMIT_BRANCH`.

Runs are compared only with runs of the same machine. Because the host names
of CI runners change, set `NBENCH_MACHINE` or the config's `machine` to the
same name in every build.

## Importing and exporting runs

`nbench import` copies runs from another machine or a CI artifact into the
reports directory. It reads run directories, `results.json` files, run files,
reports directories, histories and archives. Runs already present in the
reports directory, identified by run id, are skipped. After the import,
nbench regenerates the explorer page. `--dir` selects a reports directory
other than the config's:

```
$ nbench import ci/history.tar.zst --dir ../imported
imported ../imported/2026-12-17-222901.285607-0d12dab0d650
imported ../imported/2026-12-17-222907.597841-0255b5c333f3
imported ../imported/2026-12-17-222914.749594-b625703fd428
3 runs imported
../imported/explorer.html
```

A run imported from a file receives a directory named after its start time
and id. A run directory keeps its name. If a directory of that name already
exists, the machine name is appended.

`nbench export` writes the explorer's packed data of a run, a reports
directory or a history to a file. `--runs N` limits the output to the last
`N` runs. The explorer's development fixtures are generated this way. See
[The explorer](explorer.md).

```
$ nbench export ci/history.tar.zst -o ci/runs.b64
ci/runs.b64: 8352 bytes
```

`nbench explore` generates an explorer page from a history. The page shows
the last 200 runs by default; `--runs 0` includes all runs:

```
$ nbench explore --dir ci/history.tar.zst -o ci/explorer.html
ci/explorer.html
```

## GitHub Actions

To use [examples/github/bench.yml](../examples/github/bench.yml), copy it
to `.github/workflows/bench.yml` in the repository.
nbench runs the template on its own repository in
[.github/workflows/bench.yml](../.github/workflows/bench.yml); the
differences are described in
[Developing nbench](development.md#the-bench-workflow).

The workflow measures every pull request and the pushes to one branch, the
*kept branch*. The kept branch is the repository's default branch unless the
repository variable `NBENCH_BRANCH` names another one. Pushes to other
branches are not measured.

Each build of the kept branch performs these steps:

1. It downloads the `nbench-history` artifact of the latest earlier build of
   the kept branch that has one.
2. It runs `nbench run` against the latest run of the kept branch in that
   history, with `--fail-on regression`.
3. It adds its run to the history, prunes runs older than 365 days, retains
   at most 1000 runs and uploads the history as `nbench-history` again. It
   does so even when the gate failed.

A pull request build downloads the same history and compares its run with
the latest run of the kept branch. It fails on a regression and does not
modify the history.

Both kinds of build upload `nbench-explorer`, an explorer page containing the
history and the new run.

The workflow sets `NBENCH_MACHINE` to `ci`, so all its runs are attributed to
the same machine. Artifacts expire after 90 days, which is why every build of
the kept branch uploads the history again.

## Shared and self-hosted runners

Times measured on a shared runner vary with the other load on the host.
Instruction counts and other hardware event counts remain comparable,
provided the runner exposes hardware counters at all. On a shared runner,
judge only counts, for example with `fail_metrics=["instructions"]` in the
config.
GitHub-hosted runners provide no hardware counters. There, judge metrics
that do not depend on them, such as page faults, peak memory or values that
the benchmark reports itself.

Stable times require a self-hosted runner that runs nothing else during the
benchmark; set `runs-on` in the workflow accordingly. Assign it a fixed name
with `NBENCH_MACHINE` so that its runs are compared only with each other.
