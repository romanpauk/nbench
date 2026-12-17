#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""The answers of query.py as text for a terminal: the same records the
JSON and the agent interface give, for a person to read."""

from .analysis import pct
from .scale import scale


def unit(x):
    return f" {x}" if x else ""


def change_line(x, noise=False):
    """A change as a line: suite/case [variant] metric: before -> after
    (percent); with noise, the noise it moved past at the end."""
    names = (
        x["variant"]
        if "was_variant" not in x
        else f"{x['was_variant']} -> {x['variant']}"
    )
    if x["metric"] == "error":
        return (
            f"  {x['verdict']:7} {x['suite']}/{x['case']} [{names}] error: {x['now']}"
        )
    moved = f" ({pct(x['change'])})" if x["change"] is not None else ""
    s = scale(x["unit"], [x["was"], x["now"]])
    past = f", past its noise of {x['noise'] * 100:.3g}%" if noise else ""
    return (
        f"  {x['verdict']:7} {x['suite']}/{x['case']} [{names}] "
        f"{x['metric']}: {s.text(x['was'])} -> {s.text(x['now'])}"
        f"{unit(s.unit)}{moved}{past}"
    )


def judged(answer, metrics):
    """The changes of the metrics a gate judges, every one: a line of how
    many, then each with the noise it moved past."""
    s = answer["summary"]
    named = ", ".join(metrics) if metrics else "every metric"
    lines = [
        f"judged ({named}): {s['worse']} worse, {s['better']} better, "
        f"{s['changed']} other past their noise"
    ]
    return lines + [change_line(x, noise=True) for x in answer["items"]]


def uncompared(items, reasons=None):
    """The cases and suites that were not compared: a line of how many of
    each kind, then each by name; a resized case with its iterations
    before and now, and why it calibrated anew where reasons {(suite,
    case, variant): why} says."""
    if not items:
        return []
    counts = {k: sum(1 for x in items if x["kind"] == k) for k in KINDS}
    lines = [
        "not compared: " + ", ".join(f"{n} {KINDS[k]}" for k, n in counts.items() if n)
    ]
    for x in items:
        variant = f" [{x['variant']}]" if x.get("variant") else ""
        if x["case"] is None:
            cases = x.get("cases", 0)
            lines.append(f"  {x['kind']:7} suite {x['suite']}{variant}: {cases} cases")
            continue
        line = f"  {x['kind']:7} {x['suite']}/{x['case']}{variant}"
        if x["kind"] == "resized":
            line += f": {x['was']:g} iterations, now {x['now']:g}"
            why = (reasons or {}).get((x["suite"], x["case"], x.get("variant")))
            if why:
                line += f" ({why})"
        lines.append(line)
    return lines


# what uncompared names each kind of
KINDS = {"new": "new", "gone": "gone", "resized": "of other iterations"}


def summary(answer):
    s = answer["summary"]
    total = s["worse"] + s["better"] + s["changed"]
    return (
        f"{total} metrics changed past their noise: {s['worse']} worse, "
        f"{s['better']} better, {s['changed']} other"
    )


def run_name(a, ident):
    r = a["runs"][ident]
    return (
        f"{ident} ({r['date']} {r['commit']}{'+' if r['dirty'] else ''}"
        f" {r['machine']}{' quick' if r['quick'] else ''})"
    )


def more(answer, shown):
    rest = answer["total"] - answer.get("offset", 0) - shown
    return (
        [f"  ... {rest} more (--offset {answer.get('offset', 0) + shown})"]
        if rest > 0
        else []
    )


def runs(a):
    return [
        f"{r['id']}  {r['date']}  {r['commit']}{'+' if r['dirty'] else ''}"
        f"  {r['branch'] or '-'}  {r['machine']}"
        f"{'  quick' if r['quick'] else ''}  "
        f"{', '.join(r['variants'])}"
        for r in a["runs"]
    ]


def changes(a):
    """The changes answer as lines: the runs and how many changed, the
    judged metrics' changes (every one) where it has them, what was not
    compared, then the changes of every metric, the largest first."""
    lines = [
        f"{run_name(a, a['run'])} against {run_name(a, a['against'])}",
        summary(a),
    ]
    if a.get("relation"):
        lines.append(f"{a['against']} is of {a['relation']}")
    lines += [f"skipped {ident}: its gate failed" for ident in a.get("skipped", ())]
    if "judged" in a:
        lines += judged(a["judged"], a["judged"]["metrics"])
    lines += uncompared(a.get("uncompared"))
    if "judged" in a and a["items"]:
        lines.append("every metric, the largest first:")
    lines += [change_line(x) for x in a["items"]]
    return lines + more(a, len(a["items"])) + [a["view"]]


def counter(c):
    s = scale(c.get("unit", ""), [c["reference"], c["other"]])
    return (
        f"{c['metric']} {s.text(c['reference'])} vs {s.text(c['other'])}{unit(s.unit)}"
    )


def gaps(a):
    lines = [f"{run_name(a, a['run'])}: {a['total']} gaps"]
    for g in a["items"]:
        ratio = "∞" if g["ratio"] is None else f"{g['ratio']:.2f}x"
        why = "; ".join(counter(c) for c in g["counters"])
        s = scale(g["unit"], [g["value"], g["other_value"]])
        lines.append(
            f"  {ratio:>7}  {g['suite']}/{g['case']}: "
            f"{g['reference']} {s.text(g['value'])} vs {g['best_other']} "
            f"{s.text(g['other_value'])}{unit(s.unit)}" + (f"  ({why})" if why else "")
        )
    return lines + more(a, len(a["items"])) + [a["view"]]


def case(a):
    names = [v["name"] for v in a["variants"]]
    lines = [
        f"{a['suite']}/{a['case']} in {run_name(a, a['run'])}"
        + (f"  [{', '.join(a['flags'])}]" if a["flags"] else "")
    ]
    if a["params"]:
        lines.append("  " + " ".join(f"{k}={v}" for k, v in a["params"].items()))
    lines += [
        f"  {v['name']}: error: {v['error']}" for v in a["variants"] if "error" in v
    ]
    scales = [
        scale(m["unit"], [v["value"] for v in m["values"].values() if v])
        for m in a["metrics"]
    ]
    width = max(
        [
            len(m["label"]) + len(unit(s.unit))
            for m, s in zip(a["metrics"], scales, strict=True)
        ]
        + [6]
    )
    lines.append("  " + " " * width + "".join(f"{n:>22}" for n in names))
    for m, s in zip(a["metrics"], scales, strict=True):
        cells = []
        for n in names:
            v = m["values"].get(n)
            if v is None:
                cells.append(f"{'–':>22}")
                continue
            r = (
                f" {v['ratio']:.3g}x"
                if v.get("ratio") is not None
                else " –"
                if "ratio" in v
                else ""
            )
            cells.append(f"{s.text(v['value']) + r:>22}")
        lines.append(f"  {(m['label'] + unit(s.unit)):<{width}}" + "".join(cells))
    return [*lines, a["view"]]


def trend(a):
    s = scale(
        a["unit"],
        [p[k] for p in a["points"] for k in ("value", "low", "high") if k in p]
        + [b for p in a["points"] if p["band"] for b in p["band"]],
    )
    text = s.text
    lines = [
        f"{a['suite']}/{a['case']} {a['label']}{unit(s.unit)} of "
        f"{a['variant']} over {len(a['points'])} runs (noise "
        f"{pct(a['noise'], False)}, {a['steps']} steps)"
    ]
    for p in a["points"]:
        band = f"  band {text(p['band'][0])}..{text(p['band'][1])}" if p["band"] else ""
        reps = f"  reps {text(p['low'])}..{text(p['high'])}" if "low" in p else ""
        step = (
            (
                f"  STEP {p['step']}"
                + (
                    " worse"
                    if p.get("worse")
                    else " better"
                    if p.get("worse") is False
                    else ""
                )
            )
            if p["step"]
            else ""
        )
        r = a["runs"][p["run"]]
        lines.append(
            f"  {r['date']} {r['commit']:<9} {r['machine'][:12]:<12}"
            f" {text(p['value']):>10}"
            f"{reps}{band}{step}"
        )
    return [*lines, a["view"]]


def compare(a):
    s = scale(
        a["unit"],
        [c["value"] for row in a["rows"] for c in row["cells"].values() if c],
    )
    lines = [
        f"{a['suite']} {a['label']}{unit(s.unit)} by {a['dim']} "
        f"against {a['base']}"
        + (f", holding {', '.join(a['held'])} equal" if a["held"] else "")
        + (" (each against its run's reference first)" if a["mode"] == "norm" else "")
    ]
    if a["from_machines"] > 1 or a["from_runs"] > 1:
        lines.append(f"  from {a['from_runs']} runs on {a['from_machines']} machines")

    def mean(v):
        g = a["geomean"][v]
        return "–" if g is None else f"{g:.3g}x"

    lines.append(
        f"  {'geometric mean':<40}" + "".join(f"{mean(v):>14}" for v in a["values"])
    )
    lines.append(f"  {'':<40}" + "".join(f"{v:>14}" for v in a["values"]))
    for row in a["rows"]:
        name = row["case"] + (f" · {row['group']}" if row["group"] else "")
        cells = []
        for v in a["values"]:
            cell = row["cells"].get(v)
            if not cell:
                cells.append(f"{'–':>14}")
            elif cell.get("base"):
                cells.append(f"{s.text(cell['value']):>14}")
            elif cell["ratio"] is None:
                cells.append(f"{'–':>14}")
            else:
                cells.append(f"{cell['ratio']:>13.3g}x")
        lines.append(f"  {name[:40]:<40}" + "".join(cells))
    return lines + more(a, len(a["rows"])) + [a["view"]]


def explain(a):
    s = scale(a["unit"], [a["was"], a["now"]])
    lines = [
        f"{a['suite']}/{a['case']} {a['label']} of {a['variant']}: "
        f"{s.text(a['was'])} -> {s.text(a['now'])}{unit(s.unit)}, "
        f"{run_name(a, a['against'])} -> {run_name(a, a['run'])}"
    ]
    lines += [f"  {x}" for x in a["lines"]]
    lines.append(
        f"  cause: {a['cause']}"
        + (
            ""
            if a["real"]
            else " (not shown to be real)"
            if a["real"] is False
            else " (its repetitions' spread is not known: confirm it)"
        )
    )
    lines.append(f"  confirm: {a['confirm']}")
    return [*lines, a["view"]]


TEXT = {
    "runs": runs,
    "changes": changes,
    "gaps": gaps,
    "case": case,
    "trend": trend,
    "compare": compare,
    "explain": explain,
}
