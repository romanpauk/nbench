#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

# The config of nbench's own bench workflow (.github/workflows/bench.yml).
#
# GitHub-hosted runners do not let a process count instructions or other
# hardware events, and their times vary with the load of the host. The gate
# therefore judges only metrics that the harness and nbench report without
# perf_event_open and that do not depend on the host's speed:
#
# - `minor_faults` of the suite `harness`, the overhead benchmark of
#   examples/overhead: the page faults of the measured loop per operation.
#   The loops touch no new memory, so the count is 0 for any iteration
#   count; a harness that faults in its loop faults at least once per
#   iteration. min_events=1000 keeps stray faults of the host out of the
#   gate.
# - `peak_rss_mb` of the suite `harness`: the peak resident memory of the
#   process, about 1.6 MB, independent of the iteration count. It moves by
#   a few hundred KB with the environment of the process, so abs_tol=1
#   judges only changes of more than 1 MB.
# - `work` of the suite `gate`, a count of work that is exactly reproducible
#   on any host (noise=0). The suite exists so that the workflow can test
#   the gate: NBENCH_CI_REGRESS=1 makes it report 10% more work, which
#   .github/bench/gate-test.sh expects the gate to reject.
#
# The overhead benchmark without the harness (the suite `raw`) reports only
# hardware counts and is left out.
#
#   cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
#   cmake --build build --target nbench_overhead
#   nbench run -C .github/bench/nbench_conf.py
#   .github/bench/gate-test.sh
import os

from nbench import Config, Metric, Python

from examples.overhead.nbench_conf import config as overhead

WORK = 100_000


def work(_case, _variant):
    """A fixed amount of work and its count. NBENCH_CI_REGRESS=1 adds 10%."""
    steps = WORK + (WORK // 10 if os.environ.get("NBENCH_CI_REGRESS") == "1" else 0)
    done = 0
    for _ in range(steps):
        done += 1
    return {"work": done}


config = Config(
    name="nbench",
    variant=overhead.variant,
    default_variants=overhead.default_variants,
    reference=overhead.reference,
    reports="build/nbench/reports",
    cache="build/nbench/cache",
    repetitions=1,
    metrics=[
        Metric("minor_faults", min_events=1000),
        Metric("peak_rss_mb", abs_tol=1),
    ],
    suites=[
        *[s for s in overhead.suites if s.name == "harness"],
        Python(
            "gate",
            ["work"],
            work,
            title="Gate self-test",
            primary="work",
            metrics=[Metric("work", "Work", "steps", noise=0)],
        ),
    ],
    # Times and hardware counts are never gated.
    fail_metrics=["work", "minor_faults", "peak_rss_mb"],
)
