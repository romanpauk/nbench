#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""nbench: runner and reports for comparing workloads.

A project writes nbench_conf.py:

    from nbench import *

    config = Config(suites=[Native("cases", "{build}/my_bench")])

and runs `nbench run -v old=build-a -v new=build-b`.
"""

from .collectors import usage
from .config import Config
from .counters import Counters
from .derive import Derive, difference, steady_state
from .metrics import Metric
from .parsers import gbench, native, regex
from .suites import Command, GoogleBenchmark, Native, Programs, Python
from .variants import Variant, cmake, worktree

__all__ = [
    "Command",
    "Config",
    "Counters",
    "Derive",
    "GoogleBenchmark",
    "Metric",
    "Native",
    "Programs",
    "Python",
    "Variant",
    "cmake",
    "difference",
    "gbench",
    "native",
    "regex",
    "same_file",
    "steady_state",
    "usage",
    "worktree",
]


def same_file(a, b):
    """Whether two paths name the same file (for Variant.verify)."""
    import os

    try:
        return os.path.samefile(a, b)
    except (OSError, TypeError):
        return False
