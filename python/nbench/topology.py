#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""The host's CPUs: physical cores, last-level cache groups, and an order
that takes one CPU per core before any sibling."""

import os
from pathlib import Path
from typing import Any


def parse_cpus(text):
    """A taskset list (0-3,8,10-11) as a set of CPU numbers."""
    cpus: set[int] = set()
    for part in text.split(","):
        low, _, high = part.partition("-")
        cpus.update(range(int(low), int(high or low) + 1))
    return cpus


def allowed_cpus(text=None):
    return parse_cpus(text) if text else set(os.sched_getaffinity(0))


def cpu_cores(allowed):
    """Allowed CPUs grouped by physical core."""
    by_core: dict[Any, list[int]] = {}
    for cpu in sorted(allowed):
        topology = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology")
        try:
            key = (
                (topology / "physical_package_id").read_text().strip(),
                (topology / "core_id").read_text().strip(),
            )
        except OSError:
            key = ("", str(cpu))
        by_core.setdefault(key, []).append(cpu)
    return list(by_core.values())


def cache_groups(cores):
    """Indexes of the cores that share a last-level cache. A virtual machine
    may report one cache for many cores; groups of eight are then assumed, as
    in one chiplet of current AMD processors."""
    by_cache: dict[str, list[int]] = {}
    for index, cpus in enumerate(cores):
        path = Path(
            f"/sys/devices/system/cpu/cpu{cpus[0]}/cache/index3/shared_cpu_list"
        )
        key = path.read_text().strip() if path.exists() else ""
        by_cache.setdefault(key, []).append(index)
    groups = list(by_cache.values())
    if len(groups) == 1 and len(groups[0]) > 8:
        groups = [groups[0][i : i + 8] for i in range(0, len(groups[0]), 8)]
    return groups


def cpu_order(cores):
    """CPUs one per core first, then their siblings."""
    order: list[Any] = []
    level = 0
    while len(order) < sum(map(len, cores)):
        order += [cpus[level] for cpus in cores if len(cpus) > level]
        level += 1
    return order


def cpu_model():
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    import platform

    return platform.processor() or platform.machine()


class Host:
    """The CPUs a run may use and how they share caches."""

    def __init__(self, cpus=None):
        self.allowed = allowed_cpus(cpus)
        self.cores = cpu_cores(self.allowed)
        self.groups = cache_groups(self.cores)
        self.order = cpu_order(self.cores)
        self.widest = max(map(len, self.groups))

    def placement(self, threads):
        """Where a job of this many threads runs by default."""
        if threads <= 1:
            return "core"
        return "group" if threads <= self.widest else "alone"
