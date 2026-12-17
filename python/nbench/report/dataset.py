#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""The explorer's data: model.History packed as the page reads it
(explorer/src/data/schema.ts is the same contract, explorer/src/data/model.ts the
same model).

A suite's results are as model.Suite holds them: each entry's cells (a
case under the entry) consecutive and by case, `frames` the offsets of
each entry's cells, `cell_case` each cell's case; each metric the cells
that have it (none listed when every cell does) and their values; its
repetitions likewise, with offsets into one array of every repetition.
Each entry names its reference. Gaps of each run come from analysis.gaps,
as report.md's do.

The packed form is one buffer, gzip-compressed and base64-encoded:

    u32 (little-endian)  length of the header
    header               JSON: the dataset, columns as {"blob": i}
    padding              to 8 bytes
    blobs                each a typed array, 8-byte aligned; header.blobs
                         gives each one's offset, length and type: f64,
                         i32, or i32d (integers kept as the differences
                         between them, to be added up)
"""

import base64
import gzip
import itertools
import json
import math
import struct
import zlib
from array import array

from .. import analysis

# the version of the packed data (explorer/src/data/schema.ts SCHEMA): fields
# added keep it, a change of shape raises it (docs/internals.md, Versions)
SCHEMA = 3


class Blobs:
    """Typed arrays to append to the packed buffer."""

    def __init__(self):
        self.items = []

    def add(self, kind, values):
        """A blob: "d" numbers, "i" integers, or "di" integers that mostly
        rise by little (cells, offsets), kept as their differences, which
        compress to almost nothing (i32d; the reader adds them up)."""
        if kind == "di":
            ints = array("i", values)
            item = array("i", [b - a for a, b in zip([0, *ints], ints, strict=False)])
            self.items.append(("i32d", item))
        else:
            item = array(kind, values)
            self.items.append(({"d": "f64", "i": "i32"}[kind], item))
        return {"blob": len(self.items) - 1}

    def pack(self, header):
        layout, offset = [], 0
        for kind, item in self.items:
            size = len(item) * item.itemsize
            layout.append({"offset": offset, "length": len(item), "type": kind})
            offset += size + (-size) % 8
        header = finite(dict(header, blobs=layout))
        text = json.dumps(header, separators=(",", ":"), allow_nan=False).encode()
        # compressed as it is written: the buffer whole is never in memory
        gz = zlib.compressobj(9, zlib.DEFLATED, 31)  # gzip, its time 0
        start = struct.pack("<I", len(text)) + text
        parts = [gz.compress(start + b"\0" * ((-len(start)) % 8))]
        for _, item in self.items:
            size = len(item) * item.itemsize
            parts.append(gz.compress(memoryview(item).cast("B")))
            parts.append(gz.compress(b"\0" * ((-size) % 8)))
        parts.append(gz.flush())
        return base64.b64encode(b"".join(parts)).decode()


def finite(value):
    """JSON has no NaN or infinity: None in their place (a ratio against 0)."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: finite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [finite(v) for v in value]
    return value


def number(value):
    """A value as the page stores it: four significant digits are all it
    shows, and they compress well; NaN for none."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return math.nan
    if value == 0 or not math.isfinite(value):
        return float(value) if math.isfinite(value) else math.nan
    if float(value).is_integer() and abs(value) < 2**53:
        return float(value)  # counts and sizes stay exact
    return float(f"{value:.6g}")


def build(history, project="", back="", href=lambda _: ""):
    """The dataset of a model.History, packed. href(directory) is where a
    run's directory is from the page."""
    from .markdown import fmt

    blobs = Blobs()
    h = history
    runs = [
        run.describe(href(run.directory), h.commit_url(run.index)) for run in h.runs
    ]
    entries = [
        {"run": e.run, "name": e.name, "dims": e.dims, "ref": e.reference}
        for e in h.entries
    ]
    gaps = []
    for run in h.runs:
        for g in analysis.gaps(h, run.index):
            gaps.append(
                {
                    "run": run.index,
                    "suite": g.suite.name,
                    "case": g.suite.cases[g.case],
                    "ratio": g.ratio,
                    "ref": g.ref,
                    "who": g.who,
                    "ours": g.ours,
                    "theirs": g.theirs,
                    "reasons": [f"{k} {fmt(a)} vs {fmt(b)}" for k, a, b in g.counters],
                }
            )
    out_suites = []
    for s in h.suites:
        # its frames (each entry's cells, consecutive) and sparse columns,
        # as model.Suite holds them
        offsets = [s.frames[e][0] for e in s.entries] + [len(s.cell_case)]
        # a column every cell has needs no list of its cells
        values = {
            key: {
                "values": blobs.add("d", map(number, s.columns[key].values)),
                **(
                    {}
                    if len(s.columns[key].cells) == len(s.cell_case)
                    else {"cells": blobs.add("di", s.columns[key].cells)}
                ),
            }
            for key in s.keys
        }
        reps = {
            key: {
                "cells": blobs.add("di", r.cells),
                "offsets": blobs.add("di", r.offsets),
                "values": blobs.add("d", map(number, r.values)),
            }
            for key, r in s.repetitions.items()
        }
        out_suites.append(
            {
                "name": s.name,
                "title": s.title,
                "description": s.description,
                "kind": s.kind,
                "primary": s.primary,
                "cases": s.cases,
                "groups": s.groups,
                "threads": s.threads,
                "params": s.params,
                "entries": s.entries,
                "frames": blobs.add("di", offsets),
                "cell_case": blobs.add("di", s.cell_case),
                "metrics": s.definitions,
                "keys": s.keys,
                "values": values,
                "reps": reps,
                "errors": [[cell, message] for cell, message in s.errors.items()],
            }
        )
    header = {
        "schema": SCHEMA,
        "project": project,
        "back": back,
        "runs": runs,
        "entries": entries,
        "dims": h.dims,
        "run_dims": h.run_dims,
        "metrics": h.metrics,
        "suites": out_suites,
        "gaps": gaps,
        "disagreements": h.disagreements,
        "skipped": h.skipped,
    }
    return blobs.pack(header)


def unpack(packed):
    """The dataset of a packed string, blobs as lists (for tests and for
    looking into a page's data)."""
    raw = gzip.decompress(base64.b64decode(packed))
    (length,) = struct.unpack_from("<I", raw)
    header = json.loads(raw[4 : 4 + length])
    base = 4 + length + (-(4 + length)) % 8
    arrays = []
    for blob in header.pop("blobs"):
        item = array("d" if blob["type"] == "f64" else "i")
        size = item.itemsize * blob["length"]
        item.frombytes(raw[base + blob["offset"] : base + blob["offset"] + size])
        values = item.tolist()
        if blob["type"] == "i32d":  # differences, added up
            values = list(itertools.accumulate(values))
        arrays.append(values)

    def resolve(x):
        if isinstance(x, dict):
            if set(x) == {"blob"}:
                return arrays[x["blob"]]
            return {k: resolve(v) for k, v in x.items()}
        if isinstance(x, list):
            return [resolve(v) for v in x]
        return x

    return resolve(header)
