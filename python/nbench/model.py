#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""The results of runs as every reader sees them: report.md, nbench diff,
queries, the agent interface and the explorer (whose explorer/src/data/model.ts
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
from array import array
from bisect import bisect_left
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Self

from .aggregate import STATISTIC, STATISTICS
from .metrics import SECTIONS as TITLES
from .store import Document

# the reports' sections, in their order
SECTIONS = list(TITLES)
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


def place(key: str, definition: dict[str, Any]) -> tuple[int, float, str]:
    """Where a metric goes among others: by its section, then its
    definition's order, then its key."""
    section = definition["section"]
    return (
        SECTIONS.index(section) if section in SECTIONS else 99,
        definition.get("order", 0) or 0,
        key,
    )


def renaming(names: dict[str, str]) -> Callable[[str], str]:
    """A key's name after renames ({old: new}, as runs record their
    config's renamed; a rename of a rename followed), a statistic's
    (KEY_spread) by its metric's."""

    def final(key: str) -> str:
        seen: set[str] = set()
        while key in names and key not in seen:
            seen.add(key)
            key = names[key]
        return key

    def of(key: str) -> str:
        m = STATISTIC.search(key)
        return final(key[: m.start()]) + m.group(0) if m else final(key)

    return of


def renamed_keys(d: dict[str, Any], of: Callable[[str], str]) -> dict[str, Any]:
    """A dict by renamed keys; one there under both names keeps the new
    one's value."""
    return {of(k): v for k, v in d.items() if of(k) == k or of(k) not in d}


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
        # what it was asked to run (suites, cases, variants, quick); None
        # for a run recorded before runs kept it
        self.selection: dict[str, Any] | None = meta.get("selection")
        # whether its cases ran the iterations of the run it is compared
        # with (or were sized afresh, and said so): a run recorded before
        # runs kept them calibrated every case anew
        self.sizing: dict[str, Any] | None = meta.get("sizing")
        # whether it was the run of a gate that failed (--fail-on): never
        # the run another is compared with unless named; a run recorded
        # before runs kept it is taken as accepted
        self.failed_gate: bool = bool((meta.get("gate") or {}).get("failed"))
        self.meta: Document = meta

    def describe(self, href: str = "", commit_url: str = "") -> dict[str, Any]:
        """The run as the explorer's data has it (explorer/src/data/schema.ts)."""
        meta = self.meta
        return {
            "id": self.id,
            "label": self.label,
            "date": self.date,
            "commit_url": commit_url,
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
            "selection": self.selection,
            "counts_kept": self.sizing is not None,
            "failed_gate": self.failed_gate,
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


def covers(earlier: Run, later: Run) -> bool | None:
    """Whether a run asked for every case another asks for: no suites or
    cases left out that the other takes (the same filter, or none), full
    if the other is (a quick run takes the suites' quick cases), and every
    variant of the other's. None when either was recorded before runs kept
    what they were asked to run."""
    a, b = earlier.selection, later.selection
    if a is None or b is None:
        return None
    return (
        (not a.get("suites") or a.get("suites") == b.get("suites"))
        and (not a.get("filter") or a.get("filter") == b.get("filter"))
        and (not a.get("quick") or bool(b.get("quick")))
        and set(b.get("variants") or ()) <= set(a.get("variants") or ())
    )


def previous_of(
    runs: list[Run], later: Run, shares: Callable[[Run], bool]
) -> Run | None:
    """The run a run is compared with by default, of earlier runs (oldest
    first): the latest on the same machine (and branch) that shares a
    suite with it (shares), full runs before quick, and not the run of a
    gate that failed (a regression run again is not the new normal); of
    those, the latest whose selection covers the run's, else the latest.
    One rule for History.previous and for the run that a new run takes its
    iterations from (runner.py)."""
    found = None
    for q in reversed(runs):
        if (
            q.failed_gate
            or q.machine != later.machine
            or (later.branch and q.branch and q.branch != later.branch)
            or (q.quick and not later.quick)
            or not shares(q)
        ):
            continue
        if covers(q, later):
            return q
        if found is None:
            found = q
    return found


def failed_after(runs: list[Run], chosen: Run | None, later: Run) -> list[Run]:
    """The runs of failed gates of the machine of `later` after `chosen`
    (all of them for none), which the choice of the run compared with left
    out: the ones a gate's line names."""
    after = -1 if chosen is None else runs.index(chosen)
    return [
        q
        for q in runs[after + 1 :]
        if q.failed_gate and q.machine == later.machine and q is not later
    ]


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


class Column:
    """One metric of a suite: the cells that have it (ascending) and its
    value in each. Sparse, since a metric may be had by few cases."""

    __slots__ = ("cells", "values")

    def __init__(self) -> None:
        self.cells = array("i")
        self.values = array("d")

    def at(self, cell: int) -> int:
        """Where a cell is among the column's, or -1."""
        i = bisect_left(self.cells, cell)
        return i if i < len(self.cells) and self.cells[i] == cell else -1


class Repetitions:
    """Every repetition of one metric: the cells that kept them, and each
    one's slice of values."""

    __slots__ = ("cells", "offsets", "values")

    def __init__(self) -> None:
        self.cells = array("i")
        self.offsets = array("i", [0])
        self.values = array("d")


class Suite:
    """A suite over every run it ran in: its cases (in the order first
    seen) and each case's result under each entry.

    Results are held compact, as the explorer holds them (report/
    dataset.py, explorer/src/data/model.ts): a cell is a case under an entry,
    the cells of an entry (its frame) are consecutive and by case; each
    metric is a Column of the cells that have it."""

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
        self.entries: list[int] = []  # the entries of its results, in order
        self.frames: dict[int, tuple[int, int]] = {}  # entry -> its cells
        self.cell_case = array("i")  # the case of each cell
        self.columns: dict[str, Column] = {}
        self.repetitions: dict[str, Repetitions] = {}
        self.errors: dict[int, str] = {}  # cell -> its error
        self._case_index: dict[str, int] = {}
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

    def add_frame(self, entry: int, results: list[tuple[int, dict[str, Any]]]) -> None:
        """An entry's results, (case, result) each: its frame."""
        start = len(self.cell_case)
        columns = self.columns
        for c, result in sorted(results, key=lambda r: r[0]):
            cell = len(self.cell_case)
            self.cell_case.append(c)
            if "error" in result:
                self.errors[cell] = str(result["error"])
                continue
            # one repetition has no spread (older runs recorded 0)
            alone = result.get("repetitions") == 1
            for key, value in result.items():
                if key == "reps":
                    self._add_repetitions(cell, value)
                    continue
                kind = type(value)
                if (kind is not float and kind is not int) or not math.isfinite(value):
                    continue
                if alone and key.endswith(STATISTICS):
                    continue
                column = columns.get(key)
                if column is None:
                    column = columns[key] = Column()
                column.cells.append(cell)
                column.values.append(value)
        self.frames[entry] = (start, len(self.cell_case))
        self.entries.append(entry)
        self._keys = self._shown = None

    def _add_repetitions(self, cell: int, reps: dict[str, Any]) -> None:
        for key, values in reps.items():
            found = [x for x in map(number, values) if x is not None]
            if found:
                r = self.repetitions.get(key)
                if r is None:
                    r = self.repetitions[key] = Repetitions()
                r.cells.append(cell)
                r.values.extend(found)
                r.offsets.append(len(r.values))

    def cell(self, c: int, entry: int | None) -> int:
        """The cell of a case under an entry, or -1."""
        frame = self.frames.get(entry) if entry is not None else None
        if frame is None or c < 0:
            return -1
        lo, hi = frame
        i = bisect_left(self.cell_case, c, lo, hi)
        return i if i < hi and self.cell_case[i] == c else -1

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
        found = [k for k in self.columns if not k.endswith(("_median", "_worst"))]

        return sorted(found, key=lambda k: place(k, self.metric(k)))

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
        return entry in self.frames

    def holds(self, c: int, entry: int) -> bool:
        """Whether a case has a result (values or an error) under an entry."""
        return self.cell(c, entry) >= 0

    def value(self, c: int, key: str, entry: int | None) -> float | None:
        """A metric of a case under an entry; None for none (or an
        error)."""
        column = self.columns.get(key)
        if column is None:
            return None
        cell = self.cell(c, entry)
        if cell < 0:
            return None
        i = column.at(cell)
        return column.values[i] if i >= 0 else None

    def reps(self, c: int, key: str, entry: int | None) -> list[float] | None:
        """Every repetition of a value; None when only the best was kept."""
        r = self.repetitions.get(key)
        cell = self.cell(c, entry) if r is not None else -1
        if r is None or cell < 0:
            return None
        i = bisect_left(r.cells, cell)
        if i == len(r.cells) or r.cells[i] != cell:
            return None
        return list(r.values[r.offsets[i] : r.offsets[i + 1]])

    def error(self, c: int, entry: int) -> str | None:
        return self.errors.get(self.cell(c, entry)) if self.errors else None

    def ran(self, c: int, entries: Iterable[int]) -> bool:
        """Whether the case has anything (a value or an error) under one of
        the entries."""
        shown = self.shown
        return any(
            self.error(c, e) is not None
            or any(self.value(c, k, e) is not None for k in shown)
            for e in entries
        )

    def rename(self, of: Callable[[str], str]) -> None:
        """Its metrics by their new names; a cell having both keeps the new
        one's value."""
        self.primary = of(self.primary) if self.primary else self.primary
        self.definitions = renamed_keys(self.definitions, of)
        for old in [k for k in self.columns if of(k) != k]:
            column, new = self.columns.pop(old), of(old)
            kept = self.columns.get(new)
            if kept is None:
                self.columns[new] = column
                continue
            merged = dict(zip(column.cells, column.values, strict=True))
            merged.update(zip(kept.cells, kept.values, strict=True))
            kept.cells = array("i", sorted(merged))
            kept.values = array("d", (merged[cell] for cell in kept.cells))
        for old in [k for k in self.repetitions if of(k) != k]:
            r, new = self.repetitions.pop(old), of(old)
            if new not in self.repetitions:  # the new one's, when both
                self.repetitions[new] = r
        self._keys = self._shown = None

    @property
    def varying(self) -> list[str]:
        """The parameters that vary among the cases."""
        seen: dict[str, set[Any]] = {}
        for p in self.params:
            for k, v in p.items():
                seen.setdefault(k, set()).add(v)
        return [k for k, v in seen.items() if len(v) > 1]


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
        self.renamed: dict[str, str] = {}  # every run's renames, the latest last
        self.suites: list[Suite] = []
        self.disagreements: list[dict[str, Any]] = []
        self.skipped: list[dict[str, Any]] = []
        self._suite: dict[str, Suite] = {}

    @classmethod
    def of(cls, found: Iterable[tuple[Path | None, Document]]) -> Self:
        """The history of (directory, document) pairs, oldest first; a
        directory may be None (a document from elsewhere)."""
        h = cls()
        for directory, document in found:
            h.add(directory, document)
        h.rename()
        return h

    def commit_url(self, run: int) -> str:
        """Where a run's commit is shown: its own link, else the latest
        run's that has one (a run recorded before nbench recorded links);
        "" for none."""
        commit = self.runs[run].commit
        template = self.runs[run].meta.get("commit_url") or next(
            (
                r.meta["commit_url"]
                for r in reversed(self.runs)
                if r.meta.get("commit_url")
            ),
            "",
        )
        return template.replace("{commit}", commit) if commit and template else ""

    def rename(self) -> None:
        """Every run read by the names its runs' renames give (the latest
        run's rename of a key wins): called once every run is added."""
        if not self.renamed:
            return
        of = renaming(self.renamed)
        self.metrics = renamed_keys(self.metrics, of)
        for s in self.suites:
            s.rename(of)

    @classmethod
    def of_dataset(cls, data: dict[str, Any]) -> Self:
        """The history of the explorer's data (report/dataset.unpack): the
        page's numbers, read by the same model, for checking that the page
        computes what this does. Its entries' references are the data's
        (older data has none: the reference's name in the entry's cell)."""
        documents: list[tuple[Path | None, Document]] = []
        # each suite's results by cell, from its sparse columns
        cells_of: list[dict[int, dict[str, Any]]] = []
        for s in data["suites"]:
            results: dict[int, dict[str, Any]] = {}
            everyone = range(len(s["cell_case"]))
            for key, column in s["values"].items():
                for cell, v in zip(
                    column.get("cells", everyone), column["values"], strict=True
                ):
                    results.setdefault(cell, {})[key] = v
            for key, r in s["reps"].items():
                for j, cell in enumerate(r["cells"]):
                    reps = results.setdefault(cell, {}).setdefault("reps", {})
                    reps[key] = r["values"][r["offsets"][j] : r["offsets"][j + 1]]
            for cell, message in s["errors"]:
                results[cell] = {"error": message}
            cells_of.append(results)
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
                        "selection",
                    )
                },
                **({"sizing": {}} if run.get("counts_kept") else {}),
                **({"gate": {"failed": True}} if run.get("failed_gate") else {}),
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
            for s, results in zip(data["suites"], cells_of, strict=True):
                cases: dict[str, dict[str, Any]] = {}
                frames = s["frames"]
                for k, e in enumerate(s["entries"]):
                    if data["entries"][e]["run"] != i:
                        continue
                    name = data["entries"][e]["name"]
                    for cell in range(frames[k], frames[k + 1]):
                        case = s["cases"][s["cell_case"][cell]]
                        cases.setdefault(case, {})[name] = results.get(cell, {})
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
        self.renamed.update(document.get("renamed") or {})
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
            frames: dict[int, list[tuple[int, dict[str, Any]]]] = {}
            for case, by_variant in raw.get("cases", {}).items():
                c = suite.add_case(case)
                suite.groups[c] = raw.get("groups", {}).get(case, "")
                suite.threads[c] = raw.get("threads", {}).get(case, 1)
                suite.params[c] = raw.get("params", {}).get(case, {})
                for name, result in by_variant.items():
                    if name in index:
                        frames.setdefault(index[name], []).append((c, result))
            for e in self.by_run[run.index]:
                if e in frames:
                    suite.add_frame(e, frames[e])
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
        before quick, one whose selection covers the run's before one
        whose does not (previous_of)."""
        found = previous_of(
            self.runs[:run],
            self.runs[run],
            lambda q: any(
                self.entries_of(s, q.index) and self.entries_of(s, run)
                for s in self.suites
            ),
        )
        return None if found is None else found.index

    def latest(self, quick: bool = True) -> int | None:
        """The latest run (full ones only unless quick), else the latest."""
        for run in reversed(self.runs):
            if quick or not run.quick:
                return run.index
        return len(self.runs) - 1 if self.runs else None
