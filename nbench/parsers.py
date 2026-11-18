"""Parsers turn one run's output into metrics.

A parser is a function (stdout, stderr, returncode) -> dict of metrics.
The dict holds numbers by key, and may hold "error" (the run failed) and
"context" (strings the program reported about itself, for Variant.verify).
"""

import json
import re
from typing import Any

# Google Benchmark keys that describe the run, not the case.
GBENCH_BOOKKEEPING = {
    "family_index",
    "per_family_instance_index",
    "repetitions",
    "repetition_index",
}
TIME_UNITS = {"ns": 1, "us": 1e3, "ms": 1e6, "s": 1e9}


def last_line(text, limit=120):
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return lines[-1][:limit] if lines else ""


def failure(stderr, returncode, default="failed"):
    detail = last_line(stderr)
    if returncode:
        return f"exit {returncode}" + (f": {detail}" if detail else "")
    return detail or default


def values_of(record):
    """A result line's values; rss_kb and peak_rss_kb become MB."""
    metrics = {}
    for key, value in record.get("values", {}).items():
        if key in ("rss_kb", "peak_rss_kb"):
            metrics[key[:-3] + "_mb"] = value / 1024
        else:
            metrics[key] = value
    return metrics


def native(stdout, stderr, returncode):
    """The nbench protocol (bench.hpp): JSON lines on stdout.

    {"context": KEY, "value": TEXT}
    {"case": NAME, "threads": N, "iterations": N, "operations": N, "ns": N,
     "per_op": {KEY: TOTAL}, "values": {KEY: VALUE}}
    {"case": NAME/SUB, "parent": NAME, "values": {KEY: VALUE}}
    {"case": NAME, "error": TEXT}

    Totals in per_op are divided by operations; values are kept as they
    are, but rss_kb and peak_rss_kb become rss_mb and peak_rss_mb. A line
    with a parent is a sub-case of the run, a case of its own in results.
    A program that ran several repetitions (--repetitions) prints a result
    line of each, with "repetition": the metrics of the first, with those
    of the others under "repeated"."""
    context: dict[str, str] = {}
    results: list[dict[str, Any]] = []
    subcases: dict[str, Any] = {}
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "context" in record:
            context[str(record["context"])] = str(record.get("value", ""))
        elif "case" in record and "parent" in record:
            subcases[str(record["case"])] = values_of(record)
        elif "case" in record and (not results or "repetition" in record):
            results.append(record)
    if not results:
        return {"error": failure(stderr, returncode, "no result"), "context": context}
    for result in results:
        if "error" in result:
            return {"error": str(result["error"]), "context": context}
    if returncode != 0:
        return {"error": failure(stderr, returncode), "context": context}
    runs = [result_metrics(result) for result in results]
    metrics = runs[0]
    metrics["context"] = context
    if subcases:
        metrics["subcases"] = subcases
    if len(runs) > 1:
        metrics["repeated"] = runs[1:]
    return metrics


def result_metrics(result):
    """The metrics of one result line of the nbench protocol."""
    operations = result.get("operations") or result.get("iterations") or 1
    metrics = {
        "ns_per_op": result.get("ns", 0) / operations,
        "iterations": result.get("iterations", 0),
        "operations": operations,
        "threads": result.get("threads", 1),
    }
    for key, total in result.get("per_op", {}).items():
        metrics[key] = total / operations
    metrics.update(values_of(result))
    if "cpu_ns" in metrics and metrics["ns_per_op"] > 0:
        # the share of the harness threads' wall time they were not running
        # (descheduled, or waiting on threads of the case's own)
        busy = metrics["cpu_ns"] / (metrics["ns_per_op"] * metrics["threads"])
        metrics["off_cpu"] = max(0.0, 1.0 - busy)
    return metrics


def gbench(stdout, stderr, returncode):
    """Google Benchmark's --benchmark_format=json for one case. Time per
    operation comes from items_per_second when the case sets it, else from
    real time per iteration; counters are kept as Google Benchmark reports
    them."""
    try:
        report = json.loads(stdout)
    except json.JSONDecodeError:
        return {"error": failure(stderr, returncode, "unreadable output")}
    context = {
        k: str(v) for k, v in report.get("context", {}).items() if isinstance(v, str)
    }
    if returncode != 0:
        return {"error": failure(stderr, returncode), "context": context}
    entries = [
        b for b in report.get("benchmarks", []) if b.get("run_type") != "aggregate"
    ]
    if not entries:
        return {"error": "no result", "context": context}
    entry = entries[0]
    if entry.get("error_occurred"):
        return {"error": entry.get("error_message", "error"), "context": context}
    metrics: dict[str, Any] = {
        k: v
        for k, v in entry.items()
        if isinstance(v, (int, float))
        and not isinstance(v, bool)
        and k not in GBENCH_BOOKKEEPING
    }
    if metrics.get("items_per_second"):
        metrics["ns_per_op"] = 1e9 / metrics["items_per_second"]
    elif "real_time" in metrics:
        metrics["ns_per_op"] = metrics["real_time"] * TIME_UNITS.get(
            entry.get("time_unit"), 1
        )
    metrics["context"] = context
    return metrics


def regex(pattern, keys=None, stream="stdout", scale=None):
    """A parser that searches the output for pattern and takes its groups as
    metrics: by keys in order, or by the pattern's named groups. scale
    multiplies a key ({"rss_kb": 1/1024}); a group that did not take part is
    left out. stream is stdout, stderr or both."""
    compiled = re.compile(pattern, re.M)
    scale = scale or {}

    def parse(stdout, stderr, returncode):
        text = {"stdout": stdout, "stderr": stderr, "both": stdout + "\n" + stderr}[
            stream
        ]
        found = compiled.search(text)
        if returncode != 0 or not found:
            return {"error": failure(stderr, returncode, "no match")}
        pairs = (
            zip(keys, found.groups(), strict=False)
            if keys
            else found.groupdict().items()
        )
        return {k: float(v) * scale.get(k, 1) for k, v in pairs if v is not None}

    return parse


def combine(parsers):
    """One parser of several: their metrics merged, the first error kept."""
    parsers = [p for p in parsers if p]

    def parse(stdout, stderr, returncode):
        merged, context, subcases = {}, {}, {}
        for parser in parsers:
            found = parser(stdout, stderr, returncode)
            context.update(found.pop("context", {}))
            subcases.update(found.pop("subcases", {}))
            if "error" in found:
                found["context"] = context
                return found
            merged.update(found)
        if subcases:
            merged["subcases"] = subcases
        if context:
            merged["context"] = context
        return merged

    return parse
