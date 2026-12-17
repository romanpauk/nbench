# Queries and agents

## Questions

`nbench query WHAT` answers from the runs of the reports directory, as text or
`--json`: the same records an agent gets.

| WHAT | answers |
|---|---|
| `runs` | what has been measured: each run's id, date, commit, branch, machine, tags, variants, suites |
| `changes` | what moved past its noise from `--against` (default: the previous run on the machine, one that covers the run's selection first) to `--run`: worse, better, or changed (no better way), and cases that newly failed; what was not compared (`uncompared`: new, gone, resized); with the config, the changes of its `fail_metrics` first, every one (`judged`), and how the earlier run's commit stands to the later's (`relation`) |
| `gaps` | where a reference is behind the best variant compared with it, with the counters where it spends more |
| `case -s S -c C` | every metric of a case under every variant, against the reference, with repetitions and what stands out |
| `trend -s S -c C [-m M]` | a metric of a case over the runs, each with the range of its repetitions and the noise band of the runs before; steps out of it marked |
| `compare -s S [--dim D]` | a metric along a dimension against a baseline value, the others held equal |
| `explain -s S -c C` | why a metric moved: past its noise and its repetitions' spread or not; the code (instructions), layout or memory (cycles), or the host; and the `nbench ab` command that confirms it |

A run is named the same way everywhere: `latest`, `latest-full`, `previous`,
`-1`, `-2`... from the latest, an id or commit prefix, or `branch:NAME`,
`machine:NAME`. An answer names runs by id, and its `runs` gives each one's
date, commit, branch and machine once. Numbers are raw, with their `unit` and
which way is `better`; the reference's own value says `"reference": true` (a
baseline's `"base": true`) where the others give their `ratio`, so a ratio of
`null` is only one that cannot be (against 0). `explain`'s `real` is true or
false when the repetitions' spread is known, null when only each run's best
was kept. Every answer has `view`, the explorer page showing it, and lists are
limited (`--limit`, `--offset`) with their total.

## Agents

`nbench mcp` gives the same questions as tools of a Model Context Protocol
server (stdio, read-only), for an agent tracking a project's numbers. Each tool
is one of `runs`, `changes`, `gaps`, `case`, `trend`, `compare`, `explain`, with
the parameters above; it answers from the reports directory as it is at each
call, so runs made meanwhile are there. In Claude Code, from the project's root:

```sh
claude mcp add nbench -- nbench mcp            # or: -- uv run nbench mcp
```

or, for everyone working on the project, in its `.mcp.json`:

```json
{"mcpServers": {"nbench": {"command": "nbench", "args": ["mcp"]}}}
```

With `--allow-run` the agent can measure too: `start_run` and `start_ab` start
`nbench run` or `nbench ab` as a job in the background, `job` gives its state,
the end of its log and, when it is done, the run's id (to ask `changes` or
`gaps` of) or an ab's cases under each variant; `jobs` lists them and
`cancel_job` stops one. They build and run the project's code, so they are off
unless allowed. A job runs in a process of its own, which outlives the agent's
session, one at a time (two measurements at once disturb each other), and is
kept in the reports directory's `.jobs/`; `nbench jobs [ID]` shows them.
