"""history.html: every run under a reports directory on one page, a metric
of each case over the runs.

Times from different sessions compare only as well as the host holds still;
counts and sizes compare exactly, and a value relative to the reference
variant of the same run cancels most of the host's drift."""

import json
import math
import re
from importlib import resources
from pathlib import Path

STATISTICS = re.compile(r"_(median|worst|spread|noise)$")


def runs(directory):
    """(directory, document) of every report under directory, oldest first,
    each once (latest is a link to one of them)."""
    found, seen = [], set()
    for results in Path(directory).glob("*/results.json"):
        if results.parent.is_symlink():
            continue  # latest: the run is listed under its own name
        real = results.resolve()
        if real in seen:
            continue
        seen.add(real)
        try:
            document = json.loads(results.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if document.get("schema") == 1:
            found.append((results.parent, document))
    found.sort(key=lambda r: (r[1]["meta"].get("stamp")
                              or r[1]["meta"].get("date", ""), r[0].name))
    return found


def rounded(value):
    """Four significant digits: the page needs no more, and the file stays
    small."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    if value == 0 or not math.isfinite(value):
        return 0 if value == 0 else None
    return float(f"{value:.4g}")


def collect(found):
    """The page's data: the runs, the metric definitions, and per suite
    the series of every case, variant and metric, one value per run (None
    where that run has none)."""
    count = len(found)
    metrics, suites, order = {}, {}, []
    listed = []
    for index, (directory, document) in enumerate(found):
        meta = document["meta"]
        metrics.update(document.get("metrics", {}))
        listed.append({
            "id": directory.name, "date": meta.get("date", ""),
            "commit": meta.get("commit", ""), "dirty": meta.get("dirty", False),
            "quick": meta.get("quick", False), "filter": meta.get("filter", ""),
            "cpu": meta.get("cpu", ""), "kernel": meta.get("kernel", ""),
            "reference": meta.get("reference", ""),
            "variants": {n: {"commit": v.get("values", {}).get("commit", ""),
                             "artifact": v.get("artifact", ""),
                             "sha256": v.get("sha256", "")[:12]}
                         for n, v in meta.get("variants", {}).items()},
            "href": f"{directory.name}/report.html"})
        for suite in document["suites"]:
            name = suite["name"]
            if name not in suites:
                order.append(name)
                suites[name] = {"name": name, "title": suite["title"],
                                "primary": suite["primary"], "cases": [],
                                "variants": [], "keys": [], "data": {}}
            entry = suites[name]
            entry["title"], entry["primary"] = suite["title"], suite["primary"]
            for case, by_variant in suite["cases"].items():
                if case not in entry["data"]:
                    entry["cases"].append(case)
                    entry["data"][case] = {}
                for variant, result in by_variant.items():
                    if variant not in entry["variants"]:
                        entry["variants"].append(variant)
                    series = entry["data"][case].setdefault(variant, {})
                    for key, value in result.items():
                        if (key == "error" or STATISTICS.search(key) or
                                metrics.get(key, {}).get("section") == "run"):
                            continue
                        if key not in series:
                            series[key] = [None] * count
                            if key not in entry["keys"]:
                                entry["keys"].append(key)
                        series[key][index] = rounded(value)
    return {"runs": listed, "metrics": metrics,
            "suites": [suites[n] for n in order]}


def html(data, project):
    page = resources.files(__package__).joinpath("history.html").read_text()
    data = dict(data, project=project)
    text = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    title = f"{project} history".strip().replace("<", "&lt;")
    return page.replace("__TITLE__", title).replace("__DATA__", text)


def write(directory, project="", limit=None):
    """history.html in directory from its reports (the last `limit` runs);
    None when there are none."""
    found = runs(directory)
    if limit:
        found = found[-limit:]
    if not found:
        return None
    project = project or found[-1][1]["meta"].get("project", "")
    out = Path(directory) / "history.html"
    out.write_text(html(collect(found), project))
    return out
