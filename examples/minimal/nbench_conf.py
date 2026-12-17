#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

# nbench config of the minimal example: one program of cases, run under two
# builds.
#
#   cmake -S . -B build/a && cmake --build build/a
#   nbench run -C examples/minimal/nbench_conf.py -v a=build/a -v b=build/b
#   nbench run -C examples/minimal/nbench_conf.py -v base=git:main -v new=cmake:
from nbench import Config, Metric, Native, cmake

# One program, two suites. A case is a measured thing named by its
# parameters; a metric is a quantity of it.
config = Config(
    name="minimal",
    # -v NAME=DIR: {build} is DIR; git:REF and cmake:OPTIONS build with this
    build=[cmake(targets=["nbench_example"])],
    # hardware counters: the harness's six by default; others by perf's
    # names, each a metric of its own (Counters in docs/configuration.md):
    # counters=Counters({"cycles": "cycles:u", "llc_misses": "LLC-load-misses:u"}),
    suites=[
        Native(
            "work",
            "{build}/nbench_example",
            title="Work",
            include="^(hash|sum|parallel|own)",
            params=r"^(?P<workload>[a-z]+)(?:/(?P<words>\d+))?",
            quick=["hash", "sum/4096", "parallel/threads:2"],
            metrics=[
                Metric(
                    "words_read", "Words read", "per op", better=None, section="cache"
                )
            ],
        ),
        # latency: the whole loop per call, and latency/mix: one call's
        # percentiles (p50_ns ... max_ns), a case of its own
        Native(
            "latency",
            "{build}/nbench_example",
            title="Latency",
            include="^latency$",
            min_time="0.5s",
            primary="p99_ns",
        ),
    ],
)
