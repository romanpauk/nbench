# Running

Each case runs in a fresh process for each variant, with address-space
randomization disabled and the variant order rotated between repetitions. Runs
execute side by side on separate physical cores: a single-threaded run uses one
core, with at most half the cores in a last-level cache group used at once. A
run with more threads uses an entire cache group; a run whose thread count
exceeds a group, or that is marked `alone`, uses the whole machine.

`--serial` runs one process at a time. `nbench ab` runs selected cases one at a
time in interleaved order and reports the best result for each variant; this is
the recommended way to compare a change on a host whose speed drifts between
measurements.

## Run limits

Run duration is configured on the command line, then the suite, then the
config; the more specific setting replaces the broader one.

| option | condition that ends a case |
|---|---|
| `--min-time 5ms` | the case has run this long, excluding paused time |
| `--max-wall 50ms` | the wall-clock duration reaches this value, including paused time (default: ten times the minimum time) |
| `--stable 2%` | two consecutive 1 ms spans agree on time per iteration within this fraction (in ppm: `0.1%`); for a multi-threaded case, two consecutive attempts agree |
| `--min-iterations 1000` | the case has run this many iterations, regardless of elapsed time; useful for counts such as instructions |
| `--iterations N` | the case runs exactly N iterations without calibration; run limits do not apply and nbench passes no limit flags to the program |
| `--budget 30s` | total runtime of the suite's programs is about this value; each program gets a share of core time, half of it as minimum time and most of it as wall time |
| `-r N` | run N repetitions, overriding the suite's repetition count |
| `--in-process` | run repetitions of a native case sequentially in one process instead of using a separate process for each variant |
| `--calibrate` | recalibrate iterations for every case instead of reusing the iterations of the comparison run (see below) |

Python suites are governed by their own function calls; the timing limits and
budget apply only to programs launched by nbench.

## Runs that compare

A case's counters per operation (instructions, cache misses, faults) include
work that happens once per case, such as the first cache fill, first frame, or
lazy index construction, averaged over all iterations. Such counts are
meaningful only when comparing the same iteration count. Because a case is
calibrated by elapsed time, its iteration count changes with machine speed and
load: under load it can vary by an order of magnitude, and per-operation counts
can shift by several percent.

For this reason, a case runs with the same iteration count as the run it is
compared with: `--baseline`'s run, or by default the run used by
`nbench query changes` (the latest run on the same machine and branch whose
selection covers this run's selection; see below). Iterations are recalibrated
only when:

- the comparison run has no iterations for the case (the case is new, failed
  there, or the suite does not calibrate, such as `Command` or `Python`),
- the suite's limits changed (`min_time`, `max_wall`, `min_iterations`,
  `stable`) on the command line, in the suite, or in the config,
- the comparison run's iterations now take longer than its wall-time limit, or
  less than one tenth of its minimum time (because the code or host changed
  speed), or
- `--calibrate` requests recalibration for every case.

Fixed-iteration cases (`iterations`) always run their configured count. Quick
and full runs share iterations: a minimum time of `(full, quick)` is one
setting for both. A quick run following a full run uses the full run's
iterations, as long as they fit the quick run's wall-time limit. The run output
reports how many cases reused another run's iterations; rerun cases that
calibrated despite an existing comparison run are listed with a reason under
`calibrated`.

Comparison is per operation only for runs with identical iteration counts. The
harness uses one loop for both fixed and calibrated iteration counts, so the
instruction count per iteration is the same apart from clock reads during
calibration checks. `NBENCH_MAIN` also places the main stack frame at a fixed
page offset regardless of command-line length (see below), so calibrated and
fixed runs produce comparable counts. Programs linked against an older nbench
header used two different loops (fixed-iteration runs were an instruction or
two per iteration different) and must be rebuilt to compare reliably.

A case with a different iteration count is still compared on non-per-operation
values (memory and the program's own values), and is listed as resized by
changes. Runs recorded before iteration reuse was introduced are treated as
always calibrated (`counts_kept` is false). A multi-threaded case runs attempts
until one meets the limit and reports the last, warmed attempt. With fixed
iterations it runs one attempt; counts of one-time per-thread work can differ
within normal noise.

A gate run (`--fail-on`) records its decision in the result (`gate`: `fail_on`,
`failed`, and the comparison run). A failed gate run is not used as a default
baseline by later runs: it is skipped by `query changes`, `--baseline previous`,
report-directory baselines, iteration reuse, and the explorer's default
comparison until another run replaces it. The baseline line names each skipped
run (`skipped ID: its gate failed`), and `latest` is not advanced to a failed
gate run. A failed gate run can still be used explicitly by naming it with
`--baseline-run ID`, using its directory with `--baseline`, or using
`--against ID`. A later run without a gate, or a passing gate, becomes a normal
baseline. Runs recorded before gate results were stored are treated as
accepted.

Each run records its selection (`selection`: suite filters `-s`, case filters
`-f`, quick/full mode, and variants) and how its iterations were determined
(`sizing`: source run, `--calibrate`, and suite limits). One run's selection
covers another's when it requested every case the other requested: no suite or
case filter, or the same filters; full mode, or quick when the other is quick;
and every variant the other requested. The default comparison run is the latest
run on the same machine and branch whose selection covers this run's; otherwise
it falls back to the latest run. This makes a filtered run compare against the
latest complete run rather than another filtered run made after it. A case
absent from another run is reported as gone only if this run requested it;
otherwise it is outside the selection. Runs recorded before selection was
tracked are treated as covering everything.

### Environment and stack placement

A case's counts depend on its code and iteration count, and on where its data
and stack reside in cache lines and pages. For the main thread, nbench holds
this placement fixed: the environment, program path, arguments, and (on Linux)
working directory as `PWD` all sit above `main`'s stack frame. `NBENCH_MAIN`
places `main`'s frame at a fixed offset in a page (`nbench::entry`), so cases
whose work depends on stack alignment produce the same counts regardless of
these strings. Without this placement, one alignment-sensitive case produced
four distinct counts as the environment grew by 16-byte steps, and cases in a
real project moved by seven instructions per operation with a 64-byte period.

Address-space randomization is disabled (`setarch -R`), so heap and mappings
start at the same addresses. Thread stacks are not fixed: both harness-created
and case-created threads have stacks mapped at addresses that can move with
process layout. Memory layout chosen by the program's own code also changes
when that code changes; that is a code change, not harness-induced variation.
A program that defines its own `main` must call `nbench::entry(argc, argv)`
instead of `nbench::main` to get the same placement. On Windows, the environment
and command line are not on the stack, but `nbench::entry` still places the
frame; it probes the stack through MinGW's `__chkstk_ms` from libgcc, which is
linked into the program.

### Timeouts and memory limits

`timeout` and `memory` can be set in `Config` and `Suite`, either as a single
value or as `{regex: value}`.

| option | behavior |
|---|---|
| `--timeout 10m` | kills a run still executing after this duration and fails with `timed out after 600 s`. Native program runs default to twenty times their wall-time limit, at least five minutes, unless configured; other suites have no default timeout. `0` disables the timeout. |
| `--memory 4G` | kills a run exceeding this memory limit, including swap. Suffixes K, M, G, T are powers of 1024. Failure text is `over the memory limit of 4 GiB`. |

Each run executes in its own session, so a timeout also terminates processes
started by the case. The memory limit uses a cgroup via `systemd-run --user
--scope` with cgroup v2. If no cgroup is available, a run with a memory limit
fails before starting rather than producing results that do not match the
requested limit.

## Run directory

Each run is stored under `build/nbench/reports/DATE-COMMIT/`, with `-2`, `-3`,
and so on appended when multiple runs share a directory name, and `latest`
linking to the last full run. A run directory contains:

- `report.md` — variants, host, summary, gaps, per-suite tables by group and
  metric section, thread scaling, disagreements, warnings, noisy cases,
  failures, and skipped cases
- `report.html` — the explorer page for that run
- `results.json` — aggregates, metric definitions, and run metadata
- `results.csv` — every run in the directory
- `raw/` — captured output of every run

A gap is a case where the reference's best result is worse than another
variant's by more than the configured threshold and the reference's noise,
along with the counters explaining where the extra work went. Warnings identify
config requirements that a run did not satisfy, such as a `derive` expression
or derived metric that no run of a variant provides (for example because its
parser does not emit a key), so a column of missing values is explained.

## Windows programs from WSL

nbench under WSL can run a Native suite's Windows build (a MinGW-w64 build of
[the harness](harness.md)) like a Linux build: a program whose file is a
Windows image (`MZ`) is launched through WSL interop. Because Windows launches
the process outside the Linux environment, some Linux mechanisms do not apply:

- `taskset` is replaced by the program pinning itself to the CPUs chosen by the
  scheduler (`--cpus 4`). `setarch -R` does not apply either; build with
  `-Wl,--disable-dynamicbase` so the image and stack stay at fixed addresses
  (the heap layout may still vary).
- A cgroup memory limit cannot be applied; a suite with a memory limit skips
  the run before starting.
- Environment variables reach the Windows process only when named in
  `WSLENV`.

Timeouts work by killing the WSL process that launched the Windows process.
The program can live on either the WSL filesystem or a Windows mount (`/mnt/c/...`).
If launched from a WSL path, its working directory is exposed as
`\\wsl.localhost\...`. Process startup takes roughly 60 ms longer.

CPU numbers on WSL come from WSL's virtual machine, which sees Windows logical
processors as its own CPUs (unless `.wslconfig` reduces them). These CPUs are
not pinned to specific Windows CPUs, and `/sys` reports the VM's topology: one
cache containing all cores. On a Ryzen 9 9950X, both topologies number the two
siblings of a core in the same way (2k, 2k+1), and nbench's eight-core groups
match the chiplets, but verify the topology on the actual host (for example
with Sysinternals `coreinfo`). Because the VM's virtual CPUs can move across
physical cores, a Linux program running beside a Windows program can share a
core; use `--serial` when comparing them.
