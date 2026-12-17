#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

# nbench's own overhead benchmark, run by nbench itself: the cases of
# examples/overhead/bench.cpp through the harness, and the same loops without
# it (-DOVERHEAD_RAW), as two suites.
#
#   cmake -S . -B build && cmake --build build
#   nbench run -C examples/overhead/nbench_conf.py
#   nbench run -C examples/overhead/nbench_conf.py -v this=build
from pathlib import Path

from nbench import Command, Config, Metric, Native, Variant, cmake, regex

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
ITERATIONS = 2_000_000
BATCH_OPERATIONS = 64


def variant(name, value):
    return Variant(name, build=value)


config = Config(
    name="overhead",
    build=[cmake(targets=["nbench_overhead", "nbench_overhead_raw"])],
    variant=variant,
    default_variants=lambda _run: [variant("this", str(BUILD))],
    reference="this",
    reports="build/overhead/reports",
    cache="build/overhead/cache",
    repetitions=1,
    quick_repetitions=1,
    suites=[
        Native(
            "harness",
            "{build}/nbench_overhead",
            title="Through the harness",
            include="^overhead/",
            params=r"^overhead/(?P<workload>[a-z]+)$",
            primary="instructions",
            metrics=[
                Metric("instructions", "Instructions", "per operation", section="cpu")
            ],
        ),
        Command(
            "raw",
            {
                "overhead/hash": (
                    f"{{build}}/nbench_overhead_raw overhead/hash {ITERATIONS}"
                ),
                "overhead/batch": (
                    f"{{build}}/nbench_overhead_raw overhead/batch "
                    f"{ITERATIONS // BATCH_OPERATIONS}"
                ),
            },
            title="Without the harness",
            parse=regex(r'"instructions_per_op":(?P<instructions>[0-9.eE+-]+)'),
            primary="instructions",
            metrics=[
                Metric("instructions", "Instructions", "per operation", section="cpu")
            ],
        ),
    ],
)
