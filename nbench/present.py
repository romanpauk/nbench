"""The answers of query.py as text for a terminal: the same records the
JSON and the agent interface give, for a person to read."""

from .analysis import pct
from .report.markdown import fmt


def unit(x):
    return f" {x}" if x else ""


def change_line(x):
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
    return (
        f"  {x['verdict']:7} {x['suite']}/{x['case']} [{names}] "
        f"{x['metric']}: {fmt(x['was'])} -> {fmt(x['now'])}"
        f"{unit(x['unit'])}{moved}"
    )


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
    lines = [f"{run_name(a, a['run'])} against {run_name(a, a['against'])}", summary(a)]
    lines += [change_line(x) for x in a["items"]]
    return lines + more(a, len(a["items"])) + [a["view"]]


def gaps(a):
    lines = [f"{run_name(a, a['run'])}: {a['total']} gaps"]
    for g in a["items"]:
        ratio = "∞" if g["ratio"] is None else f"{g['ratio']:.2f}x"
        why = "; ".join(
            f"{c['metric']} {fmt(c['reference'])} vs {fmt(c['other'])}"
            for c in g["counters"]
        )
        lines.append(
            f"  {ratio:>7}  {g['suite']}/{g['case']}: "
            f"{g['reference']} {fmt(g['value'])} vs {g['best_other']} "
            f"{fmt(g['other_value'])}{unit(g['unit'])}" + (f"  ({why})" if why else "")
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
    width = max([len(m["label"]) + len(unit(m["unit"])) for m in a["metrics"]] + [6])
    lines.append("  " + " " * width + "".join(f"{n:>22}" for n in names))
    for m in a["metrics"]:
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
            cells.append(f"{fmt(v['value']) + r:>22}")
        lines.append(f"  {(m['label'] + unit(m['unit'])):<{width}}" + "".join(cells))
    return [*lines, a["view"]]


def trend(a):
    lines = [
        f"{a['suite']}/{a['case']} {a['label']}{unit(a['unit'])} of "
        f"{a['variant']} over {len(a['points'])} runs (noise "
        f"{pct(a['noise'], False)}, {a['steps']} steps)"
    ]
    for p in a["points"]:
        band = f"  band {fmt(p['band'][0])}..{fmt(p['band'][1])}" if p["band"] else ""
        reps = f"  reps {fmt(p['low'])}..{fmt(p['high'])}" if "low" in p else ""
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
            f" {fmt(p['value']):>10}"
            f"{reps}{band}{step}"
        )
    return [*lines, a["view"]]


def compare(a):
    lines = [
        f"{a['suite']} {a['label']}{unit(a['unit'])} by {a['dim']} "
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
                cells.append(f"{fmt(cell['value']):>14}")
            elif cell["ratio"] is None:
                cells.append(f"{'–':>14}")
            else:
                cells.append(f"{cell['ratio']:>13.3g}x")
        lines.append(f"  {name[:40]:<40}" + "".join(cells))
    return lines + more(a, len(a["rows"])) + [a["view"]]


def explain(a):
    lines = [
        f"{a['suite']}/{a['case']} {a['label']} of {a['variant']}: "
        f"{fmt(a['was'])} -> {fmt(a['now'])}{unit(a['unit'])}, "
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
