"""The explorer's data: model.History packed as the page reads it
(web/src/data/schema.ts is the same contract, web/src/data/model.ts the
same model).

A suite's metric is a column of numbers, one per case and entry of the
suite, NaN where there is none; its repetitions are offsets into one
column of every repetition. Each entry names its reference. Gaps of each
run come from analysis.gaps, as report.md's do.

The packed form is one buffer, gzip-compressed and base64-encoded:

    u32 (little-endian)  length of the header
    header               JSON: the dataset, columns as {"blob": i}
    padding              to 8 bytes
    blobs                each a typed array, 8-byte aligned; header.blobs
                         gives each one's offset, length and type
"""

import base64
import gzip
import json
import math
import struct
from array import array

from .. import analysis

# the version of the packed data (web/src/data/schema.ts SCHEMA): fields
# added keep it, a change of shape raises it (README, Versions)
SCHEMA = 2


class Blobs:
    """Typed arrays to append to the packed buffer."""

    def __init__(self):
        self.items = []

    def add(self, kind, values):
        self.items.append(array(kind, values))
        return {"blob": len(self.items) - 1}

    def pack(self, header):
        layout, offset = [], 0
        for item in self.items:
            raw = item.tobytes()
            layout.append(
                {
                    "offset": offset,
                    "length": len(item),
                    "type": {"d": "f64", "i": "i32"}[item.typecode],
                }
            )
            offset += len(raw) + (-len(raw)) % 8
        header = finite(dict(header, blobs=layout))
        text = json.dumps(header, separators=(",", ":"), allow_nan=False).encode()
        out = bytearray(struct.pack("<I", len(text)) + text)
        out += b"\0" * ((-len(out)) % 8)
        for item in self.items:
            raw = item.tobytes()
            out += raw + b"\0" * ((-len(raw)) % 8)
        return base64.b64encode(gzip.compress(bytes(out), 9, mtime=0)).decode()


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
    runs = [run.describe(href(run.directory)) for run in h.runs]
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
        columns = sorted(s.entries)
        position = {e: i for i, e in enumerate(columns)}
        width, size = len(columns), len(s.cases) * len(columns)
        errors = [
            [c, position[e], s.error(c, e)]
            for (c, e) in s.cells
            if s.error(c, e) is not None
        ]
        # one pass over the cells, each value into its key's column
        wanted = set(s.keys)
        columns_of = {key: [math.nan] * size for key in s.keys}
        for (c, e), result in s.cells.items():
            if "error" in result:
                continue
            at = c * width + position[e]
            for key, value in result.items():
                if key in wanted:
                    columns_of[key][at] = number(value)
        values = {key: blobs.add("d", columns_of[key]) for key in s.keys}
        rep_keys = list(
            dict.fromkeys(
                k for result in s.cells.values() for k in result.get("reps", {})
            )
        )
        reps = {}
        for key in rep_keys:
            offsets, data = [0], []
            for cell in range(size):
                c, at = divmod(cell, width)
                data += [number(v) for v in s.reps(c, key, columns[at]) or []]
                offsets.append(len(data))
            reps[key] = {
                "offsets": blobs.add("i", offsets),
                "values": blobs.add("d", data),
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
                "entries": columns,
                "metrics": s.definitions,
                "keys": s.keys,
                "values": values,
                "reps": reps,
                "errors": errors,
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
    """The dataset of a packed string, columns as lists (for tests and for
    looking into a page's data)."""
    raw = gzip.decompress(base64.b64decode(packed))
    (length,) = struct.unpack_from("<I", raw)
    header = json.loads(raw[4 : 4 + length])
    base = 4 + length + (-(4 + length)) % 8
    arrays = []
    for blob in header.pop("blobs"):
        kind = {"f64": "d", "i32": "i"}[blob["type"]]
        item = array(kind)
        size = item.itemsize * blob["length"]
        item.frombytes(raw[base + blob["offset"] : base + blob["offset"] + size])
        arrays.append(item.tolist())

    def resolve(x):
        return arrays[x["blob"]] if isinstance(x, dict) and "blob" in x else x

    for suite in header["suites"]:
        suite["values"] = {k: resolve(v) for k, v in suite["values"].items()}
        suite["reps"] = {
            k: {"offsets": resolve(v["offsets"]), "values": resolve(v["values"])}
            for k, v in suite["reps"].items()
        }
    return header
