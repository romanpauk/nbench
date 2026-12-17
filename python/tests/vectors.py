#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Test vectors for the explorer: what python/nbench/analysis.py computes from each
fixture's data (explorer/public/fixtures; synthetic.b64 is python/tests/synthetic.py's),
which explorer/test/vectors.test.ts requires the page's own analysis
(explorer/src/analysis) to compute too.

    python3 python/tests/vectors.py    writes explorer/test/vectors.json, and
                                       explorer/test/scales.json: how
                                       python/nbench/scale.py writes numbers

python/tests/test_analysis.py checks that the file is what this writes, so a
rule changed on one side and not the other fails a test."""

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from nbench import analysis  # noqa: E402
from nbench.model import History  # noqa: E402
from nbench.report import dataset  # noqa: E402
from nbench.scale import scale  # noqa: E402

FIXTURES = ROOT / "explorer" / "public" / "fixtures"
OUT = ROOT / "explorer" / "test" / "vectors.json"
SCALES = ROOT / "explorer" / "test" / "scales.json"
COLUMN = 12  # the first values of each metric of each fixture's suites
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
        "failed": [],
        "order": [],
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
            # everything that changed, failures among it, as it is listed
            out["order"].append(
                f"{r.index}/{x.suite.name}/{x.suite.cases[x.case]}/{x.entry}/{x.key}"
            )
            if x.key == "error":  # the page lists failures apart
                out["failed"].append(
                    {
                        "run": r.index,
                        "suite": x.suite.name,
                        "case": x.suite.cases[x.case],
                        "entry": x.entry,
                        "before": x.before,
                    }
                )
                continue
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


def text(found):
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


def histories():
    for path in sorted(FIXTURES.glob("*.b64")):
        data = dataset.unpack(path.read_text())
        yield path.stem, History.of_dataset(data), data


def build():
    return text({name: of(h, data) for name, h, data in histories()})


# units and numbers that the fixtures do not have
SAMPLES: list[tuple[str, list[float | None]]] = [
    ("KiB", [812345, 1234567, 987654]),
    ("KiB", [1023, 1024, 1536]),
    ("ns/op", [12.3, 4567, 0.5]),
    ("ns", [0.004, 0.0002]),
    ("us", [999.6, 1500.25]),
    ("s", [0.002, 0.0031, None]),
    ("s", [3600, 7200.5]),
    ("MB", [12, 1500]),
    ("B", [1 << 40, 3 << 30]),
    ("", [1.2e9, 3.4e9, -2.5e9]),
    ("", [3, 0, 5]),
    ("", [12345678, 0.3]),
    ("/op", [0.5, 0.25, 1e-7]),
    ("per run", [1500, 2500]),
    ("share of wall time", [0.25, 0.031]),
    ("%", [1500.5, 3]),
    ("cycles/op", [2.5e6, 3.1e6]),
    ("ms", []),
    ("M guest instructions/s", [1500, 2200]),
    ("M guest instructions/s", [0.5, 0.2]),
    ("k", [0.25, 12]),
    ("ns per element", [1500, 2500]),
]


def scales():
    """How python/nbench/scale.py writes the samples, and every metric's numbers
    in the fixtures, each a column and each alone."""
    columns: list[tuple[str, list, int]] = [(u, xs, 3) for u, xs in SAMPLES] + [
        (u, xs, 4) for u, xs in SAMPLES
    ]
    for _, h, _ in histories():
        for s in h.suites:
            for k in s.shown:
                xs = [
                    s.value(c, k, e.index)
                    for c in range(len(s.cases))
                    for e in h.entries
                    if s.has(e.index)
                ]
                xs = [x for x in xs if x is not None][:COLUMN]
                if xs:
                    columns.append((s.metric(k)["unit"], xs, 3))
    out, seen = [], set()
    for unit, given, digits in columns:
        xs = [num(x) for x in given]  # as the page reads them
        if (unit, tuple(xs), digits) in seen:
            continue
        seen.add((unit, tuple(xs), digits))
        sc = scale(unit, xs, digits)
        out.append(
            {
                "unit": unit,
                "digits": digits,
                "values": xs,
                "scale": [sc.unit, num(sc.factor), sc.decimals],
                "texts": [sc.text(x) for x in xs],
                "alone": [scale(unit, [x], digits).quantity(x) for x in xs],
            }
        )
    return text(out)


def files():
    return {OUT: build(), SCALES: scales()}


if __name__ == "__main__":
    for path, written in files().items():
        path.write_text(written)
        print(f"{path}: {path.stat().st_size} bytes")
