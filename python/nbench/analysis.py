#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""What is computed from results: what changed between runs and whether it
is real, where a reference is behind, why a metric moved, a series' noise
band, comparisons along a dimension. Pure functions over model.History;
every reader (report.md, nbench diff, queries, the agent interface) uses
these, and explorer/src/analysis is the explorer's copy of the same rules.

Two quantities decide what is reported:

  noise      how much a metric moves by itself between runs of the same
             program: its definition's noise, else the run's threshold;
             for the primary metric at least what its own repetitions
             moved (KEY_noise). A change is real past it.
  threshold  how large a difference between variants is worth reporting
             as a gap: at least the run's threshold, the metric's noise
             and the reference's own noise.

Below a metric's floor nothing is a difference: its abs_tol (a counter
that resolves to whole units, a time below the clock's grain), and for a
count of events, min_events over the run (a few stray page faults; small
counts move by large fractions, so noise alone cannot tell)."""

import math
import statistics
from collections.abc import Callable, Collection, Container, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .aggregate import worse_by
from .model import History, Run, Suite, covers

# Numbers of a few values -------------------------------------------------


def median(xs: Iterable[float | None]) -> float | None:
    known = [x for x in xs if x is not None]
    return statistics.median(known) if known else None


def spread(xs: Iterable[float | None]) -> float | None:
    """The worst against the best of repetitions, as a fraction."""
    known = [x for x in xs if x is not None]
    if len(known) < 2 or min(known) <= 0:
        return None
    return max(known) / min(known) - 1


def gmean(xs: Iterable[float | None]) -> float | None:
    ok = [x for x in xs if x is not None and x > 0 and math.isfinite(x)]
    return math.exp(sum(map(math.log, ok)) / len(ok)) if ok else None


def ratio(value: float | None, base: float | None) -> float | None:
    """value / base; 1 for 0 against 0, None when there is no ratio."""
    if value is None or base is None:
        return None
    if base == 0:
        return 1.0 if value == 0 else None
    return value / base


def change(was: float | None, now: float | None) -> float | None:
    """now against was, as a fraction (0.1 = 10% more)."""
    if was is None or now is None or was == 0:
        return None
    return now / was - 1


def moved(was: float, now: float) -> float:
    """How far now is from was, as a fraction of was (any change from 0 is
    a large one)."""
    return abs(now - was) / max(abs(was), 1e-12)


# Noise --------------------------------------------------------------------


def noise(
    h: History, suite: Suite, key: str, run: int, threshold: float | None = None
) -> float:
    """How much a metric moves by itself between runs: its noise, else the
    threshold (the run's unless given)."""
    n: float | None = suite.metric(key).get("noise")
    if n is not None:
        return n
    return h.runs[run].threshold if threshold is None else threshold


def floor(s: Suite, c: int, key: str, *entries: int) -> float:
    """The absolute difference of a metric of a case below which it has
    not moved: its abs_tol, or min_events over a run of the entries (per
    operation, by the fewest operations, for a count per operation)."""
    d = s.metric(key)
    tol: float = d.get("abs_tol") or 0
    events: float | None = d.get("min_events")
    if events:
        if not d.get("per_op"):
            return max(tol, events)
        ops = [s.value(c, "operations", e) for e in entries]
        known = [o for o in ops if o]
        if known:
            return max(tol, events / min(known))
    return tol


# Changes between runs -----------------------------------------------------


@dataclass
class Change:
    suite: Suite
    case: int
    entry: int  # in the later run
    before: int  # the entry it is compared with, in the earlier run
    key: str  # a metric, or "error"
    was: Any  # a value; None for an error
    now: Any  # a value; for an error its message
    change: float | None  # now against was (None from 0, or for an error)
    noise: float
    verdict: str  # "worse", "better", or "changed" (no better way)


def pairs(
    h: History,
    before: int,
    after: int,
    mapping: Iterable[tuple[str, str]] | None = None,
) -> list[tuple[int, int]]:
    """(earlier entry, later entry) of two runs: by mapping (names), else
    by name, else the only two."""
    old = {h.label(e): e for e in h.by_run[before]}
    new = {h.label(e): e for e in h.by_run[after]}
    if mapping:
        return [(old[a], new[b]) for a, b in mapping if a in old and b in new]
    common = [(old[n], new[n]) for n in new if n in old]
    if common:
        return common
    if len(old) == 1 and len(new) == 1:
        return [(next(iter(old.values())), next(iter(new.values())))]
    return []


# of a case (its suite, its index there), the (earlier entry, later entry)
# pairs it is compared under
Pairing = Callable[[Suite, int], list[tuple[int, int]]]


def whole(
    h: History,
    before: int,
    after: int,
    mapping: Iterable[tuple[str, str]] | None = None,
) -> Pairing:
    """Every case of run `after` compared with run `before` (pairs)."""
    matched = pairs(h, before, after, mapping)

    def pairing(s: Suite, c: int) -> list[tuple[int, int]]:  # noqa: ARG001
        return matched

    return pairing


def changes(
    h: History,
    after: int,
    before: int,
    suites: Container[str] | None = None,
    mapping: Iterable[tuple[str, str]] | None = None,
    threshold: float | None = None,
    case: str | None = None,
    keys: Container[str] | None = None,
) -> list[Change]:
    """Every metric (of `keys`, else every one shown) of every case (or
    the one case named) and variant that moved past its noise from run
    `before` to run `after`, and every case that newly failed; worse first,
    then better, then the rest, the largest first (rank)."""
    return changes_by(
        h, after, whole(h, before, after, mapping), suites, threshold, case, keys
    )


def changes_by(
    h: History,
    after: int,
    pairing: Pairing,
    suites: Container[str] | None = None,
    threshold: float | None = None,
    case: str | None = None,
    keys: Container[str] | None = None,
) -> list[Change]:
    """changes, of each case of run `after` against the entries that
    `pairing` gives it: one run's (whole), or each case's own baseline's
    (nbench run --baseline)."""
    found: list[Change] = []
    for s in h.suites:
        if suites is not None and s.name not in suites:
            continue
        shown = s.shown if keys is None else [k for k in s.shown if k in keys]
        for c in (
            range(len(s.cases))
            if case is None
            else [s.index(case)]
            if s.index(case) >= 0
            else []
        ):
            for b, a in pairing(s, c):
                if not (s.has(a) and s.has(b)):
                    continue
                # per-operation values of other iterations hold what the
                # case does once over another count: not compared
                other = resized(h, s, c, b, a) is not None
                if (
                    s.error(c, a) is not None
                    and s.error(c, b) is None
                    and s.holds(c, b)
                ):
                    found.append(
                        Change(
                            s, c, a, b, "error", None, s.error(c, a), None, 0, "worse"
                        )
                    )
                    continue
                for key in shown:
                    was, now = s.value(c, key, b), s.value(c, key, a)
                    if was is None or now is None:
                        continue
                    d = s.metric(key)
                    if other and d.get("per_op"):
                        continue
                    if abs(now - was) <= floor(s, c, key, a, b):
                        continue
                    n = noise(h, s, key, after, threshold)
                    if key == s.primary:
                        n = max(
                            n,
                            s.value(c, key + "_noise", a) or 0,
                            s.value(c, key + "_noise", b) or 0,
                        )
                    if moved(was, now) <= n:
                        continue
                    verdict = (
                        "changed"
                        if not d.get("better")
                        else "worse"
                        if worse_by(now, was, d["better"]) > 0
                        else "better"
                    )
                    found.append(
                        Change(s, c, a, b, key, was, now, change(was, now), n, verdict)
                    )
    order = {"worse": 0, "better": 1, "changed": 2}
    return sorted(
        found,
        key=lambda x: (
            order[x.verdict],
            *rank(x),
            x.suite.name,
            x.suite.cases[x.case],
            x.key,
            x.entry,
        ),
    )


def resized(
    h: History, s: Suite, c: int, before: int, after: int
) -> tuple[float, float] | None:
    """(iterations before, after) of a case whose iterations differ between
    two entries, where either run kept iterations between runs (a run
    recorded before nbench kept them calibrated every case anew, and its
    pairs compare as they always did); None when they are the same, or
    either is not known. A case's per-operation values hold what it does
    once (a first fill of a cache, a table built lazily) over its
    iterations: of other iterations they do not compare. Calibrated or
    given, the same iterations run the same loop of the harness, its frame
    where it always is (nbench::entry), and so compare."""
    if (
        h.runs[h.entries[before].run].sizing is None
        and h.runs[h.entries[after].run].sizing is None
    ):
        return None
    was = s.value(c, "iterations", before)
    now = s.value(c, "iterations", after)
    if was is None or now is None or was == now:
        return None
    return was, now


@dataclass
class Uncompared:
    """A case, or a whole suite (case None), that one of two runs holds and
    the other does not, or that ran other iterations in each."""

    suite: Suite
    case: int | None
    entry: int | None  # in the later run; None when gone
    before: int | None  # in the earlier run; None when new
    kind: str  # "new", "gone" or "resized"
    was: float | None = None  # the iterations of a resized case
    now: float | None = None


def asks_all(later: Run, earlier: Run) -> bool:
    """Whether a later run asked for every case the earlier did, so that
    a case it lacks is gone: its selection covers the other's; of a run
    recorded before runs kept their selection, it ran without a filter,
    and quick only if the earlier was (a quick run takes the quick cases);
    its suite filter is not known, so a suite it lacks is not called
    gone."""
    known = covers(later, earlier)
    if known is not None:
        return known
    return not later.meta.get("filter") and (not later.quick or earlier.quick)


def uncompared(
    h: History,
    after: int,
    before: int,
    suites: Container[str] | None = None,
    mapping: Iterable[tuple[str, str]] | None = None,
) -> list[Uncompared]:
    """What changes does not compare between run `before` and run `after`,
    by name: suites and cases only the later holds (new), those only the
    earlier holds where the later asked for them (gone; one outside the
    later run's selection is neither), and cases that ran other iterations
    (resized). Variants are paired as changes pairs them."""
    found: list[Uncompared] = []
    later, earlier = h.runs[after], h.runs[before]
    every = asks_all(later, earlier)
    whole = covers(later, earlier) is True
    for s in h.suites:
        if suites is not None and s.name not in suites:
            continue
        for b, a in pairs(h, before, after, mapping):
            if s.has(a) and not s.has(b):
                found.append(Uncompared(s, None, a, None, "new"))
                continue
            if s.has(b) and not s.has(a):
                if whole:
                    found.append(Uncompared(s, None, None, b, "gone"))
                continue
            if not s.has(a):
                continue
            for c in range(len(s.cases)):
                now_holds, was_held = s.holds(c, a), s.holds(c, b)
                if now_holds and not was_held:
                    found.append(Uncompared(s, c, a, None, "new"))
                elif was_held and not now_holds:
                    if every:
                        found.append(Uncompared(s, c, None, b, "gone"))
                elif now_holds:
                    sizes = resized(h, s, c, b, a)
                    if sizes is not None:
                        found.append(Uncompared(s, c, a, b, "resized", *sizes))
    return found


def uncompared_by(
    h: History,
    after: int,
    pairing: Pairing,
    gone: int | None = None,
    suites: Container[str] | None = None,
) -> list[Uncompared]:
    """uncompared, of each case of run `after` against the entries that
    `pairing` gives it: a case with none is new, compared with nothing,
    each by name; a case of other
    iterations than its entry's is resized; and what run `gone`, one that
    asked for every case this run asks for, holds and this run lacks is
    gone."""
    found: list[Uncompared] = []
    for s in h.suites:
        if suites is not None and s.name not in suites:
            continue
        for a in h.entries_of(s, after):
            new, rest = [], []
            for c in range(len(s.cases)):
                if not s.holds(c, a):
                    continue
                paired = [
                    b for b, later in pairing(s, c) if later == a and s.holds(c, b)
                ]
                if not paired:
                    new.append(Uncompared(s, c, a, None, "new"))
                    continue
                sizes = resized(h, s, c, paired[0], a)
                if sizes is not None:
                    rest.append(Uncompared(s, c, a, paired[0], "resized", *sizes))
            found += new + rest
    if gone is not None:
        found += [x for x in uncompared(h, after, gone, suites) if x.kind == "gone"]
    return found


def rank(x: Change) -> tuple[int, float]:
    """Where a change goes among those of its verdict: the largest first,
    and changes from 0, which have no size relative to what was, after
    those that have one, the largest difference first."""
    if x.key == "error":
        return (0, 0)
    if x.was == 0:
        return (1, -abs(x.now))
    return (0, -moved(x.was, x.now))


# Gaps within a run --------------------------------------------------------


@dataclass
class Gap:
    suite: Suite
    case: int
    ref: int  # the reference entry
    who: int  # the best other entry
    ours: float
    theirs: float
    ratio: float  # how many times worse the reference is (inf: of 0)
    # [(key, ours, theirs)]
    counters: list[tuple[str, float, float]] = field(default_factory=list)


def gaps(
    h: History,
    run: int,
    suites: Container[str] | None = None,
    threshold: float | None = None,
) -> list[Gap]:
    """Cases where a reference's best is behind the best of the variants
    compared with it by more than the threshold, the metric's noise and
    its own; with the counters where it spends noticeably more. The
    largest first."""
    found: list[Gap] = []
    limit = h.runs[run].threshold if threshold is None else threshold
    for s in h.suites:
        if suites is not None and s.name not in suites:
            continue
        p = s.primary
        if not p or not s.metric(p).get("better"):
            continue
        d = s.metric(p)
        better, own = d["better"], d.get("noise") or 0
        for ref in h.references(run):
            if not s.has(ref):
                continue
            for c in range(len(s.cases)):
                ours = s.value(c, p, ref)
                if ours is None:
                    continue
                rivals = [
                    (v, e) for e in h.peers(ref) if (v := s.value(c, p, e)) is not None
                ]
                if not rivals:
                    continue
                value, who = min(rivals) if better == "lower" else max(rivals)
                if abs(ours - value) <= floor(s, c, p, ref, who):
                    continue
                worse = worse_by(ours, value, better)
                if worse <= max(limit, own, s.value(c, p + "_noise", ref) or 0):
                    continue
                found.append(
                    Gap(
                        s, c, ref, who, ours, value, 1 + worse, counters(s, c, ref, who)
                    )
                )
    return sorted(found, key=lambda g: g.ratio, reverse=True)


def counters(
    s: Suite, c: int, ours: int, theirs: int
) -> list[tuple[str, float, float]]:
    """The metrics (with an explain threshold) where entry `ours` spends
    noticeably more than `theirs`: [(key, ours, theirs)]."""
    found = []
    for key in sorted(s.shown):
        d = s.metric(key)
        if key == s.primary or d.get("explain") is None or not d.get("better"):
            continue
        a, b = s.value(c, key, ours), s.value(c, key, theirs)
        if a is None or b is None:
            continue
        more = a - b if d["better"] == "lower" else b - a
        if more > d["explain"] and worse_by(a, b, d["better"]) > 0.1:
            found.append((key, a, b))
    return found


# Why a metric moved -------------------------------------------------------


@dataclass
class Explanation:
    key: str
    was: float | None
    now: float | None
    change: float | None
    noise: float
    spread: float | None  # the larger repetition spread of the two; None
    # when only each run's best repetition was kept
    past: bool  # moved past its noise
    real: bool | None  # past its noise and more than its repetitions
    # spread; None when the spread is not known
    cause: str  # code, layout, host, unknown; none when not past
    lines: list[str]
    repetitions: int  # an interleaved A/B's repetitions to tell it apart


def counts_of_misses(s: Suite) -> list[str]:
    """The counts of events (min_events) of a suite's cache and memory
    sections, in its order: where cycles go that the same instructions
    spend on layout, caches or memory."""
    return [
        k
        for k in s.keys
        if s.metric(k).get("min_events") is not None
        and s.metric(k)["section"] in ("cache", "memory")
    ]


def explain(
    h: History, s: Suite, c: int, before: int, after: int, key: str
) -> Explanation:
    """Why a metric of a case moved from entry `before` to entry `after`,
    from what moved with it: instructions are the code's work, cycles with
    the same instructions layout, caches or memory, and time with the same
    cycles the host."""

    def ch(k: str) -> float | None:
        return change(s.value(c, k, before), s.value(c, k, after))

    was, now = s.value(c, key, before), s.value(c, key, after)
    m = ch(key)
    n = noise(h, s, key, h.entries[after].run)
    known = [
        x
        for x in (
            s.value(c, key + "_spread", before),
            s.value(c, key + "_spread", after),
        )
        if x is not None
    ]
    sp = max(known) if known else None
    repetitions = min(
        30, max(5, math.ceil(8 * ((sp or 0.02) / max(abs(m or 0), 0.005)) ** 2))
    )
    label = s.metric(key)["label"]
    if m is None:
        return Explanation(
            key,
            was,
            now,
            None,
            n,
            sp,
            False,
            False,
            "none",
            ["No earlier value to compare with."],
            repetitions,
        )
    past = abs(m) > n
    real = False if not past else None if sp is None else abs(m) > sp
    if sp is None:
        spread_text = (
            "; only each run's best repetition was kept, so it is "
            "not shown to be more than their spread"
            if past
            else ""
        )
    elif sp:
        spread_text = f"; its repetitions spread {pct(sp, False)}" + (
            ", as much as it moved: not shown to be real" if abs(m) <= sp else ""
        )
    else:
        spread_text = ""
    lines = [
        f"{label} {pct(m)}: {'past' if past else 'within'} its noise "
        f"(±{pct(n, False)}){spread_text}."
    ]
    if not past:
        return Explanation(
            key, was, now, m, n, sp, False, False, "none", lines, repetitions
        )
    cause = "unknown"
    ins = None if key == "instructions" else ch("instructions")
    cyc = None if key == "cycles" else ch("cycles")
    if ins is not None and abs(ins) > 0.01:
        cause = "code"
        lines.append(
            f"Instructions {pct(ins)}: the code does "
            f"{'more' if ins > 0 else 'less'} work."
        )
    elif cyc is not None and abs(cyc) > 0.02:
        cause = "layout"
        misses = [
            (k, ch(k))
            for k in counts_of_misses(s)
            if ch(k) is not None and abs(ch(k) or 0) > 0.1
        ]
        lines.append(
            f"Same instructions, cycles {pct(cyc)}: layout, caches "
            "or memory"
            + (
                " ("
                + ", ".join(f"{s.metric(k)['label']} {pct(v)}" for k, v in misses)
                + ")"
                if misses
                else ""
            )
            + "."
        )
    elif ins is not None or cyc is not None:
        cause = "host"
        lines.append(
            "Same instructions and cycles: the host (frequency, "
            "descheduling), not the code."
        )
    else:
        lines.append("No counters to tell the code from the host.")
    off_before = s.value(c, "off_cpu", before)
    off_after = s.value(c, "off_cpu", after)
    if off_after is not None and off_after - (off_before or 0) > 0.1:
        cause = "host"
        lines.append(
            f"Off CPU {pct(off_after, False)} of the time (was "
            f"{pct(off_before or 0, False)}): the host took the "
            "CPU."
        )
    return Explanation(key, was, now, m, n, sp, True, real, cause, lines, repetitions)


def pct(x: float | None, sign: bool = True) -> str:
    if x is None or not math.isfinite(x):
        return "–"
    digits = 1 if abs(x) < 0.1 else 0
    return f"{'+' if sign and x > 0 else ''}{x * 100:.{digits}f}%"


# A series over runs -------------------------------------------------------


@dataclass
class Band:
    lo: list[float | None]
    hi: list[float | None]
    steps: list[dict[str, Any]]  # [{"at": i, "dir": "up"/"down", "worse": bool/None}]


def band(
    points: Sequence[float | None],
    spreads: Sequence[float | None],
    n: float,
    least: float,
    better: str | None,
    window: int = 5,
) -> Band:
    """The noise band of a series: at each point, the median of up to
    `window` earlier points, give or take the larger of the noise and
    their own spread; a point out of it is a step."""
    lo: list[float | None] = []
    hi: list[float | None] = []
    steps: list[dict[str, Any]] = []
    for j, v in enumerate(points):
        before = [x for x in points[max(0, j - window) : j] if x is not None]
        if not before:
            lo.append(None)
            hi.append(None)
            continue
        base = statistics.median(before)
        tol = max(n, median(spreads[max(0, j - window) : j]) or 0)
        lo.append(base * (1 - tol))
        hi.append(base * (1 + tol))
        if (
            v is not None
            and (v < base * (1 - tol) or v > base * (1 + tol))
            and abs(v - base) > least
        ):
            steps.append(
                {
                    "at": j,
                    "dir": "up" if v > base else "down",
                    "worse": (worse_by(v, base, better) > 0 if better else None),
                }
            )
    return Band(lo, hi, steps)


@dataclass
class Trend:
    runs: list[int]  # run indices, oldest first
    entries: list[int | None]  # the variant's entry in each (None where it is not)
    points: list[float | None]
    spreads: list[float | None]
    # (lowest, highest, median) of the repetitions
    ranges: list[tuple[float, float, float | None] | None]
    band: Band


def trend(h: History, s: Suite, c: int, key: str, name: str, runs: list[int]) -> Trend:
    """A metric of a case under a variant's name over runs, with its noise
    band."""
    entries = [h.entry_in(r, name) for r in runs]
    entries = [e if e is not None and s.has(e) else None for e in entries]
    points = [s.value(c, key, e) for e in entries]
    spreads = [s.value(c, key + "_spread", e) for e in entries]
    ranges: list[tuple[float, float, float | None] | None] = []
    for e in entries:
        reps = s.reps(c, key, e)
        ranges.append((min(reps), max(reps), median(reps)) if reps else None)
    n = noise(h, s, key, runs[-1]) if runs else 0
    return Trend(
        runs,
        entries,
        points,
        spreads,
        ranges,
        band(
            points,
            spreads,
            n,
            floor(s, c, key, *[e for e in entries if e is not None]),
            s.metric(key).get("better"),
        ),
    )


# Comparing along a dimension ----------------------------------------------


def varying(h: History, entries: Collection[int]) -> list[str]:
    """The dimensions that vary among entries ("run" among them)."""
    return [d for d in [*h.dims, "run"] if len({h.dim(e, d) for e in entries}) > 1]


def default_held(
    h: History, entries: Collection[int], dim: str, others: Iterable[str]
) -> list[str]:
    """The dimensions held equal by default when comparing by `dim`: what
    the variant is, not what the run is, and not one the compared dimension
    determines (a git variant's ref goes with its name)."""
    run_dims = set(h.run_dims)
    held = []
    for d in others:
        if d in run_dims:
            continue
        by_value: dict[str, set[str]] = {}
        for e in entries:
            by_value.setdefault(h.dim(e, dim), set()).add(h.dim(e, d))
        determined = all(len([x for x in v if x]) <= 1 for v in by_value.values())
        varies = len(set().union(*by_value.values())) > 1
        if not (determined and varies):
            held.append(d)
    return held


@dataclass
class Pivot:
    dim: str
    values: list[str]
    base: str
    held: list[str]
    rows: list[dict[str, Any]]  # [{"case", "group", "cells": [{entry, value, ratio}]}]
    runs: int
    machines: int


def pivot(
    h: History,
    s: Suite,
    key: str,
    entries: Iterable[int],
    dim: str,
    base: str | None,
    held: Iterable[str],
    mode: str = "base",
) -> Pivot:
    """One dimension of the entries against a baseline value, the held
    dimensions equal: for each combination of them the latest run's entry
    of each value, a row per case. A cell's ratio is to the baseline's
    value, or (mode "norm") each first relative to its own run's
    reference."""
    values = list(dict.fromkeys(h.dim(e, dim) for e in entries))
    b = base if base in values else (values[0] if values else "")
    groups: dict[tuple[str, ...], dict[str, int]] = {}
    for e in entries:
        g = tuple(h.dim(e, d) for d in held)
        by_value = groups.setdefault(g, {})
        v, seen = h.dim(e, dim), by_value.get(h.dim(e, dim))
        if seen is None or h.entries[seen].run < h.entries[e].run:
            by_value[v] = e
    used = [(g, bv) for g, bv in groups.items() if b in bv and len(bv) > 1]

    def rel(c: int, e: int) -> float | None:
        r = h.reference(e)
        return None if r is None else ratio(s.value(c, key, e), s.value(c, key, r))

    def cell(c: int, e: int, be: int) -> float | None:
        if mode == "base":
            return ratio(s.value(c, key, e), s.value(c, key, be))
        return ratio(rel(c, e), rel(c, be))

    rows: list[dict[str, Any]] = []
    for c in range(len(s.cases)):
        for g, bv in used:
            be = bv[b]
            if all(s.value(c, key, bv[v]) is None for v in values if v in bv):
                continue
            rows.append(
                {
                    "case": c,
                    "group": " · ".join(x for x in g if x) if len(used) > 1 else "",
                    "cells": [
                        {
                            "entry": bv[v],
                            "value": s.value(c, key, bv[v]),
                            "ratio": cell(c, bv[v], be),
                        }
                        if v in bv
                        else None
                        for v in values
                    ],
                }
            )
    chosen = [e for _, bv in used for e in bv.values()]
    return Pivot(
        dim,
        values,
        b,
        list(held),
        rows,
        len({h.entries[e].run for e in chosen}),
        len({h.runs[h.entries[e].run].machine for e in chosen}),
    )


# What stands out about a case ---------------------------------------------


def flags(
    h: History,
    s: Suite,
    c: int,
    run: int,
    vs: int | None,
    gapped: Container[tuple[str, str]] = frozenset(),
) -> set[str]:
    """What stands out about a case in a run, against run `vs`: gap (its
    reference is behind; `gapped` holds the (suite, case) of the run's
    gaps), worse or better (its primary metric moved past its noise),
    noisy (repetitions spread widely), host (off CPU a quarter of its
    time), error."""
    found: set[str] = set()
    p = s.primary
    if (s.name, s.cases[c]) in gapped:
        found.add("gap")
    if vs is not None and p:
        verdicts = {
            x.verdict for x in changes(h, run, vs, [s.name], case=s.cases[c], keys=[p])
        }
        if "worse" in verdicts:
            found.add("worse")
        elif "better" in verdicts:
            found.add("better")
    for e in h.entries_of(s, run):
        if s.error(c, e) is not None:
            found.add("error")
        sp = s.value(c, p + "_spread", e) if p else None
        if p and sp is not None and sp > max(0.1, 2 * noise(h, s, p, run)):
            found.add("noisy")
        off = s.value(c, "off_cpu", e)
        threads = float(s.params[c].get("threads", s.threads[c] or 1))
        if off is not None and off > 0.25 and threads <= 1:
            found.add("host")
    return found
