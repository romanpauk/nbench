# The explorer

`explorer.html` in the reports directory, rewritten after every run (and by
`nbench explore`), is one page of every run there. Every result is a variant in
a run, with **dimensions**: the run's `machine` (`--machine NAME`, the config's
`machine`, `NBENCH_MACHINE`, else the host's short name), `branch`, `commit` and
tags (`--tag governor=performance`), and the variant's name (`variant`), its
matrix cell (`compiler=clang++`) and its own `Variant(dims={...})`; `git:REF`
adds `ref`. The bar above the tabs picks the run, the run it is compared with
(by default the one before it), the scope (machine, branch, the last N runs,
quick runs), and how every number shows: its value, relative to what it is
compared with, or both. In each mode a number is tinted green where better
and red where worse, deeper the further off. A table sorts by a column's header:
a variant's column by its ratio to the reference (to the baseline in
Compare), whichever way the numbers show. A commit links to its page in the
repository: the `origin` remote's web page (GitHub, GitLab, Gitea, Bitbucket;
credentials in the remote are left out), or the config's
`commit_url="https://git.example/p/commit/{commit}"`; runs recorded before
take the latest run's. Answers of `nbench query --json` and the agent
interface give it as `commit_url`.

- **Overview**: one run: each suite's geometric means against the reference,
  the gaps (as many as there are, by suite and ratio), what changed past its
  noise since the run compared with, unsteady cases and failures.
- **Cases**: the suites and their cases on the left. A suite shows a metric of
  every case under every variant, and a curve along a case parameter (time
  along `threads` is scaling). A case shows every metric with each repetition,
  and a metric over the runs: each run's best, the range of its repetitions,
  and a band of the earlier runs give or take their noise, with the steps out of
  it marked. A run on the trend shows what changed from the run before it,
  whether the counters moved with the time (the code or the host), and the
  `nbench ab` command that settles it.
- **Compare**: one metric, its columns by one dimension (variant, compiler,
  machine, branch, commit, a tag, run, or a case parameter: `case threads` is
  scaling), one value of it the baseline (1×). Each row is a case with what
  is chosen under "Same in a row" the same across it, so a row compares only
  results that differ in the columns' dimension. By default what the variant
  is stays the same and what the run is (machine, branch, commit, tags) does
  not; each is a chip to switch. A value is the latest run's of its row and
  column; when they come from more than one run or machine, each can first be
  divided by its own run's reference, which cancels the drift between
  sessions and machines (the only way their times compare).
- **Runs**: every run with its dimensions, its variants and its failures.

The view is in the address (`#tab=compare&dim=compiler&...`), so a link shows it.
The results are packed in the page (columns of numbers, gzip, unpacked by the
browser), and it loads nothing from the network. `nbench export -o FILE` writes
the packed results alone. `nbench import PATH...` copies runs into the reports
directory: run directories, `results.json` files, or another reports directory
(another machine's, a CI artifact's), each once by its id, and rewrites the
explorer.

`nbench run --baseline latest` (or `previous`: the run `query changes`
would compare it with, or a report directory) lists what changed past
each metric's noise since then; `--fail-on error|regression` sets the exit status
for CI. `nbench diff A B [--pair OLD=NEW]` does the same for two reports.
The lines, in order: how many metrics changed (`against BASELINE (...): N
metrics changed past their noise: ...`); the baseline (`the baseline: run
ID, a quick run of COMMIT, 3 commits before it (HEAD)`: the same commit, N
commits before, or not before it, where the project is a git repository;
and whether it was asked for less than this run; then `skipped ID: its
gate failed` for each failed gate's run the choice left out); the changes of the
metrics `--fail-on regression` judges, every one, each with the noise it
moved past (`judged (instructions): 3 worse, 0 better, 0 other past their
noise`); what was not compared, by name (`not compared: 1 new, 2 gone, 1 of
other iterations`, then `new`, `gone` and `resized` lines, a resized case
with its iterations before and now and why it calibrated anew); then the 60
largest changes of every metric (all of them when every metric is judged);
and last `N worse of KEYS, which --fail-on regression judges`. A case or
suite gone is listed, not failed; `--fail-gone` fails it too.

## The explorer's source

The page is an application in `explorer/` (TypeScript, Preact, Observable Plot),
built by Vite into one HTML file, `python/nbench/report/explorer.html`, which is
committed: nbench needs neither Node nor the network to write a page. The data
goes in its `nbench-data` slot.

```sh
cd explorer && npm ci
npm run dev        # http://localhost:5173/?fixture=nalloc: the fixtures in public/fixtures
npm run build      # type check, build, install into python/nbench/report/explorer.html
npm test           # the analysis, on the fixtures, against test/vectors.json
npx playwright install chromium-headless-shell && npm run e2e   # every view in a browser; screenshots in e2e/screens
```

A fixture is `nbench export -o explorer/public/fixtures/NAME.b64` of a reports
directory. `python3 python/tests/vectors.py` writes `explorer/test/vectors.json`: what
`python/nbench/analysis.py` computes from each fixture (changes, explanations, noise
bands, comparisons, flags), which the page's analysis must compute too. A test
fails when the file is not what the script writes, so a rule changed in one
language is changed in both. `src/data` unpacks the results into suites, cases and variants,
`src/analysis` is what is computed from them (changes, gaps, bands, comparisons),
`src/state` the view in the address and `src/ui` the tabs.
