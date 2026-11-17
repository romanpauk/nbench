"""Where results live: a reports directory of runs, each a directory with
its results.json. Every reader (reports, the explorer, queries, the agent
interface) finds and loads runs here, and nowhere else."""

import json
import shutil
import sys
from pathlib import Path

# The version of results.json that nbench writes. A change that only adds
# (a key, a metric, a field of a definition) keeps it: readers ignore what
# they do not know, and fill() gives older documents what they lack. A
# change of shape or meaning raises it, with a step in STEPS that brings a
# document of the version before to it; tests/schemas keeps a document of
# every version, which must load for good.
SCHEMA = 1

# version -> a function bringing a document of that version to the next
STEPS = {}

_warned = set()


def load(path):
    """The results document of a run's directory or its results.json, in
    the current shape; None when there is none, or it is not a results
    document nbench reads (one of a newer nbench is, with a warning)."""
    path = Path(path)
    if path.is_dir():
        path = path / "results.json"
    try:
        document = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    version = document.get("schema") if isinstance(document, dict) else None
    if isinstance(version, int) and version > SCHEMA and path not in _warned:
        _warned.add(path)
        print(f"nbench: {path} is of results version {version}, written by "
              f"a newer nbench (this one reads up to {SCHEMA}); left out: "
              "update nbench", file=sys.stderr)
    return upgrade(document)


def upgrade(document):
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


def fill(document):
    """What a document of the current version may lack, having been written
    before it was added."""
    meta = document.setdefault("meta", {})
    meta.setdefault("variant_order", list(meta.get("variants", {})))
    for name, info in meta.setdefault("variants", {}).items():
        info.setdefault("base", name.split("[")[0])
        info.setdefault("cell", {})
    for key in ("suites", "disagreements", "skipped"):
        document.setdefault(key, [])
    document.setdefault("renamed", {})
    document["metrics"] = definitions(document.get("metrics") or {})
    for suite in document["suites"]:
        suite["metrics"] = definitions(suite.get("metrics") or {})
    return document


def definitions(stored):
    """Metric definitions with the fields added since they were written: a
    default's min_events, and whether a unit is per operation ("/op", or
    "per OPERATION" once a suite named its operation)."""
    from .metrics import DEFAULTS
    out = {}
    for key, d in stored.items():
        if "min_events" not in d:
            default = next((m for m in DEFAULTS if m.key == key), None)
            unit = d.get("unit") or ""
            d = {**d, "min_events": default.min_events if default else None,
                 "per_op": unit.endswith("/op") or (
                     unit.startswith("per ") and unit != "per run")}
        out[key] = d
    return out


def key_of(directory, document):
    """What makes a run itself, whichever directory it was copied to."""
    return document["meta"].get("id") or str(Path(directory).resolve())


class Store:
    """A reports directory: its runs, oldest first."""

    def __init__(self, directory):
        self.directory = Path(directory)

    def runs(self, limit=None):
        """(directory, document) of every run, oldest first; a run copied
        twice is there once, and links (latest) are skipped."""
        found, seen = [], set()
        for results in self.directory.glob("*/results.json"):
            if results.parent.is_symlink():
                continue
            document = load(results)
            if document is None:
                continue
            key = key_of(results.parent, document)
            if key in seen:
                continue
            seen.add(key)
            found.append((results.parent, document))
        found.sort(key=lambda r: (r[1]["meta"].get("stamp")
                                  or r[1]["meta"].get("date", ""), r[0].name))
        return found[-limit:] if limit else found

    def history(self, limit=None):
        """The runs as one model (model.History)."""
        from .model import History
        return History.of(self.runs(limit))

    def import_runs(self, paths):
        """Copies runs in: a run's directory or its results.json, or a
        reports directory of runs (another machine's, a CI artifact's). A
        run already here (by its id) is left out. Returns the directories
        made."""
        self.directory.mkdir(parents=True, exist_ok=True)
        have = {key_of(p, d) for p, d in self.runs()}
        made = []
        for path in map(Path, paths):
            if path.is_file():
                sources = [path.parent]
            elif (path / "results.json").exists():
                sources = [path]
            else:
                sources = [p for p, _ in Store(path).runs()]
            for source in sources:
                document = load(source)
                if document is None:
                    continue
                key = document["meta"].get("id") or source.name
                if key in have:
                    continue
                target = self.directory / source.name
                if target.exists():
                    target = self.directory / (
                        f"{source.name}-"
                        f"{document['meta'].get('machine', 'imported')}")
                n = 2
                while target.exists():
                    target = self.directory / f"{source.name}-{n}"
                    n += 1
                shutil.copytree(source, target, symlinks=True)
                have.add(key)
                made.append(target)
        return made
