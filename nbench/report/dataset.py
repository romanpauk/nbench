"""The explorer's data: one run or every run of a reports directory, as the
page reads it (web/src/data/schema.ts is the same contract).

Every result is an entry: a variant in a run, with dimensions (the run's
machine, branch, commit and tags; the variant's name, matrix cell and own
dims). A suite's metric is a column of numbers, one per case and entry of
the suite, NaN where there is none; its repetitions are offsets into one
column of every repetition. Gaps of each run come from the same code as
report.md, so the two reports agree.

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
import re
import struct
from array import array

from .markdown import Reading

SCHEMA = 2
STATISTICS = re.compile(r"_(median|worst)$")
RUN_DIMS = ["machine", "branch", "commit"]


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
            layout.append({"offset": offset, "length": len(item),
                           "type": {"d": "f64", "i": "i32"}[item.typecode]})
            offset += len(raw) + (-len(raw)) % 8
        header = finite(dict(header, blobs=layout))
        text = json.dumps(header, separators=(",", ":"),
                          allow_nan=False).encode()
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
    if float(value).is_integer() and abs(value) < 2 ** 53:
        return float(value)  # counts and sizes stay exact
    return float(f"{value:.6g}")


def run_entry(directory, document, href):
    meta = document["meta"]
    label = meta.get("date", "")
    if meta.get("commit"):
        label += f" {meta['commit']}{'+' if meta.get('dirty') else ''}"
    return {
        "id": meta.get("id") or directory.name, "label": label,
        "date": meta.get("date", ""), "commit": meta.get("commit", ""),
        "dirty": meta.get("dirty", False), "branch": meta.get("branch", ""),
        "machine": meta.get("machine") or meta.get("cpu", ""),
        "cpu": meta.get("cpu", ""), "kernel": meta.get("kernel", ""),
        "cpus": meta.get("cpus", ""), "quick": meta.get("quick", False),
        "filter": meta.get("filter", ""), "tags": meta.get("tags", {}),
        "reference": meta.get("reference", ""),
        "threshold": meta.get("threshold", 0.03),
        "repetitions": meta.get("repetitions"),
        "min_time": meta.get("min_time"), "serial": meta.get("serial", False),
        "href": href,
        "variants": {n: {"artifact": v.get("artifact", ""),
                         "sha256": v.get("sha256", "")[:12],
                         "package": v.get("package", ""),
                         "values": v.get("values", {})}
                     for n, v in meta.get("variants", {}).items()},
        "order": meta.get("variant_order", list(meta.get("variants", {}))),
    }


def build(found, project="", back="", href=lambda directory: ""):
    """The dataset of (directory, document) pairs, oldest first, packed.
    href(directory) is where a run's directory is from the page."""
    blobs = Blobs()
    runs, entries, metrics, gaps = [], [], {}, []
    disagreements, skipped = [], []
    suites, order = {}, []
    for run_index, (directory, document) in enumerate(found):
        run = run_entry(directory, document, href(directory))
        runs.append(run)
        metrics.update(document.get("metrics", {}))
        meta = document["meta"]
        index = {}
        for name in run["order"]:
            info = meta["variants"].get(name, {})
            dims = {"machine": run["machine"], "branch": run["branch"],
                    "commit": run["commit"] + ("+" if run["dirty"] else ""),
                    **{k: str(v) for k, v in run["tags"].items()},
                    "variant": info.get("base", name),
                    **{k: str(v) for k, v in info.get("cell", {}).items()},
                    **{k: str(v) for k, v in info.get("dims", {}).items()}}
            index[name] = len(entries)
            entries.append({"run": run_index, "name": name, "dims": dims})
        disagreements += [{"run": run_index, **d}
                          for d in document.get("disagreements", [])]
        skipped += [{"run": run_index, **k} for k in document.get("skipped", [])]
        reading = Reading(document)
        for suite in document["suites"]:
            for ratio, case, ref, who, ours, theirs, reasons in \
                    reading.gaps(suite):
                if ref in index and who in index:
                    gaps.append({"run": run_index, "suite": suite["name"],
                                 "case": case, "ratio": ratio,
                                 "ref": index[ref], "who": index[who],
                                 "ours": ours[suite["primary"]],
                                 "theirs": theirs[suite["primary"]],
                                 "reasons": reasons})
            name = suite["name"]
            if name not in suites:
                order.append(name)
                suites[name] = {"name": name, "cases": [], "case_index": {},
                                "groups": {}, "threads": {}, "params": {},
                                "metrics": {}, "results": {}}
            entry = suites[name]
            for field in ("title", "description", "primary", "kind"):
                entry[field] = suite.get(field)
            entry["metrics"].update(suite.get("metrics", {}))
            for case, by_variant in suite["cases"].items():
                if case not in entry["case_index"]:
                    entry["case_index"][case] = len(entry["cases"])
                    entry["cases"].append(case)
                entry["groups"][case] = suite.get("groups", {}).get(case, "")
                entry["threads"][case] = suite.get("threads", {}).get(case, 1)
                entry["params"][case] = suite.get("params", {}).get(case, {})
                for variant, result in by_variant.items():
                    if variant in index:
                        entry["results"][(case, index[variant])] = result
    out_suites = []
    for name in order:
        s = suites[name]
        columns = sorted({e for _, e in s["results"]})
        position = {e: i for i, e in enumerate(columns)}
        width = len(columns)
        keys, rep_keys, errors = [], [], []
        for (case, e), result in s["results"].items():
            if "error" in result:
                errors.append([s["case_index"][case], position[e],
                               str(result["error"])])
                continue
            for key in result:
                if (key not in ("reps", "error") and
                        not STATISTICS.search(key) and key not in keys):
                    keys.append(key)
            for key in result.get("reps", {}):
                if key not in rep_keys:
                    rep_keys.append(key)
        size = len(s["cases"]) * width
        values = {}
        for key in keys:
            column = [math.nan] * size
            for (case, e), result in s["results"].items():
                if key in result:
                    column[s["case_index"][case] * width + position[e]] = \
                        number(result[key])
            values[key] = blobs.add("d", column)
        reps = {}
        for key in rep_keys:
            offsets, data = [0], []
            for cell in range(size):
                case, column_at = divmod(cell, width)
                result = s["results"].get((s["cases"][case], columns[column_at]))
                data += [number(v) for v in
                         (result or {}).get("reps", {}).get(key, [])]
                offsets.append(len(data))
            reps[key] = {"offsets": blobs.add("i", offsets),
                         "values": blobs.add("d", data)}
        out_suites.append({
            "name": name, "title": s["title"], "description": s["description"],
            "kind": s["kind"], "primary": s["primary"], "cases": s["cases"],
            "groups": [s["groups"][c] for c in s["cases"]],
            "threads": [s["threads"][c] for c in s["cases"]],
            "params": [s["params"][c] for c in s["cases"]],
            "entries": columns, "metrics": s["metrics"], "keys": keys,
            "values": values, "reps": reps, "errors": errors})
    names = []
    for e in entries:
        for k in e["dims"]:
            if k not in names:
                names.append(k)
    names.sort(key=lambda k: (k in RUN_DIMS, RUN_DIMS.index(k)
                              if k in RUN_DIMS else 0))
    tags = {k for run in runs for k in run["tags"]}
    header = {"schema": SCHEMA, "project": project, "back": back,
              "runs": runs, "entries": entries, "dims": names,
              "run_dims": [d for d in names if d in RUN_DIMS or d in tags],
              "metrics": metrics, "suites": out_suites, "gaps": gaps,
              "disagreements": disagreements, "skipped": skipped}
    return blobs.pack(header)


def unpack(packed):
    """The dataset of a packed string, columns as lists (for tests and for
    looking into a page's data)."""
    raw = gzip.decompress(base64.b64decode(packed))
    (length,) = struct.unpack_from("<I", raw)
    header = json.loads(raw[4:4 + length])
    base = 4 + length + (-(4 + length)) % 8
    arrays = []
    for blob in header.pop("blobs"):
        kind = {"f64": "d", "i32": "i"}[blob["type"]]
        item = array(kind)
        size = item.itemsize * blob["length"]
        item.frombytes(raw[base + blob["offset"]:base + blob["offset"] + size])
        arrays.append(item.tolist())

    def resolve(x):
        return arrays[x["blob"]] if isinstance(x, dict) and "blob" in x else x
    for suite in header["suites"]:
        suite["values"] = {k: resolve(v) for k, v in suite["values"].items()}
        suite["reps"] = {k: {"offsets": resolve(v["offsets"]),
                             "values": resolve(v["values"])}
                         for k, v in suite["reps"].items()}
    return header
