#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""What the tests share: documents made by hand, a project's config
exercising every kind of suite, the data in an explorer page, the Windows
build of the harness's programs."""

import os
import re
import subprocess
from pathlib import Path

from nbench.metrics import Metrics

ROOT = Path(__file__).resolve().parents[2]


def windows_program(name):
    """The Windows build of a harness program (windows/NAME.exe in the build
    directory of NBENCH_EXAMPLE), when this host runs it as it runs its own
    (WSL's interop, or Wine by binfmt): (its path, ""), else (None, why
    not)."""
    example = os.environ.get("NBENCH_EXAMPLE")
    if not example:
        return None, "NBENCH_EXAMPLE not set"
    program = Path(example).parent / "windows" / f"{name}.exe"
    if not program.exists():
        return None, f"no {program} (no MinGW-w64 compiler?)"
    try:
        subprocess.run([program, "--list"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        return None, f"this host does not run Windows programs: {error}"
    return str(program), ""


def packed_data(page):
    """The dataset in an explorer page."""
    from nbench.report import dataset

    found = re.search(r'<script id="nbench-data" type="text/plain">([^<]*)', page)
    assert found is not None
    return dataset.unpack(found.group(1))


def document(variants, cases, reference, metrics=None, cells=None):
    cells = cells or {}
    return {
        "meta": {
            "variant_order": variants,
            "reference": reference,
            "threshold": 0.03,
            "variants": {
                v: {"base": v.split("[")[0], "cell": cells.get(v, {})} for v in variants
            },
        },
        "metrics": metrics
        or Metrics().describe(
            {k for c in cases.values() for r in c.values() for k in r}
        ),
        "suites": [{"name": "s", "primary": "ns_per_op", "cases": cases}],
    }


def two_runs(before, after, **meta):
    """A history of two runs of one suite (cases: {case: {variant:
    result}}), the second on the same machine."""
    from nbench.model import History

    docs = []
    for i, cases in enumerate((before, after)):
        names = list(dict.fromkeys(n for c in cases.values() for n in c))
        doc = document(names, cases, names[0])
        doc["meta"].update(
            {"id": f"r{i}", "machine": "box", "date": f"2026-01-0{i + 1}", **meta}
        )
        docs.append((None, doc))
    return History.of(docs)


CONFIG = """
from nbench import *

def factory(name, value):
    # the example program reports example=minimal; value 9 rejects it
    return Variant(name, env={"SCALE": value}, scale=value,
                   verify=lambda ctx: None if ctx.get("example") == "minimal"
                   and value != "9" else "not ok")

def measure(case, variant):
    return {"object": {"code": len(case) * int(variant.values["scale"])},
            "seconds": 0.5}

def operations(case, variant):
    # one program counts several operations: a case each
    scale = int(variant.values["scale"])
    return {"cases": {f"{case}/register": {"instructions": 10 * scale},
                      f"{case}/resolve": {"instructions": 3 * scale},
                      f"{case}/broken": {"error": "no record"} } }

def phases(case, variant):
    # a phase's name in the key: what the warning is for
    return {f"phase{i}": i for i in range(30 if case == "a" else 1)}

config = Config(
    name="test",
    variant=factory,
    default_variants=lambda run: [("one", "1"), ("two", "2")],
    suites=[
        Command("work", "echo n=$(( {n} * $SCALE )) t={n}; echo extra >&2",
                values={"n": [3, 5]}, case="n{n}",
                parse=regex(r"n=(?P<work>\\d+) t=(?P<n>\\d+)"),
                derive={"per": "work / n"}, agree=["n"], primary="work",
                repetitions=2),
        Command("same", "echo count=$SCALE", values={"k": [1]},
                parse=regex(r"count=(?P<count>\\d+)"), agree=["count"],
                primary="count"),
        Python("compile", ["headers", "runtime/empty"], measure,
               primary="object/code"),
        Python("operations", {"runtime/unique": {"container": "runtime"} },
               operations, primary="instructions",
               params=r"/(?P<operation>[a-z]+)$",
               metrics=[Metric("instructions", "Instructions",
                               "per operation", noise=0)]),
        Python("phases", ["a", "b", "c"], phases),
        NATIVE
    ],
    metrics=[Metric("work", "Work", better="lower", noise=0),
             Metric("object/code", "Code", "B", noise=0)],
    derive=[difference("compile", {{"container": ("runtime/empty",
                                                  "headers")}},
                       ["object/code"], name="costs",
                       params=lambda c: {{"part": c}}),
            steady_state("work", "n3", "n", of={{"work": "work_steady"}})],
    reports="reports", cache="cache",
)
"""
