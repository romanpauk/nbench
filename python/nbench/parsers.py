#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Parsers turn one run's output into metrics.

A parser is a function (stdout, stderr, returncode) -> dict of metrics.
The dict holds numbers by key, and may hold "error" (the run failed),
"context" (strings the program reported about itself, for Variant.verify)
and "warnings" (what the run lacked, which the results warn of).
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
# The version of the nbench protocol (bench.hpp) native reads.
PROTOCOL = 4
REBUILD = f"rebuild it with this nbench's cpp/include/nbench (protocol {PROTOCOL})"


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


NO_VERSION = (
    "the program says no nbench protocol version: built with an older nbench "
    f"header? {REBUILD}"
)


def other_version(version):
    """Why a program that speaks another version of the protocol is not
    read."""
    newer = isinstance(version, int) and version > PROTOCOL
    return (
        f"the program speaks nbench protocol {version}, this nbench reads "
        f"{PROTOCOL}: " + ("update nbench" if newer else REBUILD)
    )


def native(stdout, stderr, returncode):
    """The nbench protocol, whose specification is the comment at the top
    of cpp/include/nbench/bench.hpp: JSON lines on stdout, of version PROTOCOL
    (a program that says another, or none, fails with an error saying so).

    Totals in per_op are divided by operations; values are kept as they
    are, but rss_kb and peak_rss_kb become rss_mb and peak_rss_mb. A line
    with a parent is a sub-case of the run, a case of its own in results,
    under "subcases" of the run of its repetition. A program that ran
    several repetitions (--repetitions) prints a result line of each, with
    "repetition": the metrics of the first, with those of the others under
    "repeated", each with its context and sub-cases. What a result line
    says its counters lacked (uncounted, scaled) is the run's "warnings"."""
    context: dict[str, str] = {}
    results: list[dict[str, Any]] = []
    # sub-cases by the repetition of their run (None: the program ran once)
    subcases: dict[Any, dict[str, Any]] = {}
    version = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "protocol" in record and "case" not in record:
            version = record["protocol"]
            if version != PROTOCOL:
                return {"error": other_version(version), "context": context}
        elif "context" in record:
            context[str(record["context"])] = str(record.get("value", ""))
        elif "case" in record and "parent" in record:
            subcases.setdefault(record.get("repetition"), {})[str(record["case"])] = (
                values_of(record)
            )
        elif "case" in record and (not results or "repetition" in record):
            results.append(record)
    if not results:
        if returncode == 2 and "usage:" in stderr:
            # the harness's answer to an argument it does not take
            said = last_line(stderr.split("usage:")[0])
            return {
                "error": "the program does not take its arguments"
                + (f" ({said})" if said else "")
                + f": built with an older nbench header? {REBUILD}",
                "context": context,
            }
        return {"error": failure(stderr, returncode, "no result"), "context": context}
    if version is None:
        return {"error": NO_VERSION, "context": context}
    for result in results:
        if "error" in result:
            return {"error": str(result["error"]), "context": context}
    if returncode != 0:
        return {"error": failure(stderr, returncode), "context": context}
    runs = []
    for result in results:
        run = result_metrics(result)
        run["context"] = dict(context)
        own = subcases.get(result.get("repetition"), {})
        if own:
            run["subcases"] = own
        warnings = counter_warnings(result)
        if warnings:
            run["warnings"] = warnings
        runs.append(run)
    metrics = runs[0]
    if len(runs) > 1:
        metrics["repeated"] = runs[1:]
    return metrics


def listing(stdout):
    """The cases of a program's --list (bench.hpp): [(name, file, line)], in
    order. A program that says another version of the protocol, or none,
    and a line that is no case, are an error (ValueError) that says so."""
    lines = [line for line in stdout.splitlines() if line.strip()]
    try:
        first = json.loads(lines[0]) if lines else None
    except ValueError:
        first = None
    if not (isinstance(first, dict) and list(first) == ["protocol"]):
        raise ValueError(NO_VERSION)
    if first["protocol"] != PROTOCOL:
        raise ValueError(other_version(first["protocol"]))
    cases = []
    for number, line in enumerate(lines[1:], 2):
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        if not (
            isinstance(record, dict)
            and isinstance(record.get("case"), str)
            and isinstance(record.get("file"), str)
            and isinstance(record.get("line"), int)
        ):
            raise ValueError(f"line {number} is no case: {line[:120]}")
        cases.append((record["case"], record["file"], record["line"]))
    return cases


def counter_warnings(result):
    """What a result line says its counters lacked: those it did not count,
    by why, and those it scaled from part of the run."""
    why: dict[str, list[str]] = {}
    for event, reason in result.get("uncounted", {}).items():
        why.setdefault(str(reason), []).append(str(event))
    found = [
        f"the program did not count {', '.join(events)}: {reason}"
        + (
            " (each thread opens a file for each counter: raise ulimit -n)"
            if "open files" in reason
            else ""
        )
        for reason, events in why.items()
    ]
    scaled = result.get("scaled", {})
    if scaled:
        found.append(
            f"the program counted {', '.join(scaled)} only part of the time "
            "(the kernel multiplexed the core's counters) and scaled the counts"
        )
    return found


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
        merged, context, subcases, warnings = {}, {}, {}, []
        for parser in parsers:
            found = parser(stdout, stderr, returncode)
            context.update(found.pop("context", {}))
            subcases.update(found.pop("subcases", {}))
            warnings += found.pop("warnings", [])
            if "error" in found:
                found["context"] = context
                return found
            merged.update(found)
        if subcases:
            merged["subcases"] = subcases
        if context:
            merged["context"] = context
        if warnings:
            merged["warnings"] = warnings
        return merged

    return parse
