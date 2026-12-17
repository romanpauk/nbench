# Queries and agents

## Questions

`nbench query WHAT` answers questions from a reports directory. It prints
human-readable text or, with `--json`, the same records returned to agents.

| WHAT | answer |
|---|---|
| `runs` | measured runs, including id, date, commit, branch, machine, tags, variants, and suites |
| `changes` | metrics that moved beyond noise from `--against` (default: the previous run on the same machine that covers this run's selection) to `--run`, classified as worse, better, or changed (neither clearly better nor worse), plus newly failed cases. Also reports what was not compared (`uncompared`: new, gone, resized). With a config, changes to `fail_metrics` are listed first and completely (`judged`), together with the relationship between the two runs' commits (`relation`). |
| `gaps` | cases where the reference variant trails the best variant, with the counters responsible for the difference |
| `case -s S -c C` | every metric of one case across all variants, relative to the reference, including repetitions and outliers |
| `trend -s S -c C [-m M]` | one metric over historical runs, showing the range of repetitions, the noise band of preceding runs, and steps outside that band |
| `compare -s S [--dim D]` | one metric along a dimension relative to a baseline value, with other dimensions held equal |
| `explain -s S -c C` | why a metric changed: whether the change exceeds noise and repetition spread, and whether it is explained by code (instructions), memory layout (cycles), or the host; also prints the `nbench ab` command to confirm it |

Runs are named consistently across commands: `latest`, `latest-full`,
`previous`, `-1`, `-2`, ... relative to the latest, an id or commit prefix, or
`branch:NAME` / `machine:NAME`. Query answers refer to runs by id; their `runs`
field lists each run's date, commit, branch, and machine once. Numbers are raw
values with `unit` and `better` direction. The reference value (or baseline
value) has `"reference": true` / `"base": true`; comparisons against it provide
`ratio`, where `null` means a ratio is undefined (for example, division by
zero). For `explain`, `real` is true or false when repetition spread is known,
and null when only the best result of each run was stored. Every answer includes
`view`, the explorer page showing that view. Lists are paginated with
`--limit` and `--offset`, along with their total count.

## Agents

`nbench mcp` exposes the same query interface as a read-only Model Context
Protocol server over stdio. Each tool corresponds to one query: `runs`,
`changes`, `gaps`, `case`, `trend`, `compare`, or `explain`, with the same
parameters. Answers always reflect the current reports directory, including
runs added since the previous call.

To register it in Claude Code from a project root:

```sh
claude mcp add nbench -- nbench mcp            # or: -- uv run nbench mcp
```

Or configure it for all contributors in `.mcp.json`:

```json
{"mcpServers": {"nbench": {"command": "nbench", "args": ["mcp"]}}}
```

With `--allow-run`, the agent can also start measurements. `start_run` and
`start_ab` launch `nbench run` or `nbench ab` as background jobs; `job` returns
the job state, the end of its log, and once complete either the run id (usable
with `changes` or `gaps`) or the ab comparison results for each variant. `jobs`
lists jobs and `cancel_job` stops one. Because these operations build and run
project code, they are disabled unless explicitly allowed.

A job runs in its own process, outlives the agent's session, and is serialized
with other jobs (concurrent measurements disturb each other). Job metadata and
logs are stored under `.jobs/` in the reports directory; `nbench jobs [ID]`
displays them.
