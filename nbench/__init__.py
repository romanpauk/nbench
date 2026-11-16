"""nbench: runner and reports for comparing workloads.

A project writes nbench_conf.py:

    from nbench import *

    config = Config(suites=[Native("cases", "{build}/my_bench")])

and runs `nbench run -v old=build-a -v new=build-b`.
"""

from .collectors import perf_stat, usage
from .config import Config, Table
from .derive import Derive, difference, steady_state
from .metrics import Metric
from .parsers import gbench, native, regex
from .suites import Command, GoogleBenchmark, Native, Programs, Python
from .variants import Variant, cmake, worktree

__all__ = ["Config", "Table", "Metric", "Variant", "Native",
           "GoogleBenchmark", "Command", "Programs", "Python", "Derive",
           "difference", "steady_state", "usage", "perf_stat", "regex",
           "native", "gbench", "cmake", "worktree", "same_file"]


def same_file(a, b):
    """Whether two paths name the same file (for Variant.verify)."""
    import os
    try:
        return os.path.samefile(a, b)
    except (OSError, TypeError):
        return False
