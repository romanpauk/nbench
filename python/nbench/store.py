#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Where results live. Every reader (reports, the explorer, queries, the
agent interface) finds and loads runs here, and nowhere else, from any of:

    a reports directory   runs as directories, each with its results.json
                          (and its reports and raw output)
    a history             runs as files, RUN.json.zst, each a results.json
                          alone: what CI keeps between builds
    an archive            a history in one file, HISTORY.tar.zst: a CI
                          artifact, compressed as one stream

A directory may hold both run directories and run files. history.py
writes histories and archives."""

import json
import math
import re
import shutil
import statistics
import sys
import tarfile
from collections.abc import Callable, Iterable, Iterator
from compression import zstd
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, cast

from .aggregate import worse_by

if TYPE_CHECKING:
    from .model import History

# a results document, or any JSON object in one
Document = dict[str, Any]

# The version of results.json that nbench writes. A change that only adds
# (a key, a metric, a field of a definition) keeps it: readers ignore what
# they do not know, and fill() gives older documents what they lack. A
# change of shape or meaning raises it, with a step in STEPS that brings a
# document of the version before to it; python/tests/schemas keeps a document of
# every version, which must load for good.
SCHEMA = 1

# version -> a function bringing a document of that version to the next
STEPS: dict[int, Callable[[Document], Document]] = {}

# significant digits a value is kept with: a hundred times finer than the
# least noise of any metric (0.1%); the digits past it are noise, which no
# compression shrinks
DIGITS = 6
# a run kept as a file, compressed; a history in one file
RUN_FILE = ".json.zst"
ARCHIVE = ".tar.zst"

_warned: set[str | Path] = set()


def warn(where: str | Path, text: str) -> None:
    if where not in _warned:
        _warned.add(where)
        print(f"nbench: {where}: {text}", file=sys.stderr)


def is_archive(path: str | Path) -> bool:
    return str(path).endswith(ARCHIVE)


def read(path: Path) -> bytes | None:
    """The text of a results.json or run file, decompressed."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return zstd.decompress(data) if path.name.endswith(RUN_FILE) else data


HEAD = re.compile(rb'\A\s*\{\s*"schema"\s*:\s*\d+\s*,\s*"meta"\s*:\s*')


def peek(data: bytes) -> dict[str, Any] | None:
    """A document's meta alone, read from the start of its text where
    nbench writes it, without parsing the rest (None: it is not there)."""
    head = HEAD.match(data)
    if head is None:
        return None
    try:
        meta, _ = json.JSONDecoder().raw_decode(data.decode(), head.end())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return meta if isinstance(meta, dict) else None


def load(path: str | Path) -> Document | None:
    """The results document of a run's directory, its results.json or a run
    file (RUN.json.zst), in the current shape; None when there is none, or
    it is not a results document nbench reads (one of a newer nbench is,
    with a warning)."""
    path = Path(path)
    if path.is_dir():
        path = path / "results.json"
    data = read(path)
    return None if data is None else parse(data, path)


def parse(data: bytes, where: str | Path) -> Document | None:
    try:
        document = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    version = document.get("schema") if isinstance(document, dict) else None
    if isinstance(version, int) and version > SCHEMA:
        warn(
            where,
            f"results of version {version}, written by a newer "
            f"nbench (this one reads up to {SCHEMA}); left out: "
            "update nbench",
        )
    return upgrade(document)


def meta_of(data: bytes, where: str | Path) -> Document | None:
    """A document's meta: from the start of its text, else (it is not
    where nbench writes it) of the whole of it; None when it is not a
    results document."""
    meta = peek(data)
    if meta is None:
        document = parse(data, where)
        meta = document["meta"] if document is not None else None
    return meta


def upgrade(document: Any) -> Document | None:
    """A document in the shape of the current schema (one place for every
    older shape a reader would otherwise special-case): each version's step
    in turn, then what the current version added since; None when it is
    not one nbench reads."""
    if not isinstance(document, dict):
        return None
    version = document.get("schema")
    if not isinstance(version, int) or not 1 <= version <= SCHEMA:
        return None
    while version < SCHEMA:
        document = STEPS[version](document)
        version += 1
        document["schema"] = version
    return fill(document)


def save(path: str | Path, document: Document) -> Document:
    """Writes a results document as nbench keeps every run: compact, each
    value to DIGITS, without what its repetitions give. Returns the
    document as a reader loads it, for whatever is made of it now (its
    reports) to be what is made of it later."""
    text = json.dumps(kept(document), separators=(",", ":"), default=str)
    Path(path).write_text(text + "\n")
    stored = upgrade(json.loads(text))
    if stored is None:  # what nbench writes it reads: never
        raise ValueError(f"{path}: not a results document")
    return stored


def rounded(x: Any) -> Any:
    if isinstance(x, float) and math.isfinite(x):
        return float(f"{x:.{DIGITS}g}")
    if isinstance(x, list):
        return [rounded(v) for v in x]
    if isinstance(x, dict):
        return {k: rounded(v) for k, v in x.items()}
    return x


def kept(document: Document) -> Document:
    """A document as it is stored: results' values rounded, and the
    primary metric's statistics left out where its kept repetitions give
    them back (fill)."""

    def result(r: Any, primary: str, better: str | None) -> Any:
        if not isinstance(r, dict) or "error" in r:
            return r
        r = rounded(r)
        given = of_repetitions(r, primary, better)
        # values to their digits; fractions (spread, noise) of rounded
        # values to a thousandth of a percent
        if given and all(
            math.isclose(
                r.get(primary + k, math.nan),
                v,
                rel_tol=1e-5,
                abs_tol=1e-5 if k in ("_spread", "_noise") else 0,
            )
            for k, v in given.items()
        ):
            r = {k: v for k, v in r.items() if k not in {primary + k for k in given}}
        return r

    out = dict(document)
    out["suites"] = []
    for s in document.get("suites", []):
        primary = s.get("primary")
        better = better_of(document, s, primary)
        out["suites"].append(
            {
                **s,
                "cases": {
                    c: {v: result(r, primary, better) for v, r in by.items()}
                    for c, by in s.get("cases", {}).items()
                },
            }
        )
    return out


def better_of(document: Document, suite: Document, key: str | None) -> str | None:
    d = (
        (suite.get("metrics") or {}).get(key)
        or (document.get("metrics") or {}).get(key)
        or {}
    )
    better: str | None = d.get("better", "lower")
    return better


def of_repetitions(
    result: Document, primary: str | None, better: str | None
) -> dict[str, float] | None:
    """The primary metric's median, worst, spread and noise (as aggregate
    gives them) from its every repetition, kept best first; None when they
    are not all kept."""
    values = (result.get("reps") or {}).get(primary) if primary else None
    if not values or len(values) < 2 or len(values) != result.get("repetitions"):
        return None
    best, median = values[0], statistics.median(values)
    return {
        "_median": median,
        "_worst": values[-1],
        "_spread": worse_by(values[-1], best, better),
        "_noise": worse_by(median, best, better),
    }


def fill(document: Document) -> Document:
    """What a document of the current version may lack, having been written
    before it was added."""
    meta = document.setdefault("meta", {})
    meta.setdefault("variant_order", list(meta.get("variants", {})))
    sizing = meta.get("sizing")
    if isinstance(sizing, dict) and isinstance(sizing.get("from"), str):
        # one run's id, before the cases of a run ran their own baselines'
        sizing["from"] = [sizing["from"]] if sizing["from"] else []
    for name, info in meta.setdefault("variants", {}).items():
        info.setdefault("base", name.split("[")[0])
        info.setdefault("cell", {})
    for key in ("suites", "disagreements", "skipped", "calibrated"):
        document.setdefault(key, [])
    document.setdefault("renamed", {})
    document["metrics"] = definitions(document.get("metrics") or {})
    for suite in document["suites"]:
        suite["metrics"] = definitions(suite.get("metrics") or {})
        primary = suite.get("primary")
        if not primary:
            continue
        better = better_of(document, suite, primary)
        for by in suite.get("cases", {}).values():
            for r in by.values():
                if (
                    isinstance(r, dict)
                    and "error" not in r
                    and primary + "_median" not in r
                ):
                    for k, v in (of_repetitions(r, primary, better) or {}).items():
                        r[primary + k] = v
    return document


def definitions(stored: dict[str, Document]) -> dict[str, Document]:
    """Metric definitions with the fields added since they were written: a
    default's min_events, and whether a unit is per operation ("/op", or
    "per OPERATION" once a suite named its operation)."""
    from .metrics import DEFAULTS

    out = {}
    for key, d in stored.items():
        if "min_events" not in d:
            default = next((m for m in DEFAULTS if m.key == key), None)
            unit = d.get("unit") or ""
            d = {
                **d,
                "min_events": default.min_events if default else None,
                "per_op": unit.endswith("/op")
                or (unit.startswith("per ") and unit != "per run"),
            }
        out[key] = d
    return out


def started(meta: Document) -> str:
    """When a run started, as runs sort: to the microsecond; an older
    run's stamp (its second) or date (its minute), which sorts before the
    runs started within it."""
    return str(meta.get("started") or meta.get("stamp") or meta.get("date", ""))


def key_of(document: Document) -> str:
    """What makes a run itself, wherever it was copied to: its id, else
    (an nbench that gave runs none) what it says of itself."""
    return document["meta"].get("id") or json.dumps(
        document["meta"], sort_keys=True, default=str
    )


class Store:
    """A reports directory, a history or an archive: its runs, oldest
    first."""

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self.archive = is_archive(self.directory)

    def files(self) -> list[Path]:
        """The files runs are read from."""
        if self.archive:
            return [self.directory] if self.directory.is_file() else []
        # run directories first: a run in both is read from its directory
        found = sorted(
            r
            for r in self.directory.glob("*/results.json")
            if not r.parent.is_symlink()
        )
        return found + sorted(self.directory.glob("*" + RUN_FILE))

    def signature(self) -> list[tuple[str, int]]:
        """What changes when its runs do (a reader reloads on it)."""
        return [(str(p), p.stat().st_mtime_ns) for p in self.files()]

    def listed(self, limit: int | None = None) -> list[tuple[Path | None, str]]:
        """Where each run is read from, oldest first, the last `limit`:
        (file, name), the file None and the name a member's in an archive
        (metas)."""
        return [(path, name) for path, name, _ in self.metas(limit)]

    def metas(
        self, limit: int | None = None
    ) -> list[tuple[Path | None, str, Document]]:
        """Each run's (file, name, meta), oldest first, the last `limit`.
        A run's place comes from its meta alone, without the rest of it:
        when it started, then its directory's or file's name. A run there
        twice (by its id) is there once, read from the first found (a run
        directory before a run file)."""
        # (when and name, what the run is, file, name, meta)
        found: list[tuple[tuple[str, str], str, Path | None, str, Document]] = []

        def add(meta: Document | None, path: Path | None, name: str) -> None:
            if meta is not None:
                ident = meta.get("id") or json.dumps(meta, sort_keys=True, default=str)
                found.append(((started(meta), name), ident, path, name, meta))

        if self.archive:
            if self.directory.is_file():
                with tarfile.open(self.directory, "r:*") as archive:
                    for member in archive:
                        if member.isfile() and member.name.endswith(".json"):
                            # a file member always has its contents
                            data = cast(IO[bytes], archive.extractfile(member)).read()
                            where = f"{self.directory}:{member.name}"
                            add(meta_of(data, where), None, member.name)
        else:
            for path in self.files():
                text = read(path)
                run = path.name == "results.json"
                add(
                    None if text is None else meta_of(text, path),
                    path,
                    path.parent.name if run else path.name,
                )
        first: dict[str, tuple[tuple[str, str], str, Path | None, str, Document]] = {}
        for item in found:
            first.setdefault(item[1], item)
        ordered = [
            (path, name, meta)
            for _, _, path, name, meta in sorted(
                first.values(), key=lambda item: item[:2]
            )
        ]
        return ordered[-limit:] if limit else ordered

    def documents(
        self, limit: int | None = None
    ) -> Iterator[tuple[Path | None, Document]]:
        """(directory, document) of every run, oldest first, the last
        `limit`, read one at a time: the directory of a run directory,
        None of a run file or an archive's run. An archive's runs are in
        the order of their names, so reading them in order reads it once
        more."""
        wanted = self.listed(limit)
        if not self.archive:
            for path, _ in wanted:
                document = None if path is None else load(path)
                if path is not None and document is not None:
                    run = path.name == "results.json"
                    yield (path.parent if run else None), document
        elif wanted:
            with tarfile.open(self.directory, "r:*") as archive:
                for _, name in wanted:
                    member = archive.extractfile(archive.getmember(name))
                    data = cast(IO[bytes], member).read()
                    document = parse(data, f"{self.directory}:{name}")
                    if document is not None:
                        yield None, document

    def runs(self, limit: int | None = None) -> list[tuple[Path | None, Document]]:
        """(directory, document) of every run (documents), together."""
        return list(self.documents(limit))

    def history(self, limit: int | None = None) -> History:
        """The runs as one model (model.History), the last `limit`: each
        document dropped once the model has it (a large project's runs
        together are many times the model)."""
        from .model import History

        return History.of(self.documents(limit))

    def import_runs(self, paths: Iterable[str | Path]) -> list[Path]:
        """Copies runs in: a run's directory or its results.json, a run
        file, a reports directory, a history or an archive (another
        machine's, a CI artifact's); a run from a file gets a directory of
        its own. A run already here (by its id) is left out. Returns the
        directories made."""
        from .history import name_of

        self.directory.mkdir(parents=True, exist_ok=True)
        have = {key_of(d) for _, d in self.runs()}
        made = []
        for path in map(Path, paths):
            found: list[tuple[Path | None, Document]]
            if path.name == "results.json" or (path / "results.json").exists():
                directory = path.parent if path.is_file() else path
                document = load(directory)
                found = [(directory, document)] if document is not None else []
            elif path.is_file() and not is_archive(path):
                document = load(path)
                found = [(None, document)] if document is not None else []
            else:
                found = Store(path).runs()
            for source, document in found:
                key = key_of(document)
                if key in have:
                    continue
                name = source.name if source else name_of(document)
                target = self.directory / name
                if target.exists():
                    machine = document["meta"].get("machine", "imported")
                    target = self.directory / f"{name}-{machine}"
                n = 2
                while target.exists():
                    target = self.directory / f"{name}-{n}"
                    n += 1
                if source:
                    shutil.copytree(source, target, symlinks=True)
                else:
                    target.mkdir()
                # in the form every run is kept in
                save(target / "results.json", document)
                have.add(key)
                made.append(target)
        return made
