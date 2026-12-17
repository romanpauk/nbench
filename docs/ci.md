# CI

History files preserve runs between CI builds. A history can be a directory of
run files (`RUN.json.zst`, containing one run's `results.json`, typically a few
to a hundred KB each) or a single archive (`history.tar.zst`, storing all runs
compressed as one stream, usually about half the size). CI artifacts use the
single-archive format. All commands that read runs support history files,
including `query --dir`, `explore --dir`, `mcp`, and `run --baseline`.

```sh
nbench history add build/nbench/reports --to ci/history.tar.zst   # add each new run by id
nbench history prune ci/history.tar.zst --days 365 --keep main --runs 1000
nbench run --baseline ci/history.tar.zst --baseline-run branch:main --fail-on regression
nbench explore --dir ci/history.tar.zst -o ci/explorer.html       # last 200 runs
```

`--baseline-run` accepts the same run identifiers as queries (`branch:main`, a
full or partial commit, or a run id). If omitted, the baseline is the latest run
from the current machine. Any metric regression fails `--fail-on regression`;
`--fail-metrics instructions,phase/*` (or `fail_metrics` in the config) limits
gating to the specified metrics while still listing all changes. An unknown
metric name is an error rather than a filter that silently never matches.
`nbench query changes --metrics ...` and the agent interface apply the same
filter.

In a detached checkout, the branch name is taken from CI environment variables
(GitHub Actions and GitLab). Unless `--baseline-run` is given, the baseline is
the latest run from the same machine whose selection covers this run's; if none,
the latest run from that machine; otherwise the latest run whose gate did not
fail. Cases run with the baseline's iteration counts when available.

`examples/github/bench.yml` is a complete GitHub Actions workflow. Each build
of the tracked branch (the default branch, or the `NBENCH_BRANCH` repository
variable) downloads the previous build's `nbench-history` artifact, adds its
run, prunes history, and uploads the updated artifact. Pull requests compare
against the latest kept branch run, fail on regressions, and upload the
explorer page for both runs.

Times on shared runners vary with other workload on the machine. Use a
self-hosted runner named via `NBENCH_MACHINE` for stable timings; instruction
and event counts remain comparable on shared runners.
