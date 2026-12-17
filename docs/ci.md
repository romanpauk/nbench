# CI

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
