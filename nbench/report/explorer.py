"""The explorer: one page of one run or of every run in a reports directory.

Every result is an entry: a variant in a run, with dimensions. The run's
are machine, branch, commit and its tags; the variant's are its name
(variant), its matrix cell and its own dims. The page compares any
dimension with the others held to the same values, trends a metric over the
runs, and shows a run as the report did.

Times from different sessions compare only as well as the host holds still,
and from different machines not at all; counts and sizes compare exactly,
and a value relative to the reference of its own run cancels most of the
drift."""

import base64
import gzip
import json
import math
import re
import shutil
from importlib import resources
from pathlib import Path

# Aggregate statistics the page needs: the primary metric's noise and
# spread; the others are left out.
STATISTICS = re.compile(r"_(median|worst)$")
RUN_DIMS = ["machine", "branch", "commit"]


def runs(directory):
    """(directory, document) of every run under a reports directory, oldest
    first; latest, a link to one of them, is skipped."""
    found, seen = [], set()
    for results in Path(directory).glob("*/results.json"):
        if results.parent.is_symlink():
            continue
        document = load(results)
        if document is None:
            continue
        key = document["meta"].get("id") or str(results.resolve())
        if key in seen:
            continue
        seen.add(key)
        found.append((results.parent, document))
    found.sort(key=lambda r: (r[1]["meta"].get("stamp")
                              or r[1]["meta"].get("date", ""), r[0].name))
    return found


def load(path):
    try:
        document = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return document if document.get("schema") == 1 else None


def rounded(value):
    """Four significant digits: the page needs no more, and stays small."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    if value == 0:
        return 0
    if not math.isfinite(value):
        return None
    return float(f"{value:.4g}")


def run_entry(directory, document, base):
    meta = document["meta"]
    label = meta.get("date", "")
    if meta.get("commit"):
        label += f" {meta['commit']}{'+' if meta.get('dirty') else ''}"
    href = f"{base}{directory.name}/" if base is not None else ""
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
        "repetitions": meta.get("repetitions"), "min_time": meta.get("min_time"),
        "serial": meta.get("serial", False), "project": meta.get("project", ""),
        "href": href,
        "variants": {n: {"artifact": v.get("artifact", ""),
                         "sha256": v.get("sha256", "")[:12],
                         "package": v.get("package", ""),
                         "values": v.get("values", {})}
                     for n, v in meta.get("variants", {}).items()},
        "order": meta.get("variant_order", list(meta.get("variants", {}))),
    }


def collect(found, base=""):
    """The page's data from (directory, document) pairs. base is the path
    from the page to the run directories ("" beside them, "../" from one of
    them, None for no links)."""
    runs_out, entries, metrics = [], [], {}
    suites, order = {}, []
    disagreements, skipped = [], []
    for run_index, (directory, document) in enumerate(found):
        run = run_entry(directory, document, base)
        runs_out.append(run)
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
        for d in document.get("disagreements", []):
            disagreements.append({"run": run_index, **d})
        for k in document.get("skipped", []):
            skipped.append({"run": run_index, **k})
        for suite in document["suites"]:
            name = suite["name"]
            if name not in suites:
                order.append(name)
                suites[name] = {"name": name, "cases": [], "keys": [],
                                "groups": {}, "threads": {}, "params": {},
                                "metrics": {}, "data": {}, "errors": {},
                                "reps": {}}
            entry = suites[name]
            for field in ("title", "description", "primary", "kind"):
                entry[field] = suite.get(field)
            entry["metrics"].update(suite.get("metrics", {}))
            entry["params"].update(suite.get("params", {}))
            for case, by_variant in suite["cases"].items():
                if case not in entry["data"]:
                    entry["cases"].append(case)
                    entry["data"][case] = {}
                entry["groups"][case] = suite.get("groups", {}).get(case, "")
                entry["threads"][case] = suite.get("threads", {}).get(case, 1)
                for variant, result in by_variant.items():
                    e = index.get(variant)
                    if e is None:
                        continue
                    if "error" in result:
                        entry["errors"].setdefault(case, {})[e] = \
                            str(result["error"])
                        continue
                    for key, values in result.get("reps", {}).items():
                        entry["reps"].setdefault(case, {}).setdefault(
                            key, {})[e] = [rounded(v) for v in values]
                    for key, value in result.items():
                        if key == "reps" or STATISTICS.search(key):
                            continue
                        if key not in entry["keys"]:
                            entry["keys"].append(key)
                        entry["data"][case].setdefault(key, {})[e] = \
                            rounded(value)
    # dimensions in a useful order: what varies inside runs first
    names = []
    for e in entries:
        for k in e["dims"]:
            if k not in names:
                names.append(k)
    names.sort(key=lambda k: (k in RUN_DIMS, RUN_DIMS.index(k)
                              if k in RUN_DIMS else 0))
    tags = {k for run in runs_out for k in run["tags"]}
    return {"runs": runs_out, "entries": entries, "dims": names,
            "run_dims": [d for d in names if d in RUN_DIMS or d in tags],
            "metrics": metrics, "suites": [suites[n] for n in order],
            "disagreements": disagreements, "skipped": skipped}


def html(data, project, back=""):
    """The page with the data in it, gzip-compressed: the browser unpacks it
    (DecompressionStream). back links a run's page to the directory's."""
    page = resources.files(__package__).joinpath("explorer.html").read_text()
    data = dict(data, project=project, back=back)
    packed = base64.b64encode(gzip.compress(
        json.dumps(data, separators=(",", ":")).encode(), 9, mtime=0)).decode()
    title = f"{project} bench".strip().replace("<", "&lt;")
    return page.replace("__TITLE__", title).replace("__DATA__", packed)


def write_run(out, document):
    """report.html of one run, linking to the reports directory's page when
    it is one of its runs."""
    out = Path(out)
    back = "../explorer.html" if document["meta"].get("explorer") else ""
    data = collect([(out, document)], base=None)
    data["runs"][0]["href"] = "./"  # its raw output is beside the page
    path = out / "report.html"
    path.write_text(html(data, document["meta"].get("project", ""), back))
    return path


def import_runs(paths, directory):
    """Copies runs into a reports directory: a run's directory or its
    results.json, or a reports directory of runs (another machine's, a CI
    artifact's). A run already there (by its id) is left out. Returns the
    directories made."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    have = {d["meta"].get("id") or p.name for p, d in runs(directory)}
    made = []
    for path in map(Path, paths):
        if path.is_file():
            sources = [path.parent]
        elif (path / "results.json").exists():
            sources = [path]
        else:
            sources = [p for p, _ in runs(path)]
        for source in sources:
            document = load(source / "results.json")
            if document is None:
                continue
            key = document["meta"].get("id") or source.name
            if key in have:
                continue
            target = directory / source.name
            if target.exists():
                target = directory / (f"{source.name}-"
                                      f"{document['meta'].get('machine', 'imported')}")
            n = 2
            while target.exists():
                target = directory / f"{source.name}-{n}"
                n += 1
            shutil.copytree(source, target, symlinks=True)
            have.add(key)
            made.append(target)
    return made


def write_directory(directory, project="", limit=None):
    """explorer.html of every run in a reports directory (the last `limit`);
    None when it has none."""
    found = runs(directory)
    if limit:
        found = found[-limit:]
    if not found:
        return None
    project = project or found[-1][1]["meta"].get("project", "")
    out = Path(directory) / "explorer.html"
    out.write_text(html(collect(found, base=""), project))
    return out
