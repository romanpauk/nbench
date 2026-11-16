"""Metric definitions: what a key means, which way is better, and how much it
moves between runs of the same program."""

import fnmatch

# Report sections, in the order the reports show them.
SECTIONS = {"time": "Time", "cpu": "CPU", "cache": "Cache and branch",
            "memory": "Memory", "process": "Process", "other": "Other",
            "run": "Run"}


class Metric:
    """One measured or derived value.

    key      the key in a run's metrics; a pattern with * makes a family
             (phase/*) whose members share the definition
    better   "lower", "higher" or None (informational, never a gap)
    section  one of SECTIONS: the reports group metrics by it
    noise    relative change between runs of the same program; None takes
             the run's threshold. Sizes and counts of a deterministic
             program have 0.
    abs_tol  absolute change that is never a change (an instruction or two)
    explain  per-operation difference that makes the metric a reason for a
             gap in the primary metric; None never lists it
    """

    def __init__(self, key, label=None, unit="", *, better="lower",
                 section="other", noise=None, abs_tol=0.0, explain=None):
        if better not in ("lower", "higher", None):
            raise ValueError(f"metric {key}: better is lower, higher or None")
        if section not in SECTIONS:
            raise ValueError(f"metric {key}: section is one of "
                             f"{', '.join(SECTIONS)}")
        self.key, self.label, self.unit = key, label, unit
        self.better, self.section = better, section
        self.noise, self.abs_tol, self.explain = noise, abs_tol, explain

    def matches(self, key):
        if "*" in self.key:
            return fnmatch.fnmatchcase(key, self.key)
        return key == self.key

    def describe(self, key):
        label = self.label if self.label and "*" not in self.key else key
        return {"label": label, "unit": self.unit, "better": self.better,
                "section": self.section, "noise": self.noise,
                "abs_tol": self.abs_tol, "explain": self.explain}


DEFAULTS = [
    Metric("ns_per_op", "Time", "ns/op", section="time"),
    Metric("wall_s", "Wall", "s", section="time"),
    Metric("items_per_second", "Items per second", "/s", better="higher",
           section="time"),
    Metric("bytes_per_second", "Bytes per second", "B/s", better="higher",
           section="time"),
    Metric("cycles", "Cycles", "/op", section="cpu", explain=2),
    Metric("instructions", "Instructions", "/op", section="cpu", explain=2),
    Metric("ipc", "Instructions per cycle", better="higher", section="cpu"),
    Metric("branch_misses", "Branch misses", "/op", section="cache",
           explain=0.02),
    Metric("l1d_misses", "L1d misses", "/op", section="cache", explain=0.05),
    Metric("l2_misses", "L2 misses", "/op", section="cache", explain=0.02),
    Metric("dtlb_misses", "dTLB misses", "/op", section="cache",
           explain=0.01),
    Metric("dram_fills", "DRAM fills", section="cache"),
    Metric("minor_faults", "Page faults", "/op", section="memory",
           explain=0.001),
    Metric("rss_mb", "RSS at end", "MB", section="memory"),
    Metric("peak_rss_mb", "Peak RSS", "MB", section="memory"),
    Metric("peak_mb", "Peak RSS", "MB", section="memory"),
    Metric("p50_ns", "p50", "ns", section="time"),
    Metric("p99_ns", "p99", "ns", section="time"),
    Metric("p999_ns", "p99.9", "ns", section="time"),
    Metric("p9999_ns", "p99.99", "ns", section="time"),
    Metric("max_ns", "Maximum", "ns", section="time"),
    Metric("timer_ns", "Timer's own cost", "ns", better=None,
           section="time"),
    Metric("cpu_ns", "CPU time", "ns/op", section="process"),
    Metric("off_cpu", "Off CPU", "share of wall time", section="process"),
    Metric("user_s", "User", "s", section="process"),
    Metric("sys_s", "System", "s", section="process"),
    Metric("cpu_s", "CPU", "s", section="process"),
    Metric("faults", "Page faults", section="process"),
    Metric("major_faults", "Major faults", section="process"),
    Metric("switches", "Context switches", section="process"),
    Metric("real_time", "Real time", better="lower", section="time"),
    Metric("cpu_time", "CPU time", better="lower", section="time"),
    Metric("iterations", "Iterations", better=None, section="run"),
    Metric("operations", "Operations", better=None, section="run"),
    Metric("threads", "Threads", better=None, section="run"),
    Metric("repetitions", "Repetitions", better=None, section="run"),
    Metric("*_median", better=None, section="run"),
    Metric("*_spread", better=None, section="run"),
    Metric("*_noise", better=None, section="run"),
    Metric("*_worst", better=None, section="run"),
]

FALLBACK = Metric("*", better=None, section="other")


class Metrics:
    """The definitions of a run: the config's first, then the defaults."""

    def __init__(self, metrics=()):
        self.configured = list(metrics)
        self.defined = self.configured + DEFAULTS

    def get(self, key):
        for metric in self.defined:
            if metric.matches(key):
                return metric
        return FALLBACK

    def order(self, key):
        """Where a key goes within its section: the defaults' order, then
        the config's."""
        for index, metric in enumerate(DEFAULTS):
            if "*" not in metric.key and metric.matches(key):
                return index
        for index, metric in enumerate(self.configured):
            if metric.matches(key):
                return len(DEFAULTS) + index
        return len(DEFAULTS) + len(self.configured)

    def describe(self, keys):
        return {key: {**self.get(key).describe(key), "order": self.order(key)}
                for key in sorted(keys)}
