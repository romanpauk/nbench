"""Where results live. Every reader (reports, the explorer, queries, the
agent interface) finds and loads runs here, and nowhere else, from any of:

    a reports directory   runs as directories, each with its results.json
                          (and its reports and raw output)
    a history             runs as files, RUN.json.zst (or .json.gz), each a
                          results.json alone: what CI keeps between builds
    an archive            a history in one file, HISTORY.tar.zst (or
                          .tar.gz): a CI artifact, compressed as one stream

A directory may hold both run directories and run files. history.py
writes histories and archives."""

import gzip
import io
import json
import math
import shutil
import statistics
import sys
import tarfile
from pathlib import Path

from .aggregate import worse_by

# The version of results.json that nbench writes. A change that only adds
# (a key, a metric, a field of a definition) keeps it: readers ignore what
# they do not know, and fill() gives older documents what they lack. A
# change of shape or meaning raises it, with a step in STEPS that brings a
# document of the version before to it; tests/schemas keeps a document of
# every version, which must load for good.
SCHEMA = 1

# version -> a function bringing a document of that version to the next
STEPS = {}

# significant digits a value is kept with: a hundred times finer than the
# least noise of any metric (0.1%); the digits past it are noise, which no
# compression shrinks
DIGITS = 6
# statistics of the primary metric that its repetitions give (fill)
OF_REPETITIONS = ("_median", "_worst", "_spread", "_noise")

# a run kept as a file, compressed; a history in one file
RUN_FILES = (".json.zst", ".json.gz")
ARCHIVES = (".tar.zst", ".tar.gz", ".tgz")

_warned = set()


def warn(where, text):
    if where not in _warned:
        _warned.add(where)
        print(f"nbench: {where}: {text}", file=sys.stderr)


def zstd():
    """The standard library's zstd (Python 3.14 and later), else None."""
    try:
        from compression import zstd as module
    except ImportError:
        return None
    return module


def compress(data):
    """(bytes, suffix): zstd where Python has it, else gzip."""
    module = zstd()
    if module:
        return module.compress(data, 19), ".zst"
    return gzip.compress(data, 9, mtime=0), ".gz"


def is_archive(path):
    return str(path).endswith(ARCHIVES)


def load(path):
    """The results document of a run's directory, its results.json or a run
    file (RUN.json.zst, RUN.json.gz), in the current shape; None when there
    is none, or it is not a results document nbench reads (one of a newer
    nbench, or compressed by a zstd this Python lacks, with a warning)."""
    path = Path(path)
    if path.is_dir():
        path = path / "results.json"
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if path.name.endswith(".zst"):
        module = zstd()
        if module is None:
            warn(path, "compressed with zstd, which Python reads from 3.14 "
                       "on; left out")
            return None
        data = module.decompress(data)
    elif path.name.endswith(".gz"):
        data = gzip.decompress(data)
    return parse(data, path)


def parse(data, where):
    try:
        document = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    version = document.get("schema") if isinstance(document, dict) else None
    if isinstance(version, int) and version > SCHEMA:
        warn(where, f"results of version {version}, written by a newer "
                    f"nbench (this one reads up to {SCHEMA}); left out: "
                    "update nbench")
    return upgrade(document)


def archived(path):
    """(name, document) of an archive's runs."""
    if str(path).endswith(".tar.zst") and zstd() is None:
        warn(path, "compressed with zstd, which Python reads from 3.14 on")
        return []
    found = []
    with tarfile.open(path, "r:*") as archive:
        for member in archive:
            if member.isfile() and member.name.endswith(".json"):
                document = parse(archive.extractfile(member).read(),
                                 f"{path}:{member.name}")
                if document is not None:
                    found.append((member.name, document))
    return found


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


def save(path, document):
    """Writes a results document as nbench keeps every run: compact, each
    value to DIGITS, without what its repetitions give. Returns the
    document as a reader loads it, for whatever is made of it now (its
    reports) to be what is made of it later."""
    text = json.dumps(kept(document), separators=(",", ":"), default=str)
    Path(path).write_text(text + "\n")
    return upgrade(json.loads(text))


def rounded(x):
    if isinstance(x, float) and math.isfinite(x):
        return float(f"{x:.{DIGITS}g}")
    if isinstance(x, list):
        return [rounded(v) for v in x]
    if isinstance(x, dict):
        return {k: rounded(v) for k, v in x.items()}
    return x


def kept(document):
    """A document as it is stored: results' values rounded, and the
    primary metric's statistics left out where its kept repetitions give
    them back (fill)."""
    def result(r, primary, better):
        if not isinstance(r, dict) or "error" in r:
            return r
        r = rounded(r)
        given = of_repetitions(r, primary, better)
        # values to their digits; fractions (spread, noise) of rounded
        # values to a thousandth of a percent
        if given and all(math.isclose(r.get(primary + k, math.nan), v,
                                      rel_tol=1e-5, abs_tol=1e-5 if k in (
                                          "_spread", "_noise") else 0)
                         for k, v in given.items()):
            r = {k: v for k, v in r.items()
                 if k not in {primary + k for k in given}}
        return r
    out = dict(document)
    out["suites"] = []
    for s in document.get("suites", []):
        primary = s.get("primary")
        better = better_of(document, s, primary)
        out["suites"].append({**s, "cases": {
            c: {v: result(r, primary, better) for v, r in by.items()}
            for c, by in s.get("cases", {}).items()}})
    return out


def better_of(document, suite, key):
    d = (suite.get("metrics") or {}).get(key) or \
        (document.get("metrics") or {}).get(key) or {}
    return d.get("better", "lower")


def of_repetitions(result, primary, better):
    """The primary metric's median, worst, spread and noise (as aggregate
    gives them) from its every repetition, kept best first; None when they
    are not all kept."""
    values = (result.get("reps") or {}).get(primary) if primary else None
    if not values or len(values) < 2 or \
            len(values) != result.get("repetitions"):
        return None
    best, median = values[0], statistics.median(values)
    return {"_median": median, "_worst": values[-1],
            "_spread": worse_by(values[-1], best, better),
            "_noise": worse_by(median, best, better)}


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
        primary = suite.get("primary")
        if not primary:
            continue
        better = better_of(document, suite, primary)
        for by in suite.get("cases", {}).values():
            for r in by.values():
                if isinstance(r, dict) and "error" not in r and \
                        primary + "_median" not in r:
                    for k, v in (of_repetitions(r, primary, better)
                                 or {}).items():
                        r[primary + k] = v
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
    """What makes a run itself, wherever it was copied to: its id, else
    (an nbench that gave runs none) what it says of itself."""
    return document["meta"].get("id") or json.dumps(
        document["meta"], sort_keys=True, default=str)


class Store:
    """A reports directory, a history or an archive: its runs, oldest
    first."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.archive = is_archive(self.directory)

    def files(self):
        """The files runs are read from."""
        if self.archive:
            return [self.directory] if self.directory.is_file() else []
        # run directories first: a run in both is read from its directory
        found = sorted(r for r in self.directory.glob("*/results.json")
                       if not r.parent.is_symlink())
        return found + sorted(p for suffix in RUN_FILES
                              for p in self.directory.glob("*" + suffix))

    def signature(self):
        """What changes when its runs do (a reader reloads on it)."""
        return [(str(p), p.stat().st_mtime_ns) for p in self.files()]

    def runs(self, limit=None):
        """(directory, document) of every run, oldest first: the directory
        of a run directory, None of a run file or an archive's run. A run
        there twice (by its id) is there once, a run directory before a
        run file; links (latest) are skipped."""
        # (directory, document, name): a run directory's or file's name
        # orders runs of the same second
        if self.archive:
            candidates = [(None, d, name) for name, d in (
                archived(self.directory) if self.directory.is_file()
                else [])]
        else:
            candidates = []
            for path in self.files():
                document = load(path)
                if document is None:
                    continue
                if path.name == "results.json":
                    candidates.append((path.parent, document,
                                       path.parent.name))
                else:
                    candidates.append((None, document, path.name))
        found, seen = [], set()
        for directory, document, name in candidates:
            key = key_of(directory, document)
            if key in seen:
                continue
            seen.add(key)
            found.append((directory, document, name))
        found.sort(key=lambda r: (r[1]["meta"].get("stamp")
                                  or r[1]["meta"].get("date", ""), r[2]))
        found = [(directory, document) for directory, document, _ in found]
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
                # in the form every run is kept in
                save(target / "results.json", document)
                have.add(key)
                made.append(target)
        return made
