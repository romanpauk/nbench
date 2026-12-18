#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""What a run is compared with (--baseline): for each case under each
variant, the result of an earlier run, its baseline.

    one     a run given (a run directory or file, the latest link, a run
            named by --baseline-run): every case's baseline, where it holds
            the case
    latest  of runs (a reports directory, a history, an archive): each
            case's own, the latest run that holds it with no error, of the
            new run's machine, full if the new run is, and not a failed
            gate's

So the cases of one run may compare with different runs, and a run of some
cases compares each with the last run that ran it, wherever it ran among
others. A case that no run holds has no baseline: it is compared with
nothing, as a new case. Its iterations are its baseline's (runner.size)."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import history, store
from .errors import NbenchError
from .model import Run, covers
from .store import Document

# a case of the new run: (suite, case, variant)
Key = tuple[str, str, str]


@dataclass
class Baselines:
    """The runs a run is compared with, and of each case under each variant
    the run (by id) and its variant there."""

    runs: list[tuple[Path | None, Document]]  # each once, oldest first
    chosen: dict[Key, tuple[str, str]]
    named: bool  # one run given, not chosen for each case
    skipped: list[str] = field(default_factory=list)  # failed gates passed over
    # the run that asked for every case this one asks for, of which a case
    # this one lacks is gone (analysis.uncompared); None for none
    gone: str | None = None

    def document(self, ident: str) -> Document:
        return next(d for _, d in self.runs if d["meta"].get("id") == ident)

    def of(self, key: Key) -> tuple[Document, str] | None:
        """The document of a case's baseline, and the case's variant there;
        None when it has none."""
        found = self.chosen.get(key)
        return None if found is None else (self.document(found[0]), found[1])

    def ids(self) -> list[str]:
        """The runs that some case is compared with, oldest first."""
        used = {ident for ident, _ in self.chosen.values()}
        return [
            d["meta"].get("id", "") for _, d in self.runs if d["meta"].get("id") in used
        ]


def variant_of(
    document: Document, suite: str, case: str, variant: str, single: bool
) -> str | None:
    """The variant under which a document holds a case with no error, to
    compare with the new run's `variant`: the same name, else (the new run
    of one variant) its only variant, as runs pair (analysis.pairs); None
    when it holds none."""
    suites = {s["name"]: s for s in document.get("suites", [])}
    by_variant = suites.get(suite, {}).get("cases", {}).get(case, {})

    def held(name: str) -> bool:
        result = by_variant.get(name)
        return isinstance(result, dict) and "error" not in result

    if held(variant):
        return variant
    order = document["meta"].get("variant_order") or list(
        document["meta"].get("variants", {})
    )
    if single and len(order) == 1 and held(order[0]):
        return order[0]
    return None


def single_of(keys: list[Key]) -> bool:
    return len({variant for _, _, variant in keys}) == 1


def one(where: Path | None, document: Document, keys: list[Key]) -> Baselines:
    """A run given: the baseline of every case it holds."""
    ident = document["meta"].get("id", "")
    single = single_of(keys)
    chosen = {}
    for key in keys:
        name = variant_of(document, *key, single)
        if name is not None:
            chosen[key] = (ident, name)
    return Baselines([(where, document)], chosen, True, gone=ident)


def latest(
    found: list[tuple[Path | None, Document]], meta: dict[str, Any], keys: list[Key]
) -> Baselines:
    """Of runs (oldest first), each case's baseline: the latest run of the
    new run's machine (any, when none ran there) that is no failed gate's,
    that is full when the new run is, and that holds the case under its
    variant; and the runs of failed gates after it that hold it (skipped).
    `meta` is the new run's."""
    later = Run(len(found), None, {"meta": meta})
    runs = [Run(i, d, doc) for i, (d, doc) in enumerate(found)]
    machine = [r for r in runs if r.machine == later.machine] or runs
    pool = [r for r in machine if not (r.quick and not later.quick)]
    single = single_of(keys)
    chosen: dict[Key, tuple[str, str]] = {}
    skipped: list[Run] = []
    for key in keys:
        passed_over = []
        for r in reversed(pool):
            name = variant_of(found[r.index][1], *key, single)
            if name is None:
                continue
            if not r.failed_gate:
                chosen[key] = (r.id, name)
                break
            passed_over.append(r)
        skipped += [r for r in passed_over if r not in skipped]
    whole = next(
        (r for r in reversed(pool) if not r.failed_gate and covers(r, later)), None
    )
    used = {ident for ident, _ in chosen.values()}
    if whole is not None:
        used.add(whole.id)
    return Baselines(
        [found[r.index] for r in runs if r.id in used],
        chosen,
        False,
        [r.id for r in sorted(skipped, key=lambda r: r.index)],
        whole.id if whole is not None else None,
    )


def choose(
    path: str | Path, name: str | None, meta: dict[str, Any], keys: list[Key]
) -> Baselines:
    """The baselines of a new run's cases (keys) in what --baseline gives:
    a run directory or file, the run of it; of a reports directory, a
    history or an archive, the run `name` names (as queries name runs:
    branch:main, a commit, an id), else each case's latest (latest).
    `meta` is the new run's, whose own run a reports directory may hold
    already."""
    from .query import of_documents

    path = Path(path)
    if (path / "results.json").exists() or (
        path.is_file() and not store.is_archive(path)
    ):
        document = store.load(path)
        if document is None:
            raise NbenchError(f"{path} holds no results nbench reads")
        return one(path, document, keys)
    ours = meta.get("id")
    found = [
        (d, doc) for d, doc in history.runs_of(path) if doc["meta"].get("id") != ours
    ]
    if name:
        q = of_documents(found)
        return one(*found[q.run(name)], keys)
    return latest(found, meta, keys)
