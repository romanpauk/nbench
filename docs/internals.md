# Internals

## Package layout

The package is in [python/nbench](../python/nbench). The following modules
measure and record a run:

| Module | Description |
|---|---|
| `config.py` | Loads the `nbench_conf.py` of the project. |
| `variants.py` | Defines variants and the steps that prepare them, such as Git worktrees and CMake builds. |
| `suites.py` | Defines suites: the source of their cases, how a case is executed and how its output is parsed. |
| `settings.py` | Merges the run limits of the command line, the suites and the config. |
| `counters.py` | Selects the hardware counters of a suite and resolves perf event names to the event specifications that the harness accepts. |
| `collectors.py` | Wraps a command to collect whole-process metrics, such as `perf stat`. |
| `parsers.py` | Converts the output of one run into metrics. It implements the nbench protocol, the Google Benchmark format and regular expressions. |
| `topology.py` | Reads the CPUs, physical cores and last-level cache groups of the host. |
| `scheduler.py` | Runs jobs pinned to cores, concurrently where they do not interfere. |
| `runner.py` | Runs every case of every suite under each variant and writes the run directory. |
| `aggregate.py` | Reduces the repetitions of a case and variant to one result. |
| `derive.py` | Computes derived metrics within a run and across the cases of a suite. |
| `document.py` | Builds the results document of a run. |
| `meta.py` | Records the commit, host and compared artifacts of the run. |
| `metrics.py` | Defines metrics: the meaning of a key, the better direction and the expected variation between runs. |

The following modules read results:

| Module | Description |
|---|---|
| `store.py` | Locates and loads runs from a reports directory, a history or an archive, upgrades old documents and imports runs. All readers load runs through it. |
| `history.py` | Appends runs to histories and prunes them, as CI maintains them. |
| `model.py` | Holds runs, entries, suites, cases and metric definitions. An entry is one variant in one run, with its dimensions and its reference. |
| `analysis.py` | Computes noise, changes, gaps, explanations, noise bands and comparisons. |
| `query.py` | Answers queries with plain records, names runs and builds `view` links. |
| `baselines.py` | Chooses the baseline of each case of `nbench run --baseline`: the latest earlier run that holds it, or the one run named. |
| `cli.py`, `present.py` | Format the answers of `nbench query`, `diff` and `run --baseline` as text or JSON. |
| `mcp.py` | Implements `nbench mcp`, which exposes the query functions as tools with schemas generated from their signatures. |
| `jobs.py` | Runs `nbench run` or `nbench ab` in the background for agents and records the jobs under `.jobs/` in the reports directory. |
| `scale.py` | Selects units and decimal places for displayed numbers. |
| `report/` | Writes `report.md` and packs the explorer data (`dataset.py`). |

The explorer source in [explorer](../explorer) reads the packed data with
`src/data/model.ts` and reimplements the rules of `analysis.py` in
`src/analysis`. [Developing nbench](development.md#the-explorer-source)
describes how the two implementations are kept consistent.

When runs define a metric differently, the definition from the latest run
that defines the metric applies to all runs.

## Result storage

Each run stores its results in `results.json`, which is kept compact:

- The file is minified JSON.
- Values are rounded to six significant digits. This resolution is about a
  hundred times finer than the smallest noise of any metric; further
  digits would record only noise.
- When every repetition of a result is kept, the median, worst value,
  spread and noise of the primary metric are omitted, because nbench
  recomputes them when it loads the run.

`nbench import` stores imported runs in the same format.

## Versions

The `schema` field of `results.json` holds the format version. The current
version is `store.SCHEMA` in [store.py](../python/nbench/store.py). The
packed explorer data has a separate version, `dataset.SCHEMA` in
[report/dataset.py](../python/nbench/report/dataset.py), which
`explorer/src/data/schema.ts` reads.

Adding a field, such as a new key, metric or field of a metric definition,
does not change the version. Readers ignore unknown fields, and
`store.fill` supplies defaults for fields that older documents lack. The
explorer treats new fields as optional.

Changing the shape or meaning of an existing field increments the version
and adds a step to `store.STEPS` that converts a document from the previous
version. On load, nbench applies the steps in order and then fills in
missing fields. [python/tests/schemas](../python/tests/schemas) contains a
sample document of every version, and a test verifies that each still
loads.

A run written by a newer nbench than the reader supports is skipped with a
warning. The explorer rejects data of an unsupported version and instructs
the user to regenerate the page with `nbench explore`. The JSON output of
`nbench query --json` and `nbench mcp` only gains fields over time.

## Runs from older versions

nbench reads runs recorded by older versions. Fields that those versions
did not record take these defaults:

- A run without a recorded selection has no known suite filter, case filter
  or variant list. As the default comparison run of `nbench query changes`,
  nbench prefers a run whose selection covers the new run and falls back to
  a run without a selection only if no such run exists. Named as the
  baseline, its line reads `recorded before runs kept what they were asked
  for`. To determine which
  cases are gone, nbench assumes that such a run requested every case if it
  had no case filter and was a full run. Because the suite filter is
  unknown, a missing suite is not reported as gone.
- A run without a record of how its iterations were sized is treated as
  having calibrated every case afresh, with `counts_kept` false. A run that
  recorded one source of its iteration counts, `sizing.from` as one id, is
  read as the list of that id. A new run
  can still reuse its iteration counts. Because the old run did not record
  its limits, nbench cannot detect a change in them and reuses the counts.
- A run without a gate record is treated as accepted and can serve as a
  baseline like any other run.
- A run without a commit link inherits the link of the latest run that has
  one. This applies to the explorer and to `commit_url` in
  `nbench query --json`.
- A run without an id is identified by its metadata.

Metrics renamed with `Config(renamed=...)` are read under their new names
in older runs as well. See [Configuration](configuration.md).

### Programs built with an older header

nbench reads only version 4 of the [output
protocol](writing-benchmarks.md#the-output-protocol). A program built with
an older header reports an older version or none, and its listing and runs
fail with this error:

```
the program says no nbench protocol version: built with an older nbench header? rebuild it with this nbench's cpp/include/nbench (protocol 4)
```

A program built with an older header lists only names, so `nbench list`
and `nbench run` stop at its suite with this error. A program that rejects
an option passed by nbench fails its runs with a similar hint.

Older headers ran fixed and calibrated iterations in two separate loops,
which differed by one or two instructions per iteration. Rebuild such a
program before comparing its counts with those of a current build.
