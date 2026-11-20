"""Metric definitions: what a key means, which way is better, and how much it
moves between runs of the same program."""

import fnmatch
from typing import ClassVar

# Report sections, in the order the reports show them.
SECTIONS = {
    "time": "Time",
    "cpu": "CPU",
    "cache": "Cache and branch",
    "memory": "Memory",
    "process": "Process",
    "other": "Other",
    "run": "Run",
}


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
    min_events  for a count of events: a difference of fewer events over
             the whole run is never a change (a few stray page faults);
             a count per operation ("/op") is converted by the case's
             operations. With noise, which takes over for large counts.
    explain  per-operation difference that makes the metric a reason for a
             gap in the primary metric; None never lists it

    A definition of a key defined already (by default, or by the config
    for a suite's) changes only what it gives: Metric("minor_faults",
    min_events=100) keeps the label, unit and section. One of another
    unit keeps neither abs_tol nor explain, which are in the unit.
    """

    label: str | None
    unit: str
    better: str | None
    section: str
    noise: float | None
    abs_tol: float
    min_events: float | None
    explain: float | None

    FIELDS: ClassVar[dict[str, object]] = {
        "label": None,
        "unit": "",
        "better": "lower",
        "section": "other",
        "noise": None,
        "abs_tol": 0.0,
        "min_events": None,
        "explain": None,
    }

    def __init__(self, key, label=None, unit=None, **given):
        unknown = set(given) - set(self.FIELDS)
        if unknown:
            raise TypeError(f"metric {key}: no {', '.join(sorted(unknown))}")
        if label is not None:
            given["label"] = label
        if unit is not None:
            given["unit"] = unit
        if given.get("better", "lower") not in ("lower", "higher", None):
            raise ValueError(f"metric {key}: better is lower, higher or None")
        if given.get("section", "other") not in SECTIONS:
            raise ValueError(f"metric {key}: section is one of {', '.join(SECTIONS)}")
        self.key, self.given = key, given
        for name, default in self.FIELDS.items():
            setattr(self, name, given.get(name, default))

    def over(self, other):
        """This definition, what it does not give taken from `other`; of
        another unit, not what is in units (abs_tol, explain)."""
        under = dict(other.given)
        if "unit" in self.given and self.unit != other.unit:
            under.pop("abs_tol", None)
            under.pop("explain", None)
        return Metric(self.key, **{**under, **self.given})

    def matches(self, key):
        if "*" in self.key:
            return fnmatch.fnmatchcase(key, self.key)
        return key == self.key

    def describe(self, key):
        label = self.label if self.label and "*" not in self.key else key
        return {
            "label": label,
            "unit": self.unit,
            "better": self.better,
            "section": self.section,
            "noise": self.noise,
            "abs_tol": self.abs_tol,
            "min_events": self.min_events,
            "per_op": self.unit.endswith("/op"),
            "explain": self.explain,
        }


# a difference of fewer stray events than this over a run is none
EVENTS = 10

DEFAULTS = [
    Metric("ns_per_op", "Time", "ns/op", section="time"),
    Metric("wall_s", "Wall", "s", section="time"),
    Metric(
        "items_per_second", "Items per second", "/s", better="higher", section="time"
    ),
    Metric(
        "bytes_per_second", "Bytes per second", "B/s", better="higher", section="time"
    ),
    Metric("cycles", "Cycles", "/op", section="cpu", explain=2),
    Metric("instructions", "Instructions", "/op", section="cpu", explain=2),
    Metric("ipc", "Instructions per cycle", better="higher", section="cpu"),
    Metric(
        "branch_misses",
        "Branch misses",
        "/op",
        section="cache",
        explain=0.02,
        min_events=EVENTS,
    ),
    Metric(
        "l1d_misses",
        "L1d misses",
        "/op",
        section="cache",
        explain=0.05,
        min_events=EVENTS,
    ),
    Metric(
        "l2_misses",
        "L2 misses",
        "/op",
        section="cache",
        explain=0.02,
        min_events=EVENTS,
    ),
    Metric(
        "dtlb_misses",
        "dTLB misses",
        "/op",
        section="cache",
        explain=0.01,
        min_events=EVENTS,
    ),
    Metric("dram_fills", "DRAM fills", section="cache", min_events=EVENTS),
    Metric(
        "minor_faults",
        "Page faults",
        "/op",
        section="memory",
        explain=0.001,
        min_events=EVENTS,
    ),
    Metric("rss_mb", "RSS at end", "MB", section="memory"),
    Metric("peak_rss_mb", "Peak RSS", "MB", section="memory"),
    Metric("peak_mb", "Peak RSS", "MB", section="memory"),
    Metric("p50_ns", "p50", "ns", section="time"),
    Metric("p99_ns", "p99", "ns", section="time"),
    Metric("p999_ns", "p99.9", "ns", section="time"),
    Metric("p9999_ns", "p99.99", "ns", section="time"),
    Metric("max_ns", "Maximum", "ns", section="time"),
    Metric("timer_ns", "Timer's own cost", "ns", better=None, section="time"),
    Metric("cpu_ns", "CPU time", "ns/op", section="process"),
    Metric("off_cpu", "Off CPU", "share of wall time", section="process"),
    Metric("user_s", "User", "s", section="process"),
    Metric("sys_s", "System", "s", section="process"),
    Metric("cpu_s", "CPU", "s", section="process"),
    Metric("faults", "Page faults", section="process", min_events=EVENTS),
    Metric("major_faults", "Major faults", section="process", min_events=EVENTS),
    Metric("switches", "Context switches", section="process", min_events=EVENTS),
    Metric("real_time", "Real time", better="lower", section="time"),
    Metric("cpu_time", "CPU time", better="lower", section="time"),
    Metric("iterations", "Iterations", better=None, section="run"),
    # 1 where the program calibrated the iterations (not given them): the
    # harness's loop and the command line differ from a run of given
    # iterations, so its counts compare with those of calibrated runs
    Metric("calibrated", "Calibrated", better=None, section="run"),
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
        # each definition over the next one of its key (a suite's over the
        # config's, the config's over the default)
        given = list(metrics)
        self.configured = []
        for i, metric in enumerate(given):
            under = next(
                (m for m in given[i + 1 :] + DEFAULTS if m.key == metric.key), None
            )
            self.configured.append(metric.over(under) if under else metric)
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
        return {
            key: {**self.get(key).describe(key), "order": self.order(key)}
            for key in sorted(keys)
        }
