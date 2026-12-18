#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""report.md: the run, the gaps of the reference, and every suite's results
relative to the reference."""

import re
from typing import Any

from .. import analysis
from ..aggregate import STATISTIC, metric_keys
from ..model import UNKNOWN, History, place
from ..scale import scale
from ..suites import threads_of


def fmt(value, digits=3):
    if value is None:
        return "–"
    if isinstance(value, str):
        return value
    if value == 0:
        return "0"
    if isinstance(value, int) or (
        isinstance(value, float) and value.is_integer() and abs(value) < 1e15
    ):
        return f"{int(value):,}" if abs(value) >= 1000 else str(int(value))
    magnitude = abs(value)
    if magnitude >= 1000:
        return f"{value:,.0f}"
    if magnitude >= 1:
        return f"{value:.{max(0, digits - len(str(int(magnitude))))}f}"
    return f"{value:.{digits}g}"


def rel(value, base):
    """value relative to base: base is 1."""
    if value is None:
        return "–"
    if base is None:
        return fmt(value)
    if base == 0:
        return "1.00" if value == 0 else "–"
    ratio = value / base
    return fmt(ratio) if ratio >= 1 or ratio < 0.001 else f"{ratio:.3f}"


def table(header, rows, text=1):
    """A markdown table; the first `text` columns left-aligned, the rest
    numbers."""
    lines = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join("---" if i < text else "---:" for i in range(len(header))) + "|",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


class Reading:
    """A results document with the questions report.md asks of it; the
    rules (references, gaps) are the model's and the analysis'."""

    def __init__(self, document, threshold=None):
        self.doc = document
        self.meta = document["meta"]
        self.metrics = document["metrics"]
        self.variants = self.meta["variant_order"]
        self.info = self.meta["variants"]
        self.threshold = (
            self.meta.get("threshold", 0.03) if threshold is None else threshold
        )
        self.history = History.of([(None, document)])

    def metric(self, key, suite=None):
        """What a key is: the suite's definition, else the run's."""
        if suite is not None and key in suite.get("metrics", {}):
            return suite["metrics"][key]
        return self.metrics.get(key, dict(UNKNOWN, label=key))

    def label(self, key, suite=None, unit=None):
        """A metric's name, with the unit it is shown in (its own unless
        given)."""
        m = self.metric(key, suite)
        shown = m["unit"] if unit is None else unit
        return m["label"] + (f" ({shown})" if shown else "")

    def scale(self, key, suite, members, names):
        """The scale of a metric's values in a table of these cases and
        variants."""
        return scale(
            self.metric(key, suite)["unit"],
            [
                suite["cases"][case].get(n, {}).get(key)
                for case in members
                for n in names
            ],
        )

    def reference_of(self, variant):
        """The variant this one is compared with: the reference of its own
        matrix cell."""
        h = self.history
        e = h.entry_in(0, variant)
        r = None if e is None else h.reference(e)
        return None if r is None else h.label(r)

    def references(self):
        return [self.history.label(e) for e in self.history.references(0)]

    def peers(self, reference):
        e = self.history.entry_in(0, reference)
        return (
            [] if e is None else [self.history.label(p) for p in self.history.peers(e)]
        )

    def keys(self, suite, cases=None):
        """The metric keys of a suite's cases, by section and definition."""
        found = metric_keys(
            result
            for case, by_variant in suite["cases"].items()
            if cases is None or case in cases
            for result in by_variant.values()
        )
        return sorted(found, key=lambda k: place(k, self.metric(k, suite)))

    def gaps(self):
        """analysis.gaps of the run, at this reading's threshold."""
        return analysis.gaps(self.history, 0, threshold=self.threshold)


def render(document, threshold=None):
    r = Reading(document, threshold)
    meta, names = r.meta, r.variants
    project = meta.get("project", "")
    lines = [f"# {project} bench — {meta['date']}\n"]
    single = len(names) == 1
    commit = (
        f"Commit `{meta['commit']}`{' (dirty)' if meta['dirty'] else ''}, "
        if meta["commit"]
        else ""
    )
    lines.append(
        f"{commit}{meta['cpu']}, kernel {meta['kernel']}, CPUs {meta['cpus']}. "
        f"{meta['repetitions']} repetitions, minimum time "
        f"{meta['min_time']} per case, "
        f"{'one at a time' if meta.get('serial') else 'side by side'}, "
        "every case in a fresh process for each variant, address "
        "randomization off, variant order rotated. Every number comes from "
        "the best repetition."
        + (
            ""
            if single
            else f" The reference is **{meta['reference']}**: its column is "
            "absolute and every other value is relative to it for the same row "
            "and measure (2 is twice its value, whichever way is better). "
            "results.json holds the absolute values."
        )
        + "\n"
    )
    lines.append("## Variants\n")
    lines.append(
        table(
            ["name", "artifact", "package", "sha256", "values"],
            [
                [
                    n,
                    f"`{r.info[n]['artifact']}`" if r.info[n]["artifact"] else "–",
                    r.info[n]["package"] or "–",
                    r.info[n]["sha256"][:12] or "–",
                    ", ".join(f"{k}=`{v}`" for k, v in r.info[n]["values"].items())
                    or "–",
                ]
                for n in names
            ],
            text=5,
        )
    )

    suites = document["suites"]
    summary = []
    for suite in suites:
        primary = suite["primary"]
        better = r.metric(primary, suite)["better"] if primary else None
        if not better or single:
            continue
        wins, counted = dict.fromkeys(names, 0), 0
        for by_variant in suite["cases"].values():
            values = [
                (by_variant[n][primary], n)
                for n in names
                if primary in by_variant.get(n, {})
            ]
            if len(values) > 1:
                best = min(values) if better == "lower" else max(values)
                wins[best[1]] += 1
                counted += 1
        if counted:
            summary.append(
                f"- **{suite['title']}**: best by "
                f"{r.label(primary, suite)} in {counted} cases: "
                + ", ".join(f"{n} {wins[n]}" for n in names)
            )
    if summary:
        lines.append("## Summary\n")
        lines.append("\n".join(summary) + "\n")

    if not single:
        all_gaps = r.gaps()
        lines.append(f"## Gaps: {len(all_gaps)} cases where the reference is behind\n")
        lines.append(
            "The reference's best repetition worse than the best other "
            f"variant's by more than {r.threshold:.0%} and more than its own "
            "median is from its best. The counters listed are those where "
            "the reference spends noticeably more per operation.\n"
        )
        if all_gaps:
            # one scale for a suite's gaps: its numbers compare down the table
            by_suite: dict[Any, list[float]] = {}
            for g in all_gaps:
                by_suite.setdefault(g.suite, []).extend([g.ours, g.theirs])
            scales = {
                s: scale(s.metric(s.primary)["unit"] if s.primary else "", values)
                for s, values in by_suite.items()
            }

            def sc(g):
                return scales[g.suite]

            def spent(g, k, a, b):
                s = scale(g.suite.metric(k)["unit"], [a, b])
                return f"{s.text(a)} vs {s.quantity(b)}"

            lines.append(
                table(
                    [
                        "suite",
                        "case",
                        "reference",
                        "value",
                        "best other",
                        "value",
                        "ratio",
                        "where the reference spends more",
                    ],
                    [
                        [
                            g.suite.name,
                            f"`{g.suite.cases[g.case]}`",
                            r.history.label(g.ref),
                            sc(g).quantity(g.ours),
                            r.history.label(g.who),
                            sc(g).quantity(g.theirs),
                            "∞" if g.ratio == float("inf") else f"{g.ratio:.2f}",
                            "; ".join(
                                f"{k} {spent(g, k, a, b)}" for k, a, b in g.counters
                            )
                            or "no counter stands out",
                        ]
                        for g in all_gaps
                    ],
                    text=3,
                )
            )

    for suite in suites:
        lines += suite_section(r, suite)

    if document.get("disagreements"):
        lines.append("## Disagreements\n")
        lines.append("Values every run of a case must agree on, that differ:\n")
        lines.append(
            table(
                ["suite", "case", "key", "values"],
                [
                    [
                        d["suite"],
                        f"`{d['case']}`",
                        d["key"],
                        "; ".join(
                            f"{v}: {', '.join(fmt(x) for x in xs)}"
                            for v, xs in d["values"].items()
                        ),
                    ]
                    for d in document["disagreements"]
                ],
                text=4,
            )
        )
    if document.get("warnings"):
        lines.append("## Warnings\n")
        lines += [f"- {w}" for w in document["warnings"]] + [""]
    noisy = []
    for suite in suites:
        primary = suite["primary"]
        for case, by_variant in suite["cases"].items():
            for n, result in by_variant.items():
                spread = result.get(f"{primary}_spread", 0)
                if spread > 0.1:
                    noisy.append((spread, suite["name"], case, n))
    if noisy:
        lines.append("## Noisy cases\n")
        lines.append("Best and worst repetition more than 10% apart:\n")
        lines.append(
            table(
                ["suite", "case", "variant", "spread"],
                [
                    [s, f"`{c}`", n, f"{x:.0%}"]
                    for x, s, c, n in sorted(noisy, reverse=True)
                ],
                text=3,
            )
        )
    errors = [
        (s["name"], c, n, result["error"])
        for s in suites
        for c, by_variant in s["cases"].items()
        for n, result in by_variant.items()
        if "error" in result
    ]
    if errors:
        lines.append("## Failures\n")
        lines.append(
            table(
                ["suite", "case", "variant", "error"],
                [[s, f"`{c}`", n, str(e).replace("|", "\\|")] for s, c, n, e in errors],
                text=4,
            )
        )
    if document.get("skipped"):
        lines.append("## Skipped\n")
        lines.append(
            table(
                ["suite", "case", "variant", "reason"],
                [
                    [
                        k["suite"],
                        f"`{k['case']}`",
                        k["variant"] or "–",
                        str(k["reason"]).replace("|", "\\|"),
                    ]
                    for k in document["skipped"]
                ],
                text=4,
            )
        )
    if document.get("calibrated"):
        sized = (document["meta"].get("sizing") or {}).get("from") or []
        lines.append("## Calibrated anew\n")
        lines.append(
            f"Cases that their baselines ({', '.join(sized)}) had, which "
            "calibrated their iterations anew rather than run theirs: their "
            "counts per operation are not compared with them.\n"
        )
        lines.append(
            table(
                ["suite", "case", "variant", "why"],
                [
                    [
                        k["suite"],
                        f"`{k['case']}`",
                        k["variant"] or "–",
                        str(k["reason"]).replace("|", "\\|"),
                    ]
                    for k in document["calibrated"]
                ],
                text=4,
            )
        )
    return "\n".join(lines)


def present(r, suite):
    """The variants that ran any case of the suite."""
    seen = {n for by_variant in suite["cases"].values() for n in by_variant}
    return [n for n in r.variants if n in seen]


def cell(r, by_variant, n, key, single, sc):
    result = by_variant.get(n, {})
    if key not in result:
        return "error" if "error" in result else "–"
    reference = r.reference_of(n)
    if single or n == reference or reference is None:
        return sc.text(result[key])
    return rel(result[key], by_variant.get(reference, {}).get(key))


def suite_section(r, suite):
    names = present(r, suite)
    single = len(names) == 1
    primary = suite["primary"]
    lines = [f"## {suite['title']}\n"]
    if suite.get("description"):
        lines.append(suite["description"] + "\n")
    groups: dict[Any, list[Any]] = {}
    for case in suite["cases"]:
        groups.setdefault(suite["groups"].get(case, ""), []).append(case)
    if len(groups) == len(suite["cases"]):
        groups = {"": list(suite["cases"])}  # a group per case is no grouping
    for group, members in groups.items():
        keys = [
            k
            for k in r.keys(suite, members)
            if k != primary
            and r.metric(k, suite)["section"] != "run"
            and not STATISTIC.search(k)
        ]
        by_section: dict[str, list[str]] = {}
        for key in keys:
            by_section.setdefault(r.metric(key, suite)["section"], []).append(key)
        if len(groups) > 1:
            lines.append(f"### {group}\n")
        if primary:
            better = r.metric(primary, suite)["better"]
            sc = r.scale(primary, suite, members, names)
            rows = []
            for case in members:
                by_variant = suite["cases"][case]
                values = [
                    by_variant[n][primary]
                    for n in names
                    if primary in by_variant.get(n, {})
                ]
                best = (
                    None
                    if not values or not better
                    else min(values)
                    if better == "lower"
                    else max(values)
                )
                rows.append(
                    [f"`{case}`"]
                    + [
                        (
                            f"**{cell(r, by_variant, n, primary, single, sc)}**"
                            if best is not None
                            and len(set(values)) > 1
                            and by_variant.get(n, {}).get(primary) == best
                            else cell(r, by_variant, n, primary, single, sc)
                        )
                        for n in names
                    ]
                )
            lines.append(f"{r.label(primary, suite, sc.unit)}:\n")
            lines.append(table(["case", *names], rows))
        for section_keys in by_section.values():
            shown = section_keys[:5]
            scales = [r.scale(k, suite, members, names) for k in shown]
            rows = [
                [f"`{case}`"]
                + [
                    " / ".join(
                        cell(r, suite["cases"][case], n, k, single, s)
                        for k, s in zip(shown, scales, strict=True)
                    )
                    for n in names
                ]
                for case in members
            ]
            more = len(section_keys) - len(shown)
            lines.append(
                " / ".join(
                    r.label(k, suite, s.unit)
                    for k, s in zip(shown, scales, strict=True)
                )
                + (f" ({more} more in report.html)" if more else "")
                + ":\n"
            )
            lines.append(table(["case", *names], rows))
    if primary == "ns_per_op" and not single:
        lines += scaling(r, suite)
    return lines


def scaling(r, suite):
    families: dict[str, dict[int, str]] = {}
    for case in suite["cases"]:
        if "threads:" in case:
            family = re.sub(r"threads:\d+", "threads:N", case)
            families.setdefault(family, {})[threads_of(case)] = case
    families = {f: c for f, c in families.items() if len(c) > 2}
    if not families:
        return []
    lines = [
        "### Scaling\n",
        "Operations per second over all threads; the host has "
        f"{r.meta['cpu_count']} CPUs.\n",
    ]
    for family, by_threads in families.items():
        counts = sorted(by_threads)
        rows = []
        for n in r.variants:
            reference = r.reference_of(n)
            row = [n]
            for t in counts:
                by_variant = suite["cases"][by_threads[t]]
                ours = by_variant.get(n, {}).get("ns_per_op")
                base = by_variant.get(reference, {}).get("ns_per_op")
                rate = 1e3 / ours if ours else None
                row.append(
                    fmt(rate) if n == reference or not base else rel(rate, 1e3 / base)
                )
            rows.append(row)
        lines.append(f"`{family}` (M operations/s):\n")
        lines.append(table(["variant"] + [str(t) for t in counts], rows))
    return lines
