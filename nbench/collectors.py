"""Collectors wrap a command and add metrics of the whole process."""

import re
import shutil
import subprocess

TIME_LINE = re.compile(
    r"^NBENCH_TIME ([\d.]+) ([\d.]+) ([\d.]+) (\d+) (\d+) "
    r"(\d+) (\d+) (\d+)$",
    re.M,
)


class Collector:
    def available(self):
        return True

    def metrics(self):
        """What the collector's keys are."""
        return []

    def passes(self):
        """How many times a run's command runs for this collector to count
        everything it was asked for."""
        return 1

    def argv(self, part=0):
        """The command that wraps pass `part` of a run."""
        return []

    def parse(self, stdout, stderr, returncode):
        return {}

    def warnings(self):
        """What the collector was asked for and does not give."""
        return []


class Time(Collector):
    """/usr/bin/time: wall, user and system seconds, peak resident memory,
    minor and major faults and context switches."""

    path = "/usr/bin/time"

    def metrics(self):
        from .metrics import Metric

        return [
            Metric("peak_mb", "Peak RSS", "MB", section="memory"),
            Metric("faults", "Page faults", "per run", section="process"),
            Metric("major_faults", "Major faults", "per run", section="process"),
            Metric("switches", "Context switches", "per run", section="process"),
        ]

    def available(self):
        return shutil.which(self.path) is not None

    def argv(self, part=0):
        """The first pass only: one run's times."""
        if part:
            return []
        return [self.path, "-f", "NBENCH_TIME %e %U %S %M %R %F %w %c"]

    def parse(self, stdout, stderr, returncode):
        found = TIME_LINE.search(stderr)
        if not found:
            return {}
        wall, user, system, rss, faults, major, waits, preempted = found.groups()
        return {
            "wall_s": float(wall),
            "user_s": float(user),
            "sys_s": float(system),
            "cpu_s": float(user) + float(system),
            "peak_mb": int(rss) / 1024,
            "faults": int(faults),
            "major_faults": int(major),
            "switches": int(waits) + int(preempted),
        }


# perf events by metric key, in order of preference.
PERF_EVENTS = {
    "instructions": "instructions:u",
    "cycles": "cycles:u",
    "l2_misses": "cache-misses:u",
    "dtlb_misses": "dTLB-load-misses:u",
    "dram_fills": "ls_dmnd_fills_from_sys.dram_io_all:u",
    "branch_misses": "branch-misses:u",
    "l1d_misses": "L1-dcache-load-misses:u",
}


class PerfStat(Collector):
    """perf stat of events, each counted the whole run rather than sharing
    the core's counters: in groups of at most `limit`, one pass of the
    command each. Events the host's perf does not count are left out, and
    warned of. Without events, the first `limit` of PERF_EVENTS the host
    counts, in one pass. Adds ipc when a pass counts instructions and
    cycles."""

    def __init__(self, events=None, limit=6):
        self.preferred = events is None
        self.wanted = dict(events or PERF_EVENTS)
        self.limit = limit
        self.events: dict[str, str] | None = None
        self.groups: list[dict[str, str]] = []
        self.missing, self.shared = [], set()

    def probe(self):
        """The events the host's perf counts, in groups."""
        if self.events is None:
            self.events = {}
            if shutil.which("perf"):
                for key, event in self.wanted.items():
                    if self.preferred and len(self.events) == self.limit:
                        break
                    probe = subprocess.run(
                        ["perf", "stat", "-x,", "-e", event, "--", "true"],
                        capture_output=True,
                        text=True,
                    )
                    if probe.returncode == 0 and "<not supported>" not in probe.stderr:
                        self.events[key] = event
                    elif not self.preferred:
                        self.missing.append(event)
            counted = list(self.events.items())
            self.groups = [
                dict(counted[i : i + self.limit])
                for i in range(0, len(counted), self.limit)
            ]
        return self.events

    def available(self):
        return bool(self.probe())

    def metrics(self):
        """perf counts the whole process: per run, not per operation."""
        from .metrics import DEFAULTS, Metric

        found = []
        for key in self.wanted:
            default = next((m for m in DEFAULTS if m.key == key), None)
            found.append(
                Metric(
                    key,
                    default.label if default else key,
                    "per run",
                    section=default.section if default else "cpu",
                )
            )
        return found

    def passes(self):
        self.probe()
        return max(1, len(self.groups))

    def argv(self, part=0):
        self.probe()
        if part >= len(self.groups):
            return []
        return ["perf", "stat", "-x,", "-e", ",".join(self.groups[part].values()), "--"]

    def parse(self, stdout, stderr, returncode):
        """The counts of the events of the pass, whichever it was; an event
        counted part of the time (sharing a counter, scaled) is noted."""
        metrics: dict[str, float] = {}
        for key, event in (self.events or {}).items():
            counted = re.search(
                rf"^(\d+),[^,]*,{re.escape(event)}(?=,|$)"
                rf"(?:,\d*,([\d.]+))?",
                stderr,
                re.M,
            )
            if counted:
                metrics[key] = int(counted.group(1))
                if counted.group(2) and float(counted.group(2)) < 100:
                    self.shared.add(event)
        if metrics.get("cycles") and "instructions" in metrics:
            metrics["ipc"] = metrics["instructions"] / metrics["cycles"]
        return metrics

    def warnings(self):
        self.probe()
        found = []
        if not shutil.which("perf"):
            found.append("perf_stat: perf is not installed: no counts")
        elif not self.events and self.preferred:
            found.append(
                "perf_stat: the host's perf counts none of "
                + ", ".join(self.wanted.values())
            )
        if self.missing:
            found.append(
                "perf_stat: the host does not count " + ", ".join(self.missing)
            )
        if self.shared:
            found.append(
                f"perf_stat: {', '.join(sorted(self.shared))} "
                "shared a counter (counted part of the run and "
                "scaled): lower the limit"
            )
        return found


def usage():
    """/usr/bin/time's measures of the whole process."""
    return Time()


time = usage


def perf_stat(events=None, limit=6):
    """events: {metric key: perf event}, or a list of perf events whose
    names (without :u) are the keys. More than `limit` run the command once
    per group of `limit` (passes)."""
    if isinstance(events, (list, tuple)):
        events = {e.split(":")[0].replace("-", "_"): e for e in events}
    return PerfStat(events, limit)
