# Running

Every case runs in a fresh process per variant, with address randomization off,
the variants' order rotated between repetitions. Runs go side by side on
separate physical cores: a single-thread run takes one core, at most half the
cores of a last-level cache group at once; a run with more threads takes a whole
group; a run with more threads than a group, or marked alone, takes the machine.
`--serial` runs one at a time. `nbench ab` runs chosen cases one at a time,
interleaved, and prints the best of each; it is how one change is judged on a
host whose speed drifts between minutes.

How long a case runs is set by the command line, else by its suite, else by the
config, each replacing the one after it:

| option | a case has run enough |
|---|---|
| `--min-time 5ms` | once it ran this long, unpaused |
| `--max-wall 50ms` | once it ran this long in wall time, paused or not (default: ten times its minimum time) |
| `--stable 2%` | once two spans in a row of a millisecond agree on its time per iteration within this (to a part per million: `0.1%`): a steady case ends in milliseconds; of a case of several threads, two attempts in a row |
| `--min-iterations 1000` | after these iterations, whatever its time: counts (instructions) need no more |
| `--iterations N` | after N iterations, not calibrated: the limits above mean nothing then, and nbench passes none |
| `--budget 30s` | the programs' runs in all take about this long: each gets its share of the cores' time, half of it its minimum time, most of it its wall time |
| `-r N` | N repetitions, in place of the suite's |
| `--in-process` | the repetitions of a native case in one process, one after another, rather than a process each interleaved with the other variants' |
| `--calibrate` | every case calibrates its iterations anew, rather than running those of the run it is compared with (below) |

Python suites measure as their functions do: the budget and the limits are of
the programs nbench runs.

## Runs that compare

A case's count per operation (instructions, misses, faults) holds what it
does once (a first fill of a cache, a first frame, an index built lazily)
over its iterations, so it is the same number only for the same
iterations. Calibrated by time, a case's iterations follow the machine's
speed and load (under load, tenfold between runs, and a count per
operation by several percent with them). So a case runs the
iterations of the run it is compared with: `--baseline`'s, else the run
that `nbench query changes` compares it with by default (the latest of its
machine, and branch, that covers what it asks for: below), and calibrates
only when

- that run has no iterations of it (a case new since, or one that failed
  there, or a suite whose programs do not calibrate: commands, Python),
- its suite's limits (`min_time`, `max_wall`, `min_iterations`, `stable`,
  of the command line, the suite and the config, as given) changed since,
- that run's iterations took more than its wall time now, or less than a
  tenth of its minimum time (its code, or the host, sped up or slowed down
  that much),
- or `--calibrate` asks for every case anew.

A case of fixed `iterations` runs those, as it always did. Quick and full
runs share iterations (a minimum time of `(full, quick)` is one limit as
given): a quick run after a full one runs the full one's, which a quick
run's wall time holds. The run says how many cases ran the iterations of
which run; its results list the cases that calibrated anew though that run
had them, with why (`calibrated`, and report.md's "Calibrated anew").

Which runs compare: per operation, two results of the same iterations. The
harness runs one loop for iterations it is given and for those it
calibrates, the same instructions an iteration (calibrating adds a clock
read at each of its few checks), and places main's frame where it always
is whatever the command line holds (below), so a count of calibrated
iterations compares with one of the same iterations given. A program built
with an older header ran two loops (the given one an instruction or two an
iteration more): rebuild it. A case of other iterations is not compared per
operation; its other values (memory, a program's own counts) are, and
changes lists it as resized. A run of an nbench before this, which
calibrated every case, is compared as it always was, its changes saying so
(`counts_kept` false). A case of several threads runs attempts until one
has run enough and reports the last, warm; given its iterations it runs
one attempt: their counts of what the threads do once differ by the noise
of such a case.

A gate's run (`--fail-on`) records what the gate decided (`gate`: its
`fail_on`, whether it `failed`, the run it was compared with). The run of a
gate that failed is never the run another is compared with by default (the
previous run of `query changes`, `--baseline previous` or a reports
directory, the iterations a run keeps, the explorer's run compared with),
so that a regression run again does not become the new normal: the
baseline line names each it left out (`skipped ID: its gate failed`), and
`latest` does not move to it. Named, it is used: `--baseline-run ID`, its
directory as `--baseline`, `--against ID`, as any run named is (no option
of its own: naming a run is how one is chosen). A later run without a gate,
or a gate that passed, is a baseline as always; a run recorded before runs
kept the gate's decision is taken as accepted.

A run records what it was asked to run (`selection`: the suites of `-s`,
the cases of `-f`, quick or full, the variants), and how its iterations
were found (`sizing`: the run they came from, `--calibrate`, each suite's
limits). A run's selection covers another's when it took every case the
other asks for: no suite or case filter, or the same; full, or quick as
the other; every variant of the other's. The run compared with by default
is the latest of the machine (and branch) whose selection covers this
run's, else the latest, so that a run of chosen suites is compared with the
latest run of every suite, not with a run of other suites after it; and
what a run lacks of another is gone only when it asked for it, else it is
outside its selection. A run recorded before runs kept their selection is
taken as the latest, as before, and its suites are not called gone.

What a case's counts depend on, then: its code and its iterations (above);
where its data and stack are, which the harness holds still for the main
thread: the environment, the program's path, its arguments (and on Linux
the working directory, as `PWD`) are on the stack above main's frame, and
`NBENCH_MAIN` places main's frame at one offset in a page (`nbench::entry`)
whatever they hold, so that a case whose work follows where its stack is
in a line or a page (a buffer aligned on the way) counts the same under
any of them (unplaced, one such case took four counts as the environment
grew by 16 bytes at a time, and cases of a real project moved by 7
instructions an operation with a period of 64 bytes). Address
randomization is off (setarch -R), so the heap and the mappings start
where they did. Not held: the stacks of threads (the harness's and a
case's own, each mapped where nothing of the process's size moves them),
what the program's own code places (a change of the code moves its
layout: that is a change of the code), and a program with a main of its
own, which calls `nbench::entry(argc, argv)` rather than `nbench::main` to
have it. On Windows the environment and the command line are not on the
stack; `nbench::entry` places the frame all the same (its variable
`alloca` probes the stack through MinGW's `___chkstk_ms`, of libgcc,
linked in).

What a run of a program may take before nbench kills it is set the same way
(`timeout` and `memory` in Config and Suite, a value or `{regex: value}`):

| option | a run is killed, and fails with this as its error |
|---|---|
| `--timeout 10m` | still running after this: "timed out after 600 s". A native program's run gets twenty times its wall time, at least five minutes, unless set; other suites' none; `0` for none |
| `--memory 4G` | using more memory than this, swap included (K, M, G, T are powers of 1024): "over the memory limit of 4 GiB" |

A run is a session of its own, so a timeout kills what it started too, and so
does stopping nbench. The memory limit is a cgroup's (`systemd-run --user
--scope`, cgroup v2): where there is none, a run with a memory limit stops
before it starts, as its results would not be of what was asked.

## Windows programs, from WSL

nbench in WSL runs a Native suite's Windows build (a MinGW-w64 build of
[the harness](harness.md)) as it runs a Linux one: a program whose file is a
Windows image (`MZ`), where WSL's interop runs it, is one. WSL starts it on Windows,
outside WSL's Linux, so what reaches a Linux process does not reach it:

- taskset: the program pins itself to the CPUs the scheduler chose
  (`--cpus 4`); and setarch -R: its address randomization is its image's,
  so build it with `-Wl,--disable-dynamicbase` (its image and stack are then
  where they were the last time; the heap is not quite);
- a cgroup: a memory limit for its suite stops the run before it starts;
- the environment: a suite's or variant's variables reach it only as
  `WSLENV` names them.

A timeout kills it: killing the WSL process that started it ends it. It runs
from any path of WSL's (its working directory is then `\\wsl.localhost\...`)
or of Windows' (`/mnt/c/...`), and takes some 60 ms more to start. The CPU
numbers are WSL's, given to Windows as its own: WSL's virtual machine has as
many CPUs as Windows has logical processors (unless `.wslconfig` gives it
fewer), but its CPUs are not pinned to them, and its topology in /sys (cores,
caches) is the VM's, which says one cache of all; on a Ryzen 9 9950X both
number a core's two siblings alike (2k, 2k+1) and nbench's groups of eight
cores are the chiplets, but check your host's (Sysinternals coreinfo). The
VM's CPUs float over all of Windows', so a Linux program run beside a
Windows one may share its core: compare the two with `--serial`.

A run's directory (`build/nbench/reports/DATE-COMMIT/`, `-2`, `-3`... after
the name of a run of the same second; `latest` links the last full run) holds `report.md`, `report.html` (the explorer of that run),
`results.json` (aggregates, metric definitions, the run), `results.csv` (every
run) and `raw/` (every run's output). The markdown report gives the variants and
host, a summary, the **gaps** (cases where the reference's best is worse than
another variant's by more than the threshold and its own noise, with the
counters where it spends more), every suite by group and metric section, scaling
over `threads:N`, disagreements, warnings, noisy cases, failures and skipped
cases. A warning names what the config asks for and does not get: a `derive`
expression or a derivation's metric that no run of a variant has (a variant
whose parser does not give the key), so that a column of "–" says why.
