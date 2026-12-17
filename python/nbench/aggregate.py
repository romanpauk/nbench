#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""From repetitions to one result per case and variant."""

import re
import statistics
from collections.abc import Iterable

# what aggregate adds of the primary metric: statistics of it, not metrics
# of their own
STATISTICS = ("_median", "_worst", "_spread", "_noise")
STATISTIC = re.compile(f"({'|'.join(STATISTICS)})$")
# what a result holds besides its metrics: its error, its repetitions' values
NOT_METRICS = ("error", "reps")


def metric_keys(results: Iterable[dict]) -> set[str]:
    """The metric keys of results."""
    return {k for result in results for k in result if k not in NOT_METRICS}


def numeric(run):
    return {
        k: v
        for k, v in run.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    }


def worse_by(value, best, better):
    """How much worse value is than best, as a fraction (0.1 = 10%)."""
    if better == "higher":
        return best / value - 1 if value else float("inf")
    return value / best - 1 if best else (0.0 if value == best else float("inf"))


def aggregate(runs, primary, better, mode, metrics, keep=None):
    """One result of a case's repetitions under one variant.

    best-run takes every metric from the repetition best by primary, so they
    describe one run; best-each takes each metric's best by its own
    direction (the median of informational ones). The primary metric's
    median, worst, spread (worst against best) and noise (median against
    best, which one runaway repetition does not move) come with it.
    keep(key) chooses the metrics whose every repetition is kept, as reps,
    from the best repetition by primary to the worst."""
    good = [r for r in runs if "error" not in r]
    if not good:
        return {"error": runs[0]["error"] if runs else "not run"}
    if primary and all(primary in r for r in good):
        good = sorted(good, key=lambda r: r[primary], reverse=better == "higher")
    else:
        primary = None
        if mode == "best-run" and len(good) > 1:
            mode = "best-each"
    if mode == "best-run":
        result = numeric(good[0])
    else:
        result = {}
        keys = {k for r in good for k in numeric(r)}
        for key in sorted(keys):
            values = [r[key] for r in good if key in numeric(r)]
            direction = metrics.get(key).better
            result[key] = (
                min(values)
                if direction == "lower"
                else max(values)
                if direction == "higher"
                else statistics.median(values)
            )
    if primary and len(good) > 1:
        # how repetitions differ: nothing to say of one
        values = [r[primary] for r in good]
        best, median = values[0], statistics.median(values)
        result[primary + "_median"] = median
        result[primary + "_worst"] = values[-1]
        result[primary + "_spread"] = worse_by(values[-1], best, better)
        result[primary + "_noise"] = worse_by(median, best, better)
    result["repetitions"] = len(good)
    if keep and len(good) > 1:
        reps = {k: [r[k] for r in good if k in numeric(r)] for k in result if keep(k)}
        result["reps"] = {k: v for k, v in reps.items() if len(v) > 1}
    return result


def disagreements(keys, runs_by_variant):
    """The keys whose values differ between any two runs of a case, across
    variants: [(key, {variant: [values]})]."""
    found = []
    for key in keys:
        seen = {}
        for variant, runs in runs_by_variant.items():
            values = sorted({r[key] for r in runs if "error" not in r and key in r})
            if values:
                seen[variant] = values
        if len({v for values in seen.values() for v in values}) > 1:
            found.append((key, seen))
    return found
