# Internals

This page describes how the Python package is organized and how nbench
stores and versions results. It also lists how nbench reads runs and
programs from older versions.

## Package layout

The package is in [python/nbench](../python/nbench). One group of modules
measures and writes a run:

| Module | Description |
|---|---|
| `config.py` | Loads the project's `nbench_conf.py`. |
| `variants.py` | Defines variants and the steps that prepare them, such as Git worktrees and CMake builds. |
| `suites.py` | Defines suites: where their cases come from, how a case runs and how its output is read. |
| `settings.py` | Combines the run limits of the command line, the suites and the config. |
| `counters.py` | Chooses the hardware counters of a suite and resolves perf event names to the events that the harness takes. |
| `collectors.py` | Wraps a command to add metrics of the whole process, such as `perf stat`. |
| `parsers.py` | Turns the output of one run into metrics. It implements the nbench protocol, the Google Benchmark format and regular expressions. |
| `topology.py` | Reads the host's CPUs, physical cores and last-level cache groups. |
| `scheduler.py` | Runs jobs pinned to cores, side by side where they do not disturb each other. |
| `runner.py` | Runs every case of every suite under each variant and writes the run directory. |
| `aggregate.py` | Reduces the repetitions of a case and variant to one result. |
| `derive.py` | Computes derived metrics within a run and across the cases of a suite. |
| `document.py` | Builds the results document of a run. |
| `meta.py` | Records the run's commit, host and compared artifacts. |
| `metrics.py` | Defines metrics: what a key means, which direction is better and how much it varies between runs. |

The other group reads results:

| Module | Description |
|---|---|
| `store.py` | Finds and loads runs from a reports directory, a history or an archive, upgrades old documents and imports runs. Every reader loads runs through it. |
| `history.py` | Adds runs to histories and prunes them, as CI keeps them. |
| `model.py` | Holds runs, entries, suites, cases and metric definitions. An entry is one variant in one run, with its dimensions and its reference. |
| `analysis.py` | Computes noise, changes, gaps, explanations, noise bands and comparisons. |
| `query.py` | Answers queries with plain records. It also names runs and builds `view` links. |
| `cli.py`, `present.py` | Print the answers of `nbench query`, `diff` and `run --baseline` as text or JSON. |
| `mcp.py` | Implements `nbench mcp`, which offers the query functions as tools with schemas generated from their signatures. |
| `jobs.py` | Runs `nbench run` or `nbench ab` in the background for agents and records them under `.jobs/` in the reports directory. |
| `scale.py` | Chooses units and decimals for displayed numbers. |
| `report/` | Writes `report.md` and packs the explorer's data (`dataset.py`). |

The explorer's source in [explorer](../explorer) reads the packed data with
`src/data/model.ts` and reimplements the rules of `analysis.py` in
`src/analysis`. [Developing nbench](development.md#the-explorer-source)
describes how the two are kept in agreement.

When runs define a metric differently, every run uses the definition from
the latest run that defines the metric.

## Result storage

Each run stores its results in `results.json`, which nbench keeps small:

- The file is compact JSON.
- Values have six significant digits. This is about a hundred times finer
  than the smallest noise of any metric, and further digits would only store
  noise.
- When every repetition of a result is kept, the median, worst value, spread
  and noise of the primary metric are left out, because nbench computes them
  again when it loads the run.

`nbench import` stores imported runs in the same form.

## Versions

`results.json` has a `schema` field with the version of its format. The
current version is `store.SCHEMA` in [store.py](../python/nbench/store.py).
The explorer's packed data has a version of its own, `dataset.SCHEMA` in
[report/dataset.py](../python/nbench/report/dataset.py), which
`explorer/src/data/schema.ts` reads.

Adding a field does not change the version. This applies to new keys,
metrics and fields of metric definitions. Readers ignore fields they do not
know, and `store.fill` gives older documents default values for fields they
lack. The explorer treats new fields as optional.

Changing the shape or meaning of an existing field increments the version.
Such a change also adds a step to `store.STEPS` that converts a document of
the previous version. When nbench loads a document, it applies the steps in
order and then fills in missing fields.
[python/tests/schemas](../python/tests/schemas) keeps a sample document of
every version, and a test checks that each one still loads.

A run written by a newer version of nbench than the reader supports is left
out with a warning. The explorer rejects data of a version it does not
support and asks you to generate the page again with `nbench explore`. The
JSON answers of `nbench query --json` and `nbench mcp` only gain fields over
time.

## Runs from older versions

nbench reads runs recorded by older versions. Fields that those versions did
not record get these defaults:

- A run without a recorded selection has no known suite filter, case filter
  or variant list. nbench prefers a run whose selection covers the new run as
  the default comparison run, and it uses a run without a selection only
  when there is no such run. The baseline line says
  `recorded before runs kept what they were asked for`. When nbench decides
  which cases are gone, it assumes that such a run asked for every case if
  it had no case filter and was a full run. Because it does not know the
  suite filter, it does not report a missing suite as gone.
- A run without a record of how its iterations were sized counts as having
  calibrated every case afresh, and `counts_kept` is false. A new run can
  still take its iteration counts from it. Because the old run did not record
  its limits, nbench cannot tell whether they changed, and it reuses the
  counts.
- A run without a gate record counts as accepted. It can be a baseline like
  any other run.
- A run without a commit link uses the link of the latest run that has one.
  This applies to the explorer and to `commit_url` in `nbench query --json`.
- A run without an id is identified by its metadata.

Metrics renamed with `Config(renamed=...)` are read under their new names in
older runs too. See [Configuration](configuration.md).

### Programs built with an older header

nbench reads only version 3 of the [output
protocol](writing-benchmarks.md#the-output-protocol). A program built with
an older header reports an older version or none, and its runs fail with an
error that says so:

```
the program says no nbench protocol version: built with an older nbench header? rebuild it with this nbench's cpp/include/nbench (protocol 3)
```

A program that rejects an option nbench passes fails with a similar hint.

Older headers also ran fixed and calibrated iterations in two different
loops, which differed by an instruction or two per iteration. Rebuild such a
program before you compare its counts with those of a current build.
