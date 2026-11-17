"""Test vectors for the explorer: what nbench/analysis.py computes from each
fixture's data (web/public/fixtures), which web/test/analysis.test.ts
requires the page's own analysis (web/src/analysis) to compute too.

    python3 tests/vectors.py        writes web/test/vectors.json

tests/test_analysis.py checks that the file is what this writes, so a rule
changed on one side and not the other fails a test."""

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nbench import analysis  # noqa: E402
from nbench.model import History  # noqa: E402
from nbench.report import dataset  # noqa: E402

FIXTURES = ROOT / "web" / "public" / "fixtures"
OUT = ROOT / "web" / "test" / "vectors.json"
EXPLAINED = 40  # explanations of the first changes of each fixture
TRENDS = 4  # cases of each suite followed over the runs
PIVOTS = 3  # suites compared along their first dimension
ROWS = 60  # the first rows of each comparison
FLAGGED = 150  # the first cases of each suite whose flags are kept


def num(x):
    """A number as the vectors keep it: 12 significant digits, None for
    none or an infinity."""
    if x is None or isinstance(x, bool) or not isinstance(x, (int, float)):
        return x
    if not math.isfinite(x):
        return None
    return float(f"{x:.12g}")


def of(h, data):
    out = {
        "previous": [h.previous(r.index) for r in h.runs],
        "reference": [e.reference for e in h.entries],
        "changes": [],
        "explain": [],
        "trends": [],
        "pivots": [],
        "flags": [],
    }
    for r in h.runs:
        p = h.previous(r.index)
        if p is None:
            continue
        for x in analysis.changes(h, r.index, p):
            if x.key == "error":
                continue  # the page lists failures, not as changes
            out["changes"].append(
                {
                    "run": r.index,
                    "against": p,
                    "suite": x.suite.name,
                    "case": x.suite.cases[x.case],
                    "entry": x.entry,
                    "before": x.before,
                    "key": x.key,
                    "verdict": x.verdict,
                    "change": num(x.change),
                }
            )
    for v in out["changes"][:EXPLAINED]:
        s = h.suite(v["suite"])
        why = analysis.explain(
            h, s, s.index(v["case"]), v["before"], v["entry"], v["key"]
        )
        out["explain"].append(
            {
                "suite": v["suite"],
                "case": v["case"],
                "before": v["before"],
                "after": v["entry"],
                "key": v["key"],
                "past": why.past,
                "real": why.real,
                "cause": why.cause,
                "repetitions": why.repetitions,
                "lines": why.lines,
            }
        )
    for s in h.suites:
        if not s.primary:
            continue
        followed = 0
        for c in range(len(s.cases)):
            if followed == TRENDS:
                break
            runs = [r.index for r in h.runs if s.ran(c, h.entries_of(s, r.index))]
            if len(runs) < 3:
                continue
            last = h.entries_of(s, runs[-1])
            name = h.label(
                h.reference(last[0]) if h.reference(last[0]) is not None else last[0]
            )
            runs = [r for r in runs if h.entry_in(r, name) is not None]
            if len(runs) < 3:
                continue
            t = analysis.trend(h, s, c, s.primary, name, runs)
            followed += 1
            out["trends"].append(
                {
                    "suite": s.name,
                    "case": s.cases[c],
                    "key": s.primary,
                    "name": name,
                    "runs": runs,
                    "noise": num(analysis.noise(h, s, s.primary, runs[-1])),
                    "points": [num(x) for x in t.points],
                    "lo": [num(x) for x in t.band.lo],
                    "hi": [num(x) for x in t.band.hi],
                    "steps": t.band.steps,
                }
            )
    for s in [s for s in h.suites if s.primary][:PIVOTS]:
        entries = [
            e for r in h.runs if not r.quick for e in h.entries_of(s, r.index)
        ] or [e for r in h.runs for e in h.entries_of(s, r.index)]
        dims = analysis.varying(h, entries)
        if not dims:
            continue
        dim = dims[0]
        others = [d for d in dims if d not in (dim, "run")]
        held = analysis.default_held(h, entries, dim, others)
        for mode in ("base", "norm"):
            p = analysis.pivot(h, s, s.primary, entries, dim, "", held, mode)
            out["pivots"].append(
                {
                    "suite": s.name,
                    "key": s.primary,
                    "entries": entries,
                    "dims": dims,
                    "dim": dim,
                    "others": others,
                    "held": held,
                    "mode": mode,
                    "values": p.values,
                    "base": p.base,
                    "rows": [
                        {
                            "case": s.cases[row["case"]],
                            "group": row["group"],
                            "cells": [
                                None
                                if x is None
                                else {
                                    "entry": x["entry"],
                                    "value": num(x["value"]),
                                    "ratio": num(x["ratio"]),
                                }
                                for x in row["cells"]
                            ],
                        }
                        for row in p.rows[:ROWS]
                    ],
                }
            )
    latest = h.runs[-1].index
    vs = h.previous(latest)
    gapped = {(g["suite"], g["case"]) for g in data["gaps"] if g["run"] == latest}
    for s in h.suites:
        entries = h.entries_of(s, latest)
        ran = [c for c in range(len(s.cases)) if s.ran(c, entries)]
        for c in ran[:FLAGGED]:
            out["flags"].append(
                {
                    "suite": s.name,
                    "case": s.cases[c],
                    "flags": sorted(analysis.flags(h, s, c, latest, vs, gapped)),
                }
            )
    out["flags_run"], out["flags_vs"] = latest, vs
    return out


def build():
    found = {}
    for path in sorted(FIXTURES.glob("*.b64")):
        data = dataset.unpack(path.read_text())
        found[path.stem] = of(History.of_dataset(data), data)
    return (
        json.dumps(
            found,
            indent=None,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )


if __name__ == "__main__":
    OUT.write_text(build())
    print(f"{OUT}: {OUT.stat().st_size} bytes")
