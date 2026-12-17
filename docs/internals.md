# Inside

nbench stores results once and exposes them through several front ends:

| module | responsibility |
|---|---|
| `store.py` | reports directory: locating, loading, upgrading, and importing runs |
| `model.py` | unified model: runs, entries (a variant in a run with its dimensions and reference), suites, cases, and metric definitions |
| `analysis.py` | derived analysis: noise, changes, gaps, explanations, noise bands, and comparisons |
| `query.py` | queries returning plain records; run naming and `view` links |
| `cli.py`, `present.py` | text and JSON output for `nbench query`, `diff`, and `run --baseline` |
| `mcp.py` | `nbench mcp`: exposes query functions as tools with schemas generated from their signatures |
| `jobs.py` | background measurements for agents: runs `nbench run` or `ab` in a separate process and records them under `.jobs/` |
| `report/` | Markdown report generation and explorer data packing (`dataset.py`) |
| `explorer/` | TypeScript explorer source; `src/data/model.ts` reads packed data and `src/analysis` reimplements the analysis rules |

For every run, a metric uses the definition from the latest run that defines
that metric.

## Versions

Results are stored compactly. `results.json` is compact JSON, values are
stored with six significant digits (about one hundred times finer than the
smallest metric noise, since extra digits are noise), and the primary metric's
median, worst value, spread, and noise are omitted when every repetition is
retained, since they can be reconstructed on load. `nbench import` keeps
imported results in the same form.

`results.json` has a `"schema"` field (`store.SCHEMA`). Explorer data has its own
version (`dataset.SCHEMA`, read by `explorer/src/data/schema.ts`). Adding new
fields (a key, metric, or definition field) does not change the schema version:
readers ignore unknown fields, and `store.fill` supplies missing fields with
defaults for older documents (the explorer treats newly added fields as
optional).

Changing the shape or meaning of existing fields requires incrementing the
schema version and adding a transformation step to `store.STEPS` from the
previous version. Previous additions handled this way include a run's
`selection`, `sizing`, `gate`, and `calibrated` fields; runs without these
fields are interpreted as recorded before those fields existed.
`python/tests/schemas` keeps a sample document for every schema version and
verifies that each still loads.

A run written by a newer nbench version than the reader supports is omitted
with a warning. Explorer data from a schema version the page does not support is
rejected, with an instruction to regenerate the page using `nbench explore`.
JSON answers from `nbench query --json` and `nbench mcp` are additive and only
gain fields over time.
