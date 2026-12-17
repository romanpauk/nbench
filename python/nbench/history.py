#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Histories: the runs kept between builds, as CI keeps them (store.py reads
them; README, CI).

    a history    a directory of run files, RUN.json.zst each: a run's
                 results.json alone, kept small (store.kept); run
                 directories may sit beside them
    an archive   a history in one file, HISTORY.tar.zst: a CI artifact.
                 Its runs are compressed as one stream, which shares what
                 runs repeat (keys, cases, variants): about half the size
                 of the run files.

Runs are known by their ids, so adding a run twice, or merging histories
that share runs, keeps each once."""

import hashlib
import io
import json
import os
import tarfile
from collections.abc import Collection, Iterable
from compression import zstd
from datetime import datetime, timedelta
from pathlib import Path

from . import store
from .errors import NbenchError
from .store import Document


class HistoryError(NbenchError):
    """A history that cannot be read or written; the message says why."""


def name_of(document: Document) -> str:
    """A run's file name, without its suffix: its time, then its id (an
    archive's runs are in the order of their names)."""
    meta = document["meta"]
    stamp = store.started(meta).replace(" ", "-").replace(":", "")
    # a run of an nbench that gave runs no id: a hash of what it is
    ident = (
        meta.get("id") or hashlib.sha256(store.key_of(document).encode()).hexdigest()
    )
    return f"{stamp}-{ident[:12]}".strip("-")


def stored(document: Document) -> bytes:
    """A run's results.json as every run is kept."""
    return json.dumps(store.kept(document), separators=(",", ":"), default=str).encode()


def runs_of(path: str | Path) -> list[tuple[Path | None, Document]]:
    """(directory, document) of the runs of a run directory, a results.json
    or run file, a reports directory, a history or an archive."""
    path = Path(path)
    if path.is_file() and not store.is_archive(path):
        document = store.load(path)
        return [(None, document)] if document is not None else []
    if (path / "results.json").exists():
        document = store.load(path)
        return [(path, document)] if document is not None else []
    if not path.exists():
        raise HistoryError(f"{path}: no such file or directory")
    return store.Store(path).runs()


def add(sources: Iterable[str | Path], to: str | Path) -> list[Document]:
    """Adds the runs of sources (anything runs_of reads) that `to` (a
    history or an archive, made when there is none) has not; returns the
    documents added."""
    to = Path(to)
    if ".tar" in to.name and not store.is_archive(to):
        raise HistoryError(f"{to}: an archive is {store.ARCHIVE}")
    existing = store.Store(to).runs() if to.exists() else []
    have = {store.key_of(doc) for _, doc in existing}
    added = []
    for source in sources:
        for _, document in runs_of(source):
            key = store.key_of(document)
            if key not in have:
                have.add(key)
                added.append(document)
    if store.is_archive(to):
        if added or not to.exists():
            write_archive(to, [doc for _, doc in existing] + added)
    else:
        to.mkdir(parents=True, exist_ok=True)
        for document in added:
            write(
                to / (name_of(document) + store.RUN_FILE),
                zstd.compress(stored(document), 19),
            )
    return added


def write_archive(path: str | Path, documents: Iterable[Document]) -> None:
    """An archive of documents, written whole (atomically)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    named = sorted((name_of(d), d) for d in documents)
    # typeshed's open has no level for zst, which tarfile takes
    with tarfile.open(temporary, "w:zst", level=19) as archive:  # type: ignore[call-overload]
        for name, document in named:
            data = stored(document)
            info = tarfile.TarInfo(f"{name}.json")
            info.size, info.mode, info.mtime = len(data), 0o644, 0
            archive.addfile(info, io.BytesIO(data))
    temporary.replace(path)


def write(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def when(document: Document) -> datetime | None:
    meta = document["meta"]
    for text, form in (
        (meta.get("stamp"), "%Y-%m-%d-%H%M%S"),
        (meta.get("date"), "%Y-%m-%d %H:%M"),
    ):
        try:
            return datetime.strptime(text or "", form)
        except ValueError:
            continue
    return None


def prune(
    path: str | Path,
    days: float | None = None,
    keep: Collection[str] = (),
    runs: int | None = None,
    now: datetime | None = None,
) -> list[Document]:
    """Leaves out of a history or an archive the runs older than `days`,
    except those of the branches in `keep`, then the oldest beyond `runs`.
    Run directories are left alone (they are a reports directory's, not a
    history's). Returns the documents left out."""
    path = Path(path)
    found = store.Store(path).runs()
    now = now or datetime.now()
    dropped = []
    if days is not None:
        limit = now - timedelta(days=days)
        dropped = [
            d
            for _, d in found
            if d["meta"].get("branch") not in keep
            and (at := when(d)) is not None
            and at < limit
        ]
    left = [d for _, d in found if not any(d is x for x in dropped)]
    if runs is not None and len(left) > runs:
        dropped += left[: len(left) - runs]
        left = left[len(left) - runs :]
    if not dropped:
        return []
    if store.is_archive(path):
        write_archive(path, left)
        return dropped
    gone = {store.key_of(d) for d in dropped}
    removed = []
    for file in store.Store(path).files():
        if file.name == "results.json":
            continue
        document = store.load(file)
        if document is not None and store.key_of(document) in gone:
            os.remove(file)
            removed.append(document)
    return removed
