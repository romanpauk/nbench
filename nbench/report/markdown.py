"""report.md: the run, the gaps of the reference, and every suite's results
relative to the reference."""

import re

from ..aggregate import worse_by

STATISTICS = re.compile(r"_(median|worst|spread|noise)$")


def fmt(value, digits=3):
    if value is None:
        return "–"
    if isinstance(value, str):
        return value
    if value == 0:
        return "0"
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
    lines = ["| " + " | ".join(header) + " |",
             "|" + "|".join("---" if i < text else "---:"
                            for i in range(len(header))) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


class Reading:
    """A results document with the questions reports ask of it."""

    def __init__(self, document, threshold=None):
        self.doc = document
        self.meta = document["meta"]
        self.metrics = document["metrics"]
        self.variants = self.meta["variant_order"]
        self.info = self.meta["variants"]
        self.threshold = (self.meta.get("threshold", 0.03)
                          if threshold is None else threshold)

    def metric(self, key):
        return self.metrics.get(key, {"label": key, "unit": "",
                                      "better": None, "section": "other",
                                      "noise": None, "abs_tol": 0,
                                      "explain": None})

    def label(self, key):
        m = self.metric(key)
        return m["label"] + (f" ({m['unit']})" if m["unit"] else "")

    def reference_of(self, variant):
        """The variant this one is compared with: the reference of its own
        matrix cell."""
        reference = self.meta["reference"]
        if reference in self.variants:
            return reference
        cell = self.info[variant]["cell"]
        return next((v for v in self.variants
                     if self.info[v]["base"] == reference
                     and self.info[v]["cell"] == cell), None)

    def references(self):
        return [v for v in self.variants if self.reference_of(v) == v]

    def peers(self, reference):
        return [v for v in self.variants
                if v != reference and self.reference_of(v) == reference]

    def keys(self, suite, cases=None):
        """The metric keys of a suite's cases, by section and definition."""
        found = {k for case, by_variant in suite["cases"].items()
                 if cases is None or case in cases
                 for result in by_variant.values() for k in result
                 if k != "error"}
        return sorted(found, key=lambda k: (
            SECTIONS_ORDER.index(self.metric(k)["section"])
            if self.metric(k)["section"] in SECTIONS_ORDER else 99,
            self.metric(k).get("order", 0), k))

    def gaps(self, suite):
        """Cases where the reference is worse than the best of its peers by
        more than the threshold, its own noise and the metric's noise:
        (ratio, case, reference, peer, ours, theirs, reasons)."""
        primary = suite["primary"]
        if not primary or self.metric(primary)["better"] is None:
            return []
        better = self.metric(primary)["better"]
        floor = self.metric(primary)["noise"] or 0
        found = []
        for case, by_variant in suite["cases"].items():
            for reference in self.references():
                ours = by_variant.get(reference, {})
                if primary not in ours:
                    continue
                rivals = [(by_variant[v][primary], v)
                          for v in self.peers(reference)
                          if primary in by_variant.get(v, {})]
                if not rivals:
                    continue
                value, who = (min(rivals) if better == "lower"
                              else max(rivals))
                theirs = by_variant[who]
                worse = worse_by(ours[primary], value, better)
                noise = max(self.threshold, floor,
                            ours.get(primary + "_noise", 0))
                if worse <= noise:
                    continue
                found.append((1 + worse, case, reference, who, ours, theirs,
                              self.reasons(ours, theirs, primary)))
        return sorted(found, key=lambda g: g[0], reverse=True)

    def reasons(self, ours, theirs, primary):
        reasons = []
        for key in sorted(ours):
            m = self.metric(key)
            if key == primary or m["explain"] is None or not m["better"]:
                continue
            a, b = ours.get(key), theirs.get(key)
            if a is None or b is None:
                continue
            more = a - b if m["better"] == "lower" else b - a
            if more > m["explain"] and worse_by(a, b, m["better"]) > 0.1:
                reasons.append(f"{key} {fmt(a)} vs {fmt(b)}")
        return reasons


SECTIONS_ORDER = ["time", "cpu", "cache", "memory", "process", "other", "run"]


def threads_of(case):
    found = re.search(r"threads:(\d+)", case)
    return int(found.group(1)) if found else 1


def render(document, threshold=None):
    r = Reading(document, threshold)
    meta, names = r.meta, r.variants
    project = meta.get("project", "")
    lines = [f"# {project} bench — {meta['date']}\n"]
    single = len(names) == 1
    commit = (f"Commit `{meta['commit']}`{' (dirty)' if meta['dirty'] else ''}"
              ", " if meta["commit"] else "")
    lines.append(
        f"{commit}{meta['cpu']}, kernel {meta['kernel']}, CPUs {meta['cpus']}. "
        f"{meta['repetitions']} repetitions, minimum time "
        f"{meta['min_time']} per case, "
        f"{'one at a time' if meta.get('serial') else 'side by side'}, "
        "every case in a fresh process for each variant, address "
        "randomization off, variant order rotated. Every number comes from "
        "the best repetition." +
        ("" if single else
         f" The reference is **{meta['reference']}**: its column is "
         "absolute and every other value is relative to it for the same row "
         "and measure (2 is twice its value, whichever way is better). "
         "results.json holds the absolute values.") + "\n")
    lines.append("## Variants\n")
    lines.append(table(
        ["name", "artifact", "package", "sha256", "values"],
        [[n, f"`{r.info[n]['artifact']}`" if r.info[n]["artifact"] else "–",
          r.info[n]["package"] or "–", r.info[n]["sha256"][:12] or "–",
          ", ".join(f"{k}=`{v}`" for k, v in r.info[n]["values"].items())
          or "–"] for n in names], text=5))

    suites = document["suites"]
    summary = []
    for suite in suites:
        primary = suite["primary"]
        better = r.metric(primary)["better"] if primary else None
        if not better or single:
            continue
        wins, counted = {n: 0 for n in names}, 0
        for by_variant in suite["cases"].values():
            values = [(by_variant[n][primary], n) for n in names
                      if primary in by_variant.get(n, {})]
            if len(values) > 1:
                best = min(values) if better == "lower" else max(values)
                wins[best[1]] += 1
                counted += 1
        if counted:
            summary.append(f"- **{suite['title']}**: best by "
                           f"{r.label(primary)} in {counted} cases: " +
                           ", ".join(f"{n} {wins[n]}" for n in names))
    if summary:
        lines.append("## Summary\n")
        lines.append("\n".join(summary) + "\n")

    if not single:
        all_gaps = [(suite, gap) for suite in suites for gap in r.gaps(suite)]
        lines.append(f"## Gaps: {len(all_gaps)} cases where the reference "
                     "is behind\n")
        lines.append(
            "The reference's best repetition worse than the best other "
            f"variant's by more than {r.threshold:.0%} and more than its own "
            "median is from its best. The counters listed are those where "
            "the reference spends noticeably more per operation.\n")
        if all_gaps:
            lines.append(table(
                ["suite", "case", "reference", "value", "best other",
                 "value", "ratio", "where the reference spends more"],
                [[suite["name"], f"`{case}`", ref, fmt(ours[suite['primary']]),
                  who, fmt(theirs[suite["primary"]]), f"{ratio:.2f}",
                  "; ".join(reasons) or "no counter stands out"]
                 for suite, (ratio, case, ref, who, ours, theirs, reasons)
                 in all_gaps], text=3))

    for suite in suites:
        lines += suite_section(r, suite)

    for view in document.get("views", []):
        suite = next(s for s in suites if s["name"] == view["suite"])
        lines.append(f"## {view['title']}\n")
        if view["description"]:
            lines.append(view["description"] + "\n")
        for case in view["cases"]:
            by_variant = suite["cases"][case]
            if len(view["cases"]) > 1:
                lines.append(f"`{case}`:\n")
            rows = []
            for n in names:
                ref = by_variant.get(r.reference_of(n) or n, {})
                result = by_variant.get(n, {})
                rows.append([n] + [
                    fmt(result.get(k)) if n == r.reference_of(n) or single
                    else rel(result.get(k), ref.get(k))
                    for k in view["metrics"]])
            lines.append(table(["variant"] + [r.label(k)
                                              for k in view["metrics"]], rows))

    if document.get("disagreements"):
        lines.append("## Disagreements\n")
        lines.append("Values every run of a case must agree on, that "
                     "differ:\n")
        lines.append(table(
            ["suite", "case", "key", "values"],
            [[d["suite"], f"`{d['case']}`", d["key"],
              "; ".join(f"{v}: {', '.join(fmt(x) for x in xs)}"
                        for v, xs in d["values"].items())]
             for d in document["disagreements"]], text=4))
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
        lines.append(table(["suite", "case", "variant", "spread"],
                           [[s, f"`{c}`", n, f"{x:.0%}"] for x, s, c, n in
                            sorted(noisy, reverse=True)], text=3))
    errors = [(s["name"], c, n, result["error"]) for s in suites
              for c, by_variant in s["cases"].items()
              for n, result in by_variant.items() if "error" in result]
    if errors:
        lines.append("## Failures\n")
        lines.append(table(["suite", "case", "variant", "error"],
                           [[s, f"`{c}`", n, str(e).replace("|", "\\|")]
                            for s, c, n, e in errors], text=4))
    if document.get("skipped"):
        lines.append("## Skipped\n")
        lines.append(table(["suite", "case", "variant", "reason"],
                           [[k["suite"], f"`{k['case']}`", k["variant"] or "–",
                             str(k["reason"]).replace("|", "\\|")]
                            for k in document["skipped"]], text=4))
    return "\n".join(lines)


def present(r, suite):
    """The variants that ran any case of the suite."""
    seen = {n for by_variant in suite["cases"].values() for n in by_variant}
    return [n for n in r.variants if n in seen]


def cell(r, by_variant, n, key, single):
    result = by_variant.get(n, {})
    if key not in result:
        return "error" if "error" in result else "–"
    reference = r.reference_of(n)
    if single or n == reference or reference is None:
        return fmt(result[key])
    return rel(result[key], by_variant.get(reference, {}).get(key))


def suite_section(r, suite):
    names = present(r, suite)
    single = len(names) == 1
    primary = suite["primary"]
    lines = [f"## {suite['title']}\n"]
    if suite.get("description"):
        lines.append(suite["description"] + "\n")
    groups = {}
    for case in suite["cases"]:
        groups.setdefault(suite["groups"].get(case, ""), []).append(case)
    if len(groups) == len(suite["cases"]):
        groups = {"": list(suite["cases"])}  # a group per case is no grouping
    for group, members in groups.items():
        keys = [k for k in r.keys(suite, members) if k != primary
                and r.metric(k)["section"] != "run"
                and not STATISTICS.search(k)]
        by_section = {}
        for key in keys:
            by_section.setdefault(r.metric(key)["section"], []).append(key)
        if len(groups) > 1:
            lines.append(f"### {group}\n")
        if primary:
            better = r.metric(primary)["better"]
            rows = []
            for case in members:
                by_variant = suite["cases"][case]
                values = [by_variant[n][primary] for n in names
                          if primary in by_variant.get(n, {})]
                best = (None if not values or not better else
                        min(values) if better == "lower" else max(values))
                rows.append([f"`{case}`"] + [
                    (f"**{cell(r, by_variant, n, primary, single)}**"
                     if best is not None and len(set(values)) > 1 and
                     by_variant.get(n, {}).get(primary) == best else
                     cell(r, by_variant, n, primary, single))
                    for n in names])
            lines.append(f"{r.label(primary)}:\n")
            lines.append(table(["case"] + names, rows))
        for section, section_keys in by_section.items():
            shown = section_keys[:5]
            rows = [[f"`{case}`"] + [" / ".join(
                cell(r, suite["cases"][case], n, k, single) for k in shown)
                for n in names] for case in members]
            more = len(section_keys) - len(shown)
            lines.append(" / ".join(r.label(k) for k in shown) +
                         (f" ({more} more in report.html)" if more else "") +
                         ":\n")
            lines.append(table(["case"] + names, rows))
    if primary == "ns_per_op" and not single:
        lines += scaling(r, suite)
    return lines


def scaling(r, suite):
    families = {}
    for case in suite["cases"]:
        if "threads:" in case:
            family = re.sub(r"threads:\d+", "threads:N", case)
            families.setdefault(family, {})[threads_of(case)] = case
    families = {f: c for f, c in families.items() if len(c) > 2}
    if not families:
        return []
    lines = ["### Scaling\n",
             "Operations per second over all threads; the host has "
             f"{r.meta['cpu_count']} CPUs.\n"]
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
                row.append(fmt(rate) if n == reference or not base
                           else rel(rate, 1e3 / base))
            rows.append(row)
        lines.append(f"`{family}` (M operations/s):\n")
        lines.append(table(["variant"] + [str(t) for t in counts], rows))
    return lines
