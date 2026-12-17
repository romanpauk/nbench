#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Hardware counters: what a suite counts (Counters), counted by the harness
in the program's process (InProcess) or by perf stat around it
(collectors.PerfStat); and the perf events they name resolved to the
perf_event_attr fields the harness takes, --counter
NAME=TYPE:CONFIG[:CONFIG1[:CONFIG2]][/MODES]."""

import re
import shutil
import subprocess
from pathlib import Path

# the harness's counters without --counter, in its order
BUILT_IN = [
    "instructions",
    "cycles",
    "branch_misses",
    "l1d_misses",
    "l2_misses",
    "dtlb_misses",
]
# the events the harness counts in one run at most
MOST = 16
# keys the harness or nbench report themselves, which no counter is named
RESERVED = {
    "minor_faults",
    "cpu_ns",
    "rss_kb",
    "peak_rss_kb",
    "rss_mb",
    "peak_rss_mb",
    "ns_per_op",
    "iterations",
    "operations",
    "threads",
    "off_cpu",
    "error",
    "context",
    "subcases",
    "repeated",
    "suite",
    "case",
    "variant",
    "repetition",
}
SOURCES = ("harness", "perf")
SYSFS = Path("/sys/bus/event_source/devices")


class Counters:
    """Hardware counters of each run of a suite's cases.

    events  {metric key: perf event}: anything `perf stat -e` takes
            ("instructions:u", "L1-dcache-load-misses:u", "r01c2:u",
            "cpu/event=0xc2,umask=0x01/u", a vendor's
            "ls_dmnd_fills_from_sys.dram_io_all:u"); the modifier's u, k
            and h are the modes counted, u without. None: the source's
            own (the harness's six; for perf, the first `limit` of
            collectors.PERF_EVENTS the host counts)
    source  "harness": the program counts them in its process, per
            operation (a Native suite); "perf": perf stat around the
            program, of the whole process, per run (any suite that runs a
            program); None: the harness for Native, perf for Programs,
            nothing for the others
    limit   the events counted at once: more run each case's command once
            per group of `limit` (passes)

    Keys are of a-z, 0-9 and _ (63 at most), and none of the keys the
    harness reports itself."""

    def __init__(self, events=None, source=None, limit=6):
        if source not in (None, *SOURCES):
            raise ValueError(
                f"Counters: source is harness, perf or None, not {source!r}"
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValueError(f"Counters: limit is a number of events, not {limit!r}")
        if events is not None:
            if not isinstance(events, dict):
                raise ValueError("Counters: events is {metric key: perf event}")
            for key, event in events.items():
                if not (isinstance(key, str) and re.fullmatch(r"[a-z0-9_]{1,63}", key)):
                    raise ValueError(
                        f"Counters: key {key!r} is not of a-z, 0-9 and _ (63 at most)"
                    )
                if key in RESERVED:
                    raise ValueError(f"Counters: {key} is a key nbench reports itself")
                if not isinstance(event, str) or not re.fullmatch(r"\S+", event):
                    raise ValueError(f"Counters: {key}: {event!r} is not a perf event")
                if re.search(r"[,{}]", re.sub(r"/[^/]*/", "//", event)):
                    raise ValueError(f"Counters: {key}: {event} is not one event")
            events = dict(events)
        self.events, self.source, self.limit = events, source, limit

    def __repr__(self):
        return f"Counters({self.events!r}, source={self.source!r}, limit={self.limit})"


# the config's counters by default: each suite's source's own
DEFAULT = Counters()


# ---- perf events as perf_event_attr fields ----

HARDWARE, SOFTWARE, HW_CACHE, RAW = 0, 1, 3, 4
GENERIC = {
    "cpu-cycles": (HARDWARE, 0),
    "cycles": (HARDWARE, 0),
    "instructions": (HARDWARE, 1),
    "cache-references": (HARDWARE, 2),
    "cache-misses": (HARDWARE, 3),
    "branch-instructions": (HARDWARE, 4),
    "branches": (HARDWARE, 4),
    "branch-misses": (HARDWARE, 5),
    "bus-cycles": (HARDWARE, 6),
    "stalled-cycles-frontend": (HARDWARE, 7),
    "idle-cycles-frontend": (HARDWARE, 7),
    "stalled-cycles-backend": (HARDWARE, 8),
    "idle-cycles-backend": (HARDWARE, 8),
    "ref-cycles": (HARDWARE, 9),
    "cpu-clock": (SOFTWARE, 0),
    "task-clock": (SOFTWARE, 1),
    "page-faults": (SOFTWARE, 2),
    "faults": (SOFTWARE, 2),
    "context-switches": (SOFTWARE, 3),
    "cs": (SOFTWARE, 3),
    "cpu-migrations": (SOFTWARE, 4),
    "migrations": (SOFTWARE, 4),
    "minor-faults": (SOFTWARE, 5),
    "major-faults": (SOFTWARE, 6),
    "alignment-faults": (SOFTWARE, 7),
    "emulation-faults": (SOFTWARE, 8),
}
# the kernel's generic caches: NAME-load(s|-misses), -store..., -prefetch...
CACHES = {
    "l1-dcache": 0,
    "l1-icache": 1,
    "llc": 2,
    "dtlb": 3,
    "itlb": 4,
    "branch": 5,
    "node": 6,
}
OPERATIONS = {"load": 0, "store": 1, "prefetch": 2}
# perf's modifier letters
MODIFIERS = re.compile(r"[ukhIGHpPSDWebRx]+")


def split(event):
    """An event's name and its modifier ("" without): what follows a PMU
    event's closing /, or the last :, of perf's modifier letters."""
    if "/" in event:
        head, _, tail = event.rpartition("/")
        return head + "/", tail.lstrip(":")
    head, _, tail = event.rpartition(":")
    if head and MODIFIERS.fullmatch(tail):
        return head, tail
    return event, ""


def modes_of(modifier):
    """The modes a modifier counts: its u, k and h; u without."""
    return "".join(m for m in "ukh" if m in modifier) or "u"


def generic(name):
    """(type, config) of one of the kernel's generic events, or a raw
    rNNNN; None for another."""
    lower = name.lower()
    if lower in GENERIC:
        return GENERIC[lower]
    raw = re.fullmatch(r"r([0-9a-f]+)", lower)
    if raw:
        return RAW, int(raw.group(1), 16)
    cache = re.fullmatch(r"(.+)-(load|store|prefetch)(s|es|-misses)", lower)
    if cache and cache.group(1) in CACHES:
        _, operation, result = cache.groups()
        if result == ("s" if operation == "prefetch" else "es"):
            return None
        miss = 1 if result == "-misses" else 0
        config = CACHES[cache.group(1)] | OPERATIONS[operation] << 8 | miss << 16
        return HW_CACHE, config
    return None


def place(fields, format_, value):
    """Sets a term's value into the fields of its sysfs format
    ("config:0-7,32-35"); False when it does not fit."""
    found = re.fullmatch(r"(config[12]?):([\d,-]+)", format_.strip())
    if not found:
        return False
    field = int(found.group(1)[6:] or 0)
    bit = 0
    for span in found.group(2).split(","):
        low, _, high = span.partition("-")
        for at in range(int(low), int(high or low) + 1):
            fields[field] &= ~(1 << at)
            fields[field] |= (value >> bit & 1) << at
            bit += 1
    return value >> bit == 0


def pmu_event(pmu, terms, sysfs=SYSFS):
    """(type, config, config1, config2) of PMU/TERM=VALUE,.../: the PMU's
    type and its terms' formats of sysfs (a term without a value is 1, or
    the PMU's event of that name); None when sysfs does not say."""
    directory = Path(sysfs) / pmu
    try:
        type_ = int((directory / "type").read_text().strip())
    except (OSError, ValueError):
        return None
    fields = [0, 0, 0]

    def apply(text, alias=True):
        for term in filter(None, (t.strip() for t in text.split(","))):
            key, given, value = term.partition("=")
            if key == "name":
                continue
            if not given:
                event = directory / "events" / key
                if alias and not (directory / "format" / key).exists():
                    try:
                        defined = event.read_text()
                    except OSError:
                        return False
                    if not apply(defined, alias=False):
                        return False
                    continue
                value = "1"
            try:
                number = int(value, 0)
            except ValueError:
                return False
            if key in ("config", "config1", "config2"):
                fields[int(key[6:] or 0)] = number
                continue
            try:
                format_ = (directory / "format" / key).read_text()
            except OSError:
                return False
            if not place(fields, format_, number):
                return False
        return True

    if not apply(terms):
        return None
    return (type_, *fields)


def table(event, sysfs=SYSFS):
    """(type, config, config1, config2) of an event without perf: one of
    the kernel's generic events, rNNNN or PMU/TERM=VALUE,.../; None for
    another (a vendor's name, which only perf knows)."""
    name, _ = split(event)
    pmu = re.fullmatch(r"([\w.-]+)/([^/]*)/", name)
    if pmu:
        return pmu_event(pmu.group(1), pmu.group(2), sysfs)
    found = generic(name)
    return (*found, 0, 0) if found else None


ATTR_FIELDS = ("type", "config", "config1", "config2")
EXCLUDES = ("exclude_user", "exclude_kernel", "exclude_hv")


def perf_attrs(text):
    """The events `perf stat -vv` opened, in its output: each one's
    perf_event_attr fields (type, config, config1, config2 and the
    exclude_ bits; those it leaves out are 0), several for one of a hybrid
    CPU. A block after one perf could not open, of the same type and
    config, or perf's cpu-clock in place of a hardware event, is perf
    trying again; its dummy events are left out."""
    found = []
    current: dict[str, int] | None = None
    failed, last = False, None

    def end(block):
        nonlocal last
        attr = {k: block.get(k, 0) for k in ATTR_FIELDS + EXCLUDES}
        same = last is not None and (
            (attr["type"], attr["config"]) == (last["type"], last["config"])
            or (last["type"] == HARDWARE and (attr["type"], attr["config"]) == (1, 0))
        )
        if failed and same:
            return
        last = attr
        if (attr["type"], attr["config"]) != (SOFTWARE, 9):
            found.append(attr)

    for line in text.splitlines():
        if line.startswith("perf_event_attr:"):
            if current is not None:
                end(current)
            current = {}
            continue
        if current is not None:
            field = re.match(r"\s+(\{[^}]*\}|\w+)\s+(\S+)", line)
            if field:
                name = field.group(1).strip("{} ").split(",")[-1].strip()
                try:
                    current[name] = int(field.group(2), 0)
                except ValueError:
                    pass
                continue
            end(current)
            current = None
        if "sys_perf_event_open" in line:
            failed = "failed" in line
    if current is not None:
        end(current)
    return found


def encode(fields, modes="u"):
    """The harness's TYPE:CONFIG[:CONFIG1[:CONFIG2]]/MODES of (type,
    config, config1, config2)."""
    type_, config, config1, config2 = fields
    spec = f"{type_}:{config:#x}"
    if config1 or config2:
        spec += f":{config1:#x}"
    if config2:
        spec += f":{config2:#x}"
    return f"{spec}/{modes}"


def resolve(event, sysfs=SYSFS):
    """The harness's events of a perf event: of perf's perf_event_attr of
    it (`perf stat -vv`) where perf is installed and knows it, else of
    table(); [] when neither knows it. The modes are the modifier's u, k
    and h (u without)."""
    _, modifier = split(event)
    modes = modes_of(modifier)
    if shutil.which("perf"):
        ran = subprocess.run(
            ["perf", "stat", "-vv", "-e", event, "--", "true"],
            capture_output=True,
            text=True,
        )
        attrs = perf_attrs(ran.stderr + "\n" + ran.stdout)
        if attrs:
            found = []
            for attr in attrs:
                given = "".join(
                    m
                    for m, exclude in zip("ukh", EXCLUDES, strict=True)
                    if not attr[exclude]
                )
                own = given if set(modifier) & set("ukh") and given else modes
                fields = [attr[k] for k in ATTR_FIELDS]
                found.append(encode(fields, own))
            return found
    fields = table(event, sysfs)
    return [encode(fields, modes)] if fields else []


# events resolved on this host, by event
RESOLVED: dict[str, list[str]] = {}


def resolved(event):
    """resolve(event), once on this host."""
    if event not in RESOLVED:
        RESOLVED[event] = resolve(event)
    return RESOLVED[event]


class InProcess:
    """Counters the harness counts in the program's process, per operation:
    --counter NAME=EVENT for each event (several for one of a hybrid CPU),
    in groups of `limit` counters and MOST events, one pass of the program
    each. A program WSL runs on Windows counts by name: the names it has
    (cycles) are passed alone, the others as here, which it says it does
    not count. Without events, the harness's own: none passed, or by name
    in groups of `limit` when fewer than its six. Events neither perf nor
    table() knows are left out, and warned of."""

    source = "harness"

    def __init__(self, counters):
        self.counters = counters
        self.groups: list[dict[str, list[str]]] | None = None
        self.missing: list[str] = []

    def probe(self):
        """The counters, in groups of the events of each."""
        if self.groups is None:
            found: dict[str, list[str]] = {}
            if self.counters.events is None:
                found = {key: [] for key in BUILT_IN}
            else:
                for key, event in self.counters.events.items():
                    events = resolved(event)
                    if events:
                        found[key] = events
                    else:
                        self.missing.append(event)
            self.groups = []
            for key, events in found.items():
                group = self.groups[-1] if self.groups else None
                if (
                    group is None
                    or len(group) == self.counters.limit
                    or sum(map(len, group.values())) + len(events) > MOST
                ):
                    group = {}
                    self.groups.append(group)
                group[key] = events
        return self.groups

    def passes(self):
        return max(1, len(self.probe()))

    def flags(self, part=0, foreign=False):
        """The flags of pass `part`: of its group, of a program of
        `foreign` by name alone where it has a counter of the name; none
        for the harness's own six in one pass; --no-counters for a pass of
        none."""
        groups = self.probe()
        if self.counters.events is None and len(groups) == 1:
            return []
        if part >= len(groups):
            return ["--no-counters"]
        flags = []
        for key, events in groups[part].items():
            if not events or (foreign and key in BUILT_IN):
                flags += ["--counter", key]
                continue
            for event in events:
                flags += ["--counter", f"{key}={event}"]
        return flags

    def warnings(self):
        self.probe()
        if not self.missing:
            return []
        return [
            "counters: neither perf nor the kernel's generic events name "
            + ", ".join(self.missing)
            + ": not counted"
        ]


def definitions(counting, defined):
    """Definitions of the keys a suite counts: of a key `defined` (a
    metrics.Metrics) lacks, a count of events in the cache section (per
    operation, or per run of perf); of one perf counts, its definition per
    run."""
    from .metrics import EVENTS, FALLBACK, Metric

    if counting is None:
        return []
    perf = counting.source == "perf"
    keys = counting.wanted if perf else counting.counters.events or {}
    found = []
    for key in keys:
        known = defined.get(key)
        if known is FALLBACK:
            unit = "per run" if perf else "/op"
            found.append(Metric(key, key, unit, section="cache", min_events=EVENTS))
        elif perf:
            found.append(
                Metric(
                    key,
                    known.label if known.label and "*" not in known.key else key,
                    "per run",
                    better=known.better,
                    section=known.section,
                    noise=known.noise,
                    min_events=known.min_events,
                )
            )
    return found
