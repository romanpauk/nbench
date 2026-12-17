# Inside

One reading of results, several front ends:

| module | |
|---|---|
| `store.py` | the reports directory: finding, loading (and upgrading) and importing runs |
| `model.py` | the runs as one model: runs, entries (a variant in a run, with its dimensions and reference), suites of cases, metric definitions |
| `analysis.py` | what is computed from it: noise, changes, gaps, explanations, noise bands, comparisons |
| `query.py` | the questions, answered as plain records; naming runs, `view` links |
| `cli.py`, `present.py` | `nbench query`, `diff`, `run --baseline` as text or JSON |
| `mcp.py` | `nbench mcp`: each question a tool, its schema from the query's signature |
| `jobs.py` | measurements started for an agent: `nbench run` or `ab` in a process of their own, kept in `.jobs/` |
| `report/` | report.md, and the explorer's data: the model packed (`dataset.py`) |
| `explorer/` | the explorer: `src/data/model.ts` reads the packed model, `src/analysis` holds the page's copy of the analysis' rules |

A metric's definition is the latest run's that defines it, for every run.

## Versions

Every run is kept the same way, small: `results.json` is compact JSON, each
value to six significant digits (a hundred times finer than the least noise of
any metric; the digits past it are noise, which no compression shrinks), and
the primary metric's median, worst, spread and noise are left out where its
every repetition is kept, which gives them back on loading. `nbench import`
keeps what it imports so too.

`results.json` carries `"schema"`, the version of its shape (`store.SCHEMA`);
the explorer's packed data carries its own (`dataset.SCHEMA`, which
`explorer/src/data/schema.ts` reads). What only adds, such as a key, a metric or a
field of a definition, keeps the version: readers ignore what they do not
know, and `store.fill` gives older documents what they lack (the page takes
added fields as optional). A change of shape or meaning raises it, with a step
in `store.STEPS` from the version before (a run's `selection`, `sizing`,
`gate` and `calibrated` were added so: a run without them is read as
recorded before them); `python/tests/schemas` keeps a document of
every version, and each must keep loading. A run of a newer version than
nbench reads is left out with a warning; data of another version than the page
reads is refused, saying to write the page again with `nbench explore`.
Answers of `nbench query --json` and of `nbench mcp` only gain fields.
