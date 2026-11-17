"""The results of runs as every reader sees them: report.md, nbench diff,
queries, the agent interface and the explorer (whose web/src/data/model.ts
reads the same model, packed by report/dataset.py).

    History   runs, oldest first, and their suites
    Run       one nbench run: when, which commit, which machine
    Entry     a variant in a run, with its dimensions (the run's machine,
              branch, commit and tags; the variant's name, matrix cell and
              own dims) and the entry it is compared with (its reference)
    Suite     cases, named by parameters, and their results under entries
    Metric    what a key is: label, unit, which way is better, its noise

A case is identified by suite and name, an entry by run id and variant
name; a series (what a trend follows) by suite, case, variant name and
metric. A metric's definition is the latest run's that defines it, for
every run: older runs are read by today's noise and tolerances."""

import math
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Self

from .store import Document

SECTIONS = ["time", "cpu", "cache", "memory", "process", "other", "run"]
# statistics of another metric, not metrics of their own
STATISTIC = re.compile(r"_(median|worst|spread|noise)$")
# the same, for str.endswith (a regular expression per key is slow)
STATISTICS = ("_median", "_worst", "_spread", "_noise")
UNKNOWN: dict[str, Any] = {
    "label": "",
    "unit": "",
    "better": None,
    "section": "other",
    "noise": None,
    "abs_tol": 0,
    "min_events": None,
    "per_op": False,
    "explain": None,
}
RUN_DIMS = ["machine", "branch", "commit"]


def rename(document: Document, names: dict[str, str]) -> Document:
    """A document with its metrics renamed ({old: new}, as runs record
    their config's renamed; a rename of a rename followed): keys of results,
    their statistics and repetitions, definitions, a suite's primary. A
    result having both keeps the new one's value."""

    def final(key: str) -> str:
        seen: set[str] = set()
        while key in names and key not in seen:
            seen.add(key)
            key = names[key]
        return key

    def of(key: str) -> str:
        m = STATISTIC.search(key)
        return final(key[: m.start()]) + m.group(0) if m else final(key)

    def keys(d: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for k, v in d.items():
            if of(k) == k or of(k) not in d:
                out[of(k)] = v
        return out

    def result(r: Any) -> Any:
        if not isinstance(r, dict) or "error" in r:
            return r
        r = keys(r)
        if isinstance(r.get("reps"), dict):
            r["reps"] = keys(r["reps"])
        return r

    out = {**document, "metrics": keys(document.get("metrics") or {})}
    out["suites"] = [
        {
            **s,
            "primary": final(s["primary"]) if s.get("primary") else s.get("primary"),
            "metrics": keys(s.get("metrics") or {}),
            "cases": {
                c: {v: result(r) for v, r in by.items()}
                for c, by in s.get("cases", {}).items()
            },
        }
        for s in document.get("suites", [])
    ]
    return out


class Run:
    """One nbench run."""

    def __init__(self, index: int, directory: Path | None, document: Document) -> None:
        meta = document["meta"]
        self.index = index
        self.directory = directory
        # its meta only: the results live in the suites (all of a document
        # would be kept twice)
        self.id: str = meta.get("id") or (
            directory.name if directory else f"run{index}"
        )
        self.date: str = meta.get("date", "")
        self.commit: str = meta.get("commit", "")
        self.dirty: bool = meta.get("dirty", False)
        self.label: str = self.date + (
            f" {self.commit}{'+' if self.dirty else ''}" if self.commit else ""
        )
        self.branch: str = meta.get("branch", "")
        self.machine: str = meta.get("machine") or meta.get("cpu", "")
        self.quick: bool = meta.get("quick", False)
        self.reference: str = meta.get("reference", "")
        self.threshold: float = meta.get("threshold", 0.03)
        self.repetitions: int | None = meta.get("repetitions")
        self.tags: dict[str, Any] = meta.get("tags", {})
        self.order: list[str] = meta.get(
            "variant_order", list(meta.get("variants", {}))
        )
        self.meta: Document = meta

    def describe(self, href: str = "") -> dict[str, Any]:
        """The run as the explorer's data has it (web/src/data/schema.ts)."""
        meta = self.meta
        return {
            "id": self.id,
            "label": self.label,
            "date": self.date,
            "commit": self.commit,
            "dirty": self.dirty,
            "branch": self.branch,
            "machine": self.machine,
            "cpu": meta.get("cpu", ""),
            "kernel": meta.get("kernel", ""),
            "cpus": meta.get("cpus", ""),
            "quick": self.quick,
            "filter": meta.get("filter", ""),
            "tags": self.tags,
            "reference": self.reference,
            "threshold": self.threshold,
            "repetitions": self.repetitions,
            "min_time": meta.get("min_time"),
            "serial": meta.get("serial", False),
            "href": href,
            "variants": {
                n: {
                    "artifact": v.get("artifact", ""),
                    "sha256": v.get("sha256", "")[:12],
                    "package": v.get("package", ""),
                    "values": v.get("values", {}),
                }
                for n, v in meta.get("variants", {}).items()
            },
            "order": self.order,
        }


class Entry:
    """A variant in a run."""

    def __init__(
        self,
        index: int,
        run: int,
        name: str,
        dims: dict[str, str],
        base: str,
        cell: dict[str, Any],
    ) -> None:
        self.index = index
        self.run = run  # the run's index
        self.name = name
        self.dims = dims
        self.base = base  # the variant's name without its matrix cell
        self.cell = cell  # its matrix cell: {"compiler": "g++"}
        self.reference: int | None = None  # the entry it is compared with


class Suite:
    """A suite over every run it ran in: its cases (in the order first
    seen) and each case's result under each entry."""

    def __init__(self, name: str, history: History) -> None:
        self.name = name
        self.history = history
        self.title = name
        self.description = ""
        self.kind = ""
        self.primary: str | None = None
        self.cases: list[str] = []
        self.params: list[dict[str, Any]] = []
        self.groups: list[str] = []
        self.threads: list[int] = []
        self.definitions: dict[str, dict[str, Any]] = {}
        # (case index, entry) -> result
        self.cells: dict[tuple[int, int], dict[str, Any]] = {}
        self.entries: list[int] = []  # the entries of its results, in order
        self._case_index: dict[str, int] = {}
        self._has: set[int] = set()
        self._keys: list[str] | None = None
        self._shown: list[str] | None = None

    def add_case(self, name: str) -> int:
        c = self._case_index.get(name)
        if c is None:
            c = self._case_index[name] = len(self.cases)
            self.cases.append(name)
            self.params.append({})
            self.groups.append("")
            self.threads.append(1)
        return c

    def add_result(self, c: int, entry: int, result: dict[str, Any]) -> None:
        self.cells[(c, entry)] = result
        self._keys = self._shown = None
        if entry not in self._has:
            self._has.add(entry)
            self.entries.append(entry)

    def metric(self, key: str) -> dict[str, Any]:
        """What a key is in this suite: the suite's definition, else the
        runs'."""
        return (
            self.definitions.get(key)
            or self.history.metrics.get(key)
            or dict(UNKNOWN, label=key)
        )

    @property
    def keys(self) -> list[str]:
        """Every metric of its results, by section and definition."""
        if self._keys is None:
            self._keys = self._sorted_keys()
        return self._keys

    def _sorted_keys(self) -> list[str]:
        found = {
            k
            for result in self.cells.values()
            if "error" not in result
            for k, v in result.items()
            if k not in ("error", "reps")
            and number(v) is not None
            and not k.endswith(("_median", "_worst"))
        }

        def order(k: str) -> tuple[int, float, str]:
            section = self.metric(k)["section"]
            return (
                SECTIONS.index(section) if section in SECTIONS else 99,
                self.metric(k).get("order", 0) or 0,
                k,
            )

        return sorted(found, key=order)

    @property
    def shown(self) -> list[str]:
        """The metrics a reader looks at: not bookkeeping, not statistics
        of another."""
        if self._shown is None:
            self._shown = [
                k
                for k in self.keys
                if self.metric(k)["section"] != "run" and not k.endswith(STATISTICS)
            ]
        return self._shown

    def index(self, name: str) -> int:
        return self._case_index.get(name, -1)

    def has(self, entry: int) -> bool:
        return entry in self._has

    def result(self, c: int, entry: int) -> dict[str, Any] | None:
        return self.cells.get((c, entry))

    def value(self, c: int, key: str, entry: int | None) -> float | None:
        """A metric of a case under an entry; None for none (or an
        error)."""
        if entry is None or c < 0:
            return None
        result = self.cells.get((c, entry))
        if not result or "error" in result:
            return None
        return number(result.get(key))

    def reps(self, c: int, key: str, entry: int | None) -> list[float] | None:
        """Every repetition of a value; None when only the best was kept."""
        if entry is None or c < 0:
            return None
        found = (self.cells.get((c, entry)) or {}).get("reps", {}).get(key)
        return list(found) if found else None

    def error(self, c: int, entry: int) -> str | None:
        result = self.cells.get((c, entry))
        return str(result["error"]) if result and "error" in result else None

    def ran(self, c: int, entries: Iterable[int]) -> bool:
        """Whether the case has anything (a value or an error) under one of
        the entries."""
        shown = self.shown
        return any(
            self.error(c, e) is not None
            or any(self.value(c, k, e) is not None for k in shown)
            for e in entries
        )

    @property
    def varying(self) -> list[str]:
        """The parameters that vary among the cases."""
        seen: dict[str, set[Any]] = {}
        for p in self.params:
            for k, v in p.items():
                seen.setdefault(k, set()).add(v)
        return [k for k, v in seen.items() if len(v) > 1]


def single(result: dict[str, Any]) -> dict[str, Any]:
    """A result without statistics of its repetitions when it had one:
    older runs recorded a spread of 0 for it, which is not known."""
    if result.get("repetitions") != 1 or not any(
        k.endswith(STATISTICS) for k in result
    ):
        return result
    return {k: v for k, v in result.items() if not k.endswith(STATISTICS)}


def number(value: Any) -> float | None:
    """A finite number, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


class History:
    """Runs, oldest first, with their entries and suites."""

    def __init__(self) -> None:
        self.runs: list[Run] = []
        self.entries: list[Entry] = []
        self.by_run: list[list[int]] = []
        self.metrics: dict[str, dict[str, Any]] = {}
        self.suites: list[Suite] = []
        self.disagreements: list[dict[str, Any]] = []
        self.skipped: list[dict[str, Any]] = []
        self._suite: dict[str, Suite] = {}

    @classmethod
    def of(cls, found: Iterable[tuple[Path | None, Document]]) -> Self:
        """The history of (directory, document) pairs, oldest first; a
        directory may be None (a document from elsewhere)."""
        found = list(found)
        names: dict[str, str] = {}
        for _, document in found:
            names.update(document.get("renamed") or {})
        h = cls()
        for directory, document in found:
            h.add(directory, rename(document, names) if names else document)
        return h

    @classmethod
    def of_dataset(cls, data: dict[str, Any]) -> Self:
        """The history of the explorer's data (report/dataset.unpack): the
        page's numbers, read by the same model, for checking that the page
        computes what this does. Its entries' references are the data's
        (older data has none: the reference's name in the entry's cell)."""
        documents: list[tuple[Path | None, Document]] = []
        for i, run in enumerate(data["runs"]):
            entries = [(k, e) for k, e in enumerate(data["entries"]) if e["run"] == i]
            meta = {
                **{
                    k: run.get(k)
                    for k in (
                        "id",
                        "date",
                        "commit",
                        "dirty",
                        "branch",
                        "machine",
                        "cpu",
                        "kernel",
                        "cpus",
                        "quick",
                        "filter",
                        "tags",
                        "reference",
                        "threshold",
                        "repetitions",
                        "min_time",
                        "serial",
                    )
                },
                "variant_order": [e["name"] for _, e in entries],
                "variants": {
                    e["name"]: {
                        "base": e["dims"].get("variant", e["name"]),
                        "cell": {},
                        "dims": e["dims"],
                    }
                    for _, e in entries
                },
            }
            suites = []
            for s in data["suites"]:
                width = len(s["entries"])
                cases: dict[str, dict[str, Any]] = {}
                for col, k in enumerate(s["entries"]):
                    if data["entries"][k]["run"] != i:
                        continue
                    name = data["entries"][k]["name"]
                    for c, case in enumerate(s["cases"]):
                        cell = c * width + col
                        result = {
                            key: v[cell]
                            for key, v in s["values"].items()
                            if not math.isnan(v[cell])
                        }
                        reps = {
                            key: r["values"][
                                r["offsets"][cell] : r["offsets"][cell + 1]
                            ]
                            for key, r in s["reps"].items()
                            if r["offsets"][cell + 1] > r["offsets"][cell]
                        }
                        if reps:
                            result["reps"] = reps
                        if result:
                            cases.setdefault(case, {})[name] = result
                    for c, at, message in s["errors"]:
                        if at == col:
                            cases.setdefault(s["cases"][c], {})[name] = {
                                "error": message
                            }
                if cases:
                    suites.append(
                        {
                            "name": s["name"],
                            "title": s["title"],
                            "description": s["description"],
                            "kind": s["kind"],
                            "primary": s["primary"],
                            "metrics": s["metrics"],
                            "cases": {c: cases[c] for c in s["cases"] if c in cases},
                            "params": dict(zip(s["cases"], s["params"], strict=True)),
                            "groups": dict(zip(s["cases"], s["groups"], strict=True)),
                            "threads": dict(zip(s["cases"], s["threads"], strict=True)),
                        }
                    )
            documents.append(
                (
                    None,
                    {
                        "meta": meta,
                        "metrics": data["metrics"],
                        "suites": suites,
                        "disagreements": [
                            {k: v for k, v in d.items() if k != "run"}
                            for d in data["disagreements"]
                            if d["run"] == i
                        ],
                        "skipped": [
                            {k: v for k, v in d.items() if k != "run"}
                            for d in data["skipped"]
                            if d["run"] == i
                        ],
                    },
                )
            )
        h = cls.of(documents)
        for k, e in enumerate(data["entries"]):
            if "ref" in e:
                h.entries[k].reference = e["ref"]
            else:
                run = h.runs[e["run"]]
                suffix = e["name"][len(e["dims"].get("variant", "")) :]
                h.entries[k].reference = (
                    h.entry_in(e["run"], run.reference)
                    if h.entry_in(e["run"], run.reference) is not None
                    else h.entry_in(e["run"], run.reference + suffix)
                )
        return h

    def add(self, directory: Path | None, document: Document) -> Run:
        run = Run(len(self.runs), directory, document)
        self.runs.append(run)
        self.by_run.append([])
        self.metrics.update(document.get("metrics", {}))
        meta = document["meta"]
        index: dict[str, int] = {}
        for name in run.order:
            info = meta.get("variants", {}).get(name, {})
            dims = {
                "machine": run.machine,
                "branch": run.branch,
                "commit": run.commit + ("+" if run.dirty else ""),
                **{k: str(v) for k, v in run.tags.items()},
                "variant": info.get("base", name),
                **{k: str(v) for k, v in info.get("cell", {}).items()},
                **{k: str(v) for k, v in info.get("dims", {}).items()},
            }
            entry = Entry(
                len(self.entries),
                run.index,
                name,
                dims,
                info.get("base", name),
                info.get("cell", {}),
            )
            index[name] = entry.index
            self.entries.append(entry)
            self.by_run[run.index].append(entry.index)
        for e in self.by_run[run.index]:
            self.entries[e].reference = self._reference_of(run, e, index)
        self.disagreements += [
            dict(d, run=run.index) for d in document.get("disagreements", [])
        ]
        self.skipped += [dict(k, run=run.index) for k in document.get("skipped", [])]
        for raw in document.get("suites", []):
            suite = self._suite.get(raw["name"])
            if suite is None:
                suite = self._suite[raw["name"]] = Suite(raw["name"], self)
                self.suites.append(suite)
            suite.title = raw.get("title") or raw["name"]
            suite.description = raw.get("description") or ""
            suite.kind = raw.get("kind") or ""
            suite.primary = raw.get("primary")
            suite.definitions.update(raw.get("metrics", {}))
            for case, by_variant in raw.get("cases", {}).items():
                c = suite.add_case(case)
                suite.groups[c] = raw.get("groups", {}).get(case, "")
                suite.threads[c] = raw.get("threads", {}).get(case, 1)
                suite.params[c] = raw.get("params", {}).get(case, {})
                for name, result in by_variant.items():
                    if name in index:
                        suite.add_result(c, index[name], single(result))
        return run

    def _reference_of(self, run: Run, e: int, index: dict[str, int]) -> int | None:
        """The reference of an entry: the run's reference, or the variant
        of that name in the entry's own matrix cell."""
        if run.reference in index:
            return index[run.reference]
        mine = self.entries[e]
        return next(
            (
                index[n]
                for n in run.order
                if self.entries[index[n]].base == run.reference
                and self.entries[index[n]].cell == mine.cell
            ),
            None,
        )

    @property
    def dims(self) -> list[str]:
        """Every dimension of the entries, the run's last."""
        names: list[str] = []
        for e in self.entries:
            names += [k for k in e.dims if k not in names]
        return sorted(
            names,
            key=lambda k: (k in RUN_DIMS, RUN_DIMS.index(k) if k in RUN_DIMS else 0),
        )

    @property
    def run_dims(self) -> list[str]:
        """The dimensions of the run, not of the variant."""
        tags = {k for run in self.runs for k in run.tags}
        return [d for d in self.dims if d in RUN_DIMS or d in tags]

    def suite(self, name: str) -> Suite | None:
        return self._suite.get(name)

    def label(self, entry: int) -> str:
        return self.entries[entry].name

    def entry_in(self, run: int, name: str) -> int | None:
        """The entry of a variant's name in a run."""
        return next((e for e in self.by_run[run] if self.entries[e].name == name), None)

    def entries_of(self, suite: Suite, run: int) -> list[int]:
        """A suite's entries in a run."""
        return [e for e in self.by_run[run] if suite.has(e)]

    def reference(self, entry: int) -> int | None:
        return self.entries[entry].reference

    def references(self, run: int) -> list[int]:
        """The entries of a run that others are compared with."""
        return [e for e in self.by_run[run] if self.reference(e) == e]

    def peers(self, entry: int) -> list[int]:
        """The entries compared with a reference entry."""
        return [
            e
            for e in self.by_run[self.entries[entry].run]
            if e != entry and self.reference(e) == entry
        ]

    def dim(self, entry: int, d: str) -> str:
        if d == "run":
            return self.runs[self.entries[entry].run].label
        return self.entries[entry].dims.get(d, "")

    def previous(self, run: int) -> int | None:
        """The run a run is compared with by default: the latest earlier one
        on the same machine (and branch) that shares a suite, full runs
        before quick."""
        r = self.runs[run]
        for p in range(run - 1, -1, -1):
            q = self.runs[p]
            if (
                q.machine != r.machine
                or (r.branch and q.branch and q.branch != r.branch)
                or (q.quick and not r.quick)
            ):
                continue
            if any(
                self.entries_of(s, p) and self.entries_of(s, run) for s in self.suites
            ):
                return p
        return None

    def latest(self, quick: bool = True) -> int | None:
        """The latest run (full ones only unless quick), else the latest."""
        for run in reversed(self.runs):
            if quick or not run.quick:
                return run.index
        return len(self.runs) - 1 if self.runs else None
