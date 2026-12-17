# The explorer

`explorer.html` is a single-page report for every run in a reports directory.
It is regenerated after every run and by `nbench explore`.

Each result is a variant within a run and has dimensions: the run's `machine`
(set with `--machine NAME`, the config's `machine`, `NBENCH_MACHINE`, or the
host's short hostname), `branch`, `commit`, and tags (`--tag
governor=performance`); the variant name (`variant`); its matrix cell (for
example `compiler=clang++`); and any `Variant(dims={...})`. Git-based variants
also include `ref`.

The toolbar selects the run, the run to compare against (default: the previous
run), the scope (machine, branch, last N runs, quick runs), and the display
mode for values: absolute, relative to the comparison run, or both. Values are
shaded green when better and red when worse, with stronger shading for larger
differences. Clicking a column header sorts by that column; variant columns sort
by their ratio to the reference (or baseline in Compare), independent of display
mode.

A commit links to its page in the source repository. The URL comes from the
`origin` remote (GitHub, GitLab, Gitea, or Bitbucket, with credentials removed),
or from `commit_url="https://git.example/p/commit/{commit}"` in the config. Runs
recorded before this setting existed use the latest run's value. `nbench query
--json` and the agent interface expose the same value as `commit_url`.

Tabs:

- **Overview**: summary of one run, including each suite's geometric mean
  relative to the reference, all gaps grouped by suite and ratio, changes past
  noise since the comparison run, unstable cases, and failures.
- **Cases**: suite and case navigation on the left. A suite view shows one
  metric across all cases and variants, plus a curve as a case parameter varies
  (for example time across `threads`). A case view shows every metric with each
  repetition, and a metric over historical runs with each run's best value, the
  range of its repetitions, and a noise band from earlier runs with outliers
  marked. For a selected run, it shows what changed from the previous run,
  whether counters moved with time (code or host effects), and the `nbench ab`
  command that can confirm the change.
- **Compare**: one metric with columns grouped by a dimension (variant,
  compiler, machine, branch, commit, tag, run, or case parameter such as `case
  threads`). One value is the baseline (1×). Each row is a case; dimensions
  selected under "Same in a row" are held equal across the row, so a row only
  compares results that differ along the column dimension. By default, variant
  dimensions stay fixed while run dimensions (machine, branch, commit, tags)
  can vary; each dimension is a toggle. Values come from the latest run for that
  row and column. When a row or column spans multiple runs or machines, values
  can first be normalized by their own run's reference to remove drift between
  sessions and machines.
- **Runs**: all runs with their dimensions, variants, and failures.

The active view is encoded in the URL fragment (`#tab=compare&dim=compiler&...`),
so views can be linked directly. Results are embedded in the page as columns
of numbers compressed with gzip and unpacked in the browser; the page makes no
network requests.

`nbench export -o FILE` writes the packed dataset alone. `nbench import
PATH...` copies runs into the reports directory from run directories,
`results.json` files, or another reports directory (for example another
machine's or a CI artifact), deduplicated by run id, and regenerates the
explorer.

## Baseline comparisons and gates

`nbench run --baseline latest` (or `previous`, or a report directory) lists
metrics that changed beyond their noise relative to that baseline.
`--fail-on error|regression` controls the exit status for CI. `nbench diff A B
[--pair OLD=NEW]` performs the same comparison between two reports.

The output lists, in order:

1. How many metrics changed (`against BASELINE (...): N metrics changed past
   their noise: ...`).
2. The baseline identity: run id, whether it was quick, commit and relation to
   the current commit (same commit, N commits behind, or not an ancestor), and
   whether it requested less than the current run. Failed-gate runs skipped
   from the baseline are listed as `skipped ID: its gate failed`.
3. Every change for metrics selected by `--fail-on regression`, each with the
   noise it exceeded (`judged (instructions): 3 worse, 0 better, 0 other past
   their noise`).
4. What was not compared, grouped by reason (`not compared: 1 new, 2 gone, 1
   of other iterations`), followed by `new`, `gone`, and `resized` lines. A
   resized case shows its old and new iteration counts and why it calibrated
   again.
5. The 60 largest changes for every metric (all changes when every metric is
   judged).
6. The final summary: `N worse of KEYS, which --fail-on regression judges`.

A missing case or suite is reported but does not fail the command unless
`--fail-gone` is given.

## Explorer source

The page source is in `explorer/` (TypeScript, Preact, Observable Plot) and is
built by Vite into a single file, `python/nbench/report/explorer.html`, which is
checked into the repository. nbench itself needs neither Node nor network access
to generate reports. Report data is inserted into the `nbench-data` slot.

```sh
cd explorer && npm ci
npm run dev        # http://localhost:5173/?fixture=nalloc: fixtures in public/fixtures
npm run build      # type-check, build, and install python/nbench/report/explorer.html
npm test           # analysis tests against test/vectors.json
npx playwright install chromium-headless-shell && npm run e2e   # browser tests; screenshots in e2e/screens
```

A fixture is generated with `nbench export -o explorer/public/fixtures/NAME.b64`
from a reports directory. `python3 python/tests/vectors.py` generates
`explorer/test/vectors.json` and `explorer/test/scales.json` from those fixtures
and from `python/nbench/analysis.py` and `python/nbench/scale.py`. Tests fail if
the committed files differ, so changes to analysis or scaling rules must be
made consistently in both Python and TypeScript.

`src/data` unpacks packed results into suites, cases, and variants;
`src/analysis` implements the analysis rules; `src/state` manages URL state; and
`src/ui` contains the tab views.
