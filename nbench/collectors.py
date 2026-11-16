"""Collectors wrap a command and add metrics of the whole process."""

import re
import shutil
import subprocess

TIME_LINE = re.compile(r"^NBENCH_TIME ([\d.]+) ([\d.]+) ([\d.]+) (\d+) (\d+) "
                       r"(\d+) (\d+) (\d+)$", re.M)


class Collector:
    def available(self):
        return True

    def metrics(self):
        """What the collector's keys are."""
        return []

    def argv(self):
        return []

    def parse(self, stdout, stderr, returncode):
        return {}


class Time(Collector):
    """/usr/bin/time: wall, user and system seconds, peak resident memory,
    minor and major faults and context switches."""

    path = "/usr/bin/time"

    def metrics(self):
        from .metrics import Metric
        return [Metric("peak_mb", "Peak RSS", "MB", section="memory"),
                Metric("faults", "Page faults", "per run", section="process"),
                Metric("major_faults", "Major faults", "per run",
                       section="process"),
                Metric("switches", "Context switches", "per run",
                       section="process")]

    def available(self):
        return shutil.which(self.path) is not None

    def argv(self):
        return [self.path, "-f", "NBENCH_TIME %e %U %S %M %R %F %w %c"]

    def parse(self, stdout, stderr, returncode):
        found = TIME_LINE.search(stderr)
        if not found:
            return {}
        wall, user, system, rss, faults, major, waits, preempted = \
            found.groups()
        return {"wall_s": float(wall), "user_s": float(user),
                "sys_s": float(system), "cpu_s": float(user) + float(system),
                "peak_mb": int(rss) / 1024, "faults": int(faults),
                "major_faults": int(major),
                "switches": int(waits) + int(preempted)}


# perf events by metric key, in order of preference.
PERF_EVENTS = {"instructions": "instructions:u", "cycles": "cycles:u",
               "l2_misses": "cache-misses:u",
               "dtlb_misses": "dTLB-load-misses:u",
               "dram_fills": "ls_dmnd_fills_from_sys.dram_io_all:u",
               "branch_misses": "branch-misses:u",
               "l1d_misses": "L1-dcache-load-misses:u"}


class PerfStat(Collector):
    """perf stat with the first `limit` events the host's perf accepts, so
    that they fit the core's counters and are counted without sharing. Adds
    ipc when it has instructions and cycles."""

    def __init__(self, events=None, limit=6):
        self.wanted = dict(events or PERF_EVENTS)
        self.limit = limit
        self.events = None

    def probe(self):
        if self.events is None:
            self.events = {}
            if shutil.which("perf"):
                for key, event in self.wanted.items():
                    if len(self.events) == self.limit:
                        break
                    probe = subprocess.run(
                        ["perf", "stat", "-x,", "-e", event, "--", "true"],
                        capture_output=True, text=True)
                    if (probe.returncode == 0 and
                            "<not supported>" not in probe.stderr):
                        self.events[key] = event
        return self.events

    def available(self):
        return bool(self.probe())

    def metrics(self):
        """perf counts the whole process: per run, not per operation."""
        from .metrics import DEFAULTS, Metric
        found = []
        for key in self.wanted:
            default = next((m for m in DEFAULTS if m.key == key), None)
            found.append(Metric(key, default.label if default else key,
                                "per run", section=default.section
                                if default else "cpu"))
        return found

    def argv(self):
        events = self.probe()
        if not events:
            return []
        return ["perf", "stat", "-x,", "-e", ",".join(events.values()), "--"]

    def parse(self, stdout, stderr, returncode):
        metrics = {}
        for key, event in (self.events or {}).items():
            counted = re.search(rf"^(\d+),[^,]*,{re.escape(event)}", stderr,
                                re.M)
            if counted:
                metrics[key] = int(counted.group(1))
        if metrics.get("cycles") and "instructions" in metrics:
            metrics["ipc"] = metrics["instructions"] / metrics["cycles"]
        return metrics


def usage():
    """/usr/bin/time's measures of the whole process."""
    return Time()


time = usage


def perf_stat(events=None, limit=6):
    """events: {metric key: perf event}, or a list of perf events whose
    names (without :u) are the keys."""
    if isinstance(events, (list, tuple)):
        events = {e.split(":")[0].replace("-", "_"): e for e in events}
    return PerfStat(events, limit)
