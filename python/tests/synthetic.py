#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""A fixture made here: results documents written by hand, packed by
report/dataset.py as nbench packs a page's data, so the format the page's
tests read (explorer/public/fixtures) is the format nbench writes now. The other
fixtures are of projects elsewhere; this one has what they lack:

    a variant that did not run a case another ran (suite t: fast runs
    t/1 only, slow t/4 only), skipped cases, disagreements
    errors, and cases that newly fail between runs
    repetitions (reps) and their spread
    runs of thresholds 0.03, 0, 0.02 and 0.05
    a matrix whose reference is a variant's base name (found in each
    entry's own cell), and an entry with no reference in its cell
    a variant renamed between two runs of a single variant each
    runs that kept iterations between runs and their selection: a case of
    other iterations (not compared per operation), a run of chosen suites
    between two of every suite (the later compared with the earlier), a
    failed gate's run that the run after it is not compared with

    python3 python/tests/synthetic.py    writes explorer/public/fixtures/synthetic.b64
                                         (then python3 python/tests/vectors.py)

python/tests/test_synthetic.py checks that the file is what this writes."""

import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from nbench.model import History  # noqa: E402
from nbench.report import dataset  # noqa: E402

OUT = ROOT / "explorer" / "public" / "fixtures" / "synthetic.b64"


def metric(label, unit, better, section, order, **more):
    return {
        "label": label,
        "unit": unit,
        "better": better,
        "section": section,
        "noise": None,
        "abs_tol": 0.0,
        "min_events": None,
        "per_op": False,
        "explain": None,
        "order": order,
        **more,
    }


METRICS = {
    "ns_per_op": metric("Time", "ns/op", "lower", "time", 0, per_op=True),
    "cycles": metric("Cycles", "/op", "lower", "cpu", 4, per_op=True, explain=2),
    "instructions": metric(
        "Instructions", "/op", "lower", "cpu", 5, per_op=True, explain=2
    ),
    "minor_faults": metric(
        "Page faults",
        "/op",
        "lower",
        "memory",
        12,
        per_op=True,
        min_events=10,
        explain=0.001,
    ),
    "max_rss": metric("Peak memory", "KiB", None, "memory", 13),
    "off_cpu": metric("Off CPU", "share of wall time", "lower", "process", 23),
    "iterations": metric("Iterations", "", None, "run", 32),
    "operations": metric("Operations", "", None, "run", 33),
    "repetitions": metric("Repetitions", "", None, "run", 35),
    "ns_per_op_spread": metric("ns_per_op_spread", "", None, "run", 40),
    "ns_per_op_noise": metric("ns_per_op_noise", "", None, "run", 40),
}
# suite t's own: a rate, with its own noise
RATE = {
    "throughput": metric("Throughput", "M items/s", "higher", "time", 1, noise=0.05)
}


def result(ns, instructions=None, cycles=None, **more):
    """One repetition's result of suite s."""
    out: dict[str, Any] = {"ns_per_op": ns, "operations": 1e6, "repetitions": 1}
    if instructions is not None:
        out["instructions"] = instructions
    if cycles is not None:
        out["cycles"] = cycles
    return {**out, **more}


def reps(times, **more):
    """A result of several repetitions: the best, its spread and noise,
    and every one kept."""
    best = min(times)
    return {
        **result(best, **more),
        "ns_per_op_spread": max(times) / best - 1,
        "ns_per_op_noise": statistics.median(times) / best - 1,
        "repetitions": len(times),
        "reps": {"ns_per_op": list(times)},
    }


def rate(x, **more):
    return {"throughput": x, "repetitions": 1, **more}


def error(message):
    return {"error": message}


def run(i, branch, threshold, reference, variants, s, t=None, cells=None, **more):
    """A run's document: s and t {case: {variant: result}}; cells the
    matrix cell of each variant ({name: {"compiler": ...}})."""
    cells = cells or {}
    suites = [
        {
            "name": "s",
            "title": "Steps",
            "description": "Cases of one operation, timed and counted.",
            "kind": "native",
            "primary": "ns_per_op",
            "cases": s,
            "params": {c: {"size": str(16 << k)} for k, c in enumerate(CASES)},
            "threads": {},
        }
    ]
    if t is not None:
        suites.append(
            {
                "name": "t",
                "title": "Threads",
                "kind": "command",
                "primary": "throughput",
                "metrics": RATE,
                "cases": t,
                "params": {"t/1": {"threads": "1"}, "t/4": {"threads": "4"}},
                "threads": {"t/1": 1, "t/4": 4},
            }
        )
    return {
        "meta": {
            "id": f"r{i}",
            "date": f"2026-03-{i + 1:02} 10:00",
            "commit": f"c{i}{'0' * 6}",
            "branch": branch,
            "machine": "box",
            "cpu": "Example CPU",
            "threshold": threshold,
            "reference": reference,
            "repetitions": 3,
            "variant_order": variants,
            "variants": {
                v: {
                    "base": v.split("[")[0],
                    "cell": cells.get(v, {}),
                    "artifact": f"build/{v}",
                }
                for v in variants
            },
            **more,
        },
        "metrics": METRICS,
        "suites": suites,
    }


CASES = ["a", "b", "c", "d", "zero", "x"]
MAIN = ["ref", "fast", "slow"]
MATRIX = ["this[g++]", "this[clang]", "main[g++]", "main[clang]", "main[icc]"]
COMPILER = {v: {"compiler": v.split("[")[1][:-1]} for v in MATRIX}


def documents():
    """The runs, oldest first: main (r0, r1), a matrix (r2, r3), a
    renamed single variant (r4, r5), main again (r6), runs that kept
    iterations (r7 ... r11, r10 a failed gate's)."""
    r0 = run(
        0,
        "main",
        0.03,
        "ref",
        MAIN,
        {
            "a": {
                "ref": reps([10, 10.2, 10.4], instructions=100, cycles=40),
                "fast": reps([8, 8.1, 8.3], instructions=80, cycles=32),
                "slow": result(12, 120, 48),
            },
            "b": {
                "ref": result(20, 200, 80),
                "fast": result(20.1, 200, 80),
                "slow": result(25, 200, 100),
            },
            "c": {"ref": result(30), "fast": result(29), "slow": result(31)},
            "d": {"ref": result(5), "fast": result(5), "slow": error("signal 11")},
            "zero": {
                "ref": result(1, minor_faults=0, max_rss=2048),
                "fast": result(1, minor_faults=0, max_rss=2048),
            },
            "x": {"ref": result(7), "slow": result(7.5)},
        },
        {
            "t/1": {"ref": rate(100), "fast": rate(120)},
            "t/4": {"ref": rate(300), "slow": rate(280)},
        },
    )
    r0["disagreements"] = [
        {
            "suite": "s",
            "case": "a",
            "key": "checksum",
            "values": {"ref": [1], "slow": [1, 2]},
        }
    ]
    r0["skipped"] = [
        {"suite": "s", "case": "x", "variant": "fast", "reason": "requires avx2"},
        {"suite": "t", "case": "t/4", "variant": "fast", "reason": "needs 4 CPUs"},
        {"suite": "t", "case": "t/1", "variant": "slow", "reason": "threads only"},
    ]
    # threshold 0: any move is past it, but a primary's own noise
    r1 = run(
        1,
        "main",
        0,
        "ref",
        MAIN,
        {
            "a": {
                "ref": reps([10.1, 10.2, 10.3], instructions=101, cycles=40),
                "fast": reps([8, 8.05, 8.1], instructions=80, cycles=32),
                "slow": result(12, 120, 48),
            },
            "b": {
                "ref": result(20, 200, 80),
                "fast": result(20.1, 200, 80),
                "slow": result(26, 200, 104),
            },
            "c": {"ref": result(30), "fast": error("timeout"), "slow": result(31)},
            "d": {"ref": result(5), "fast": result(5), "slow": error("signal 11")},
            "zero": {
                "ref": result(1, minor_faults=5e-5, max_rss=2048),
                "fast": result(1, minor_faults=2e-5, max_rss=4096),
            },
            "x": {"ref": result(7), "slow": result(7.5)},
        },
        {
            "t/1": {"ref": rate(100), "fast": rate(125)},
            "t/4": {"ref": rate(300), "slow": rate(290)},
        },
    )
    r1["skipped"] = r0["skipped"]
    # the reference is a base name: each entry's is in its own cell; icc
    # has none
    r2 = run(
        2,
        "matrix",
        0.03,
        "this",
        MATRIX,
        {
            "a": {
                "this[g++]": result(9, 90, 36),
                "this[clang]": result(9.5, 92, 38),
                "main[g++]": result(10, 100, 40),
                "main[clang]": result(10, 100, 40),
                "main[icc]": result(11, 100, 44),
            },
            "b": {
                "this[g++]": result(19),
                "this[clang]": result(18),
                "main[g++]": result(20),
                "main[clang]": result(20),
                "main[icc]": result(21),
            },
        },
        cells=COMPILER,
    )
    r3 = run(
        3,
        "matrix",
        0.02,
        "this",
        MATRIX,
        {
            "a": {
                "this[g++]": result(8.5, 85, 34),
                "this[clang]": result(9.6, 92, 38.4),
                "main[g++]": result(10.1, 100, 40),
                "main[clang]": result(11, 100, 44),
                "main[icc]": result(11, 100, 44),
            },
            "b": {
                "this[g++]": result(19),
                "this[clang]": result(18),
                "main[g++]": result(20.3),
                "main[clang]": result(20),
                "main[icc]": error("internal compiler error"),
            },
        },
        cells=COMPILER,
    )
    # one variant each, of another name: compared all the same
    r4 = run(
        4,
        "rename",
        0.05,
        "old",
        ["old"],
        {"a": {"old": result(10)}, "b": {"old": result(20)}, "c": {"old": result(30)}},
    )
    r5 = run(
        5,
        "rename",
        0.05,
        "new",
        ["new"],
        {
            "a": {"new": result(12)},
            "b": {"new": result(18)},
            "c": {"new": error("abort")},
        },
    )
    r6 = run(
        6,
        "main",
        0.03,
        "ref",
        MAIN,
        {
            "a": {
                "ref": reps([10, 10.1, 10.2], instructions=100, cycles=40),
                "fast": reps([8, 9.5, 10], instructions=80, cycles=32),
                "slow": result(12, 120, 48),
            },
            "b": {
                "ref": result(20, 200, 80),
                "fast": result(20.1, 200, 80, off_cpu=0.4),
                "slow": result(30, 200, 120),
            },
            "c": {"ref": result(30), "fast": result(33), "slow": result(28)},
            "d": {"ref": result(5), "fast": error("signal 6"), "slow": result(5)},
            "zero": {
                "ref": result(1, minor_faults=5e-5, max_rss=2048),
                "fast": result(1, minor_faults=2e-5, max_rss=4096),
            },
            "x": {"ref": result(7.4), "slow": result(7.5)},
        },
        {
            "t/1": {"ref": rate(100), "fast": rate(130)},
            "t/4": {"ref": rate(300), "fast": rate(350), "slow": rate(280)},
        },
    )
    r6["skipped"] = r0["skipped"][:1] + r0["skipped"][2:]
    # iterations kept between runs, and what each run was asked to run: r8
    # of suite s only, r9 of every suite again, compared with r7 (on a
    # machine and variant of their own)
    every = {"suites": "", "filter": "", "quick": False, "variants": ["kept"]}
    sizing = {"from": "", "calibrate": False, "limits": {}}

    def kept(i, selection, a, b, t):
        return run(
            i,
            "kept",
            0.03,
            "kept",
            ["kept"],
            {
                "a": {"kept": result(a[0], a[1], iterations=a[2])},
                "b": {"kept": result(b[0], b[1], iterations=b[2])},
            },
            {"t/1": {"kept": rate(t)}},
            selection=selection,
            sizing=sizing,
            # a machine and variant of their own: the comparisons of box's
            # runs stay as they were
            machine="kept",
        )

    r7 = kept(7, every, (10, 100, 1000), (20, 200, 500), 100)
    r8 = kept(8, {**every, "suites": "^s$"}, (14, 130, 400), (20, 220, 500), 100)
    del r8["suites"][1]
    # a: other iterations than r7's, its time and count per operation not
    # compared; b: the same, its count worse
    r9 = kept(9, every, (14, 130, 400), (20, 220, 500), 120)
    # r10, a gate that failed (b far worse), is no run's baseline: r11 is
    # compared with r9
    r10 = kept(10, every, (14, 130, 400), (20, 400, 500), 120)
    r10["meta"]["gate"] = {"fail_on": "regression", "failed": True, "against": "r9"}
    r11 = kept(11, every, (14, 130, 400), (20, 230, 500), 120)
    return [r0, r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11]


def packed():
    return dataset.build(
        History.of((None, d) for d in documents()), "synthetic", href=lambda _: ""
    )


if __name__ == "__main__":
    OUT.write_text(packed())
    print(f"{OUT}: {OUT.stat().st_size} bytes")
