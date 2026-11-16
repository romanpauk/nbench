"""The explorer: one page of one run or of every run in a reports directory.

The page is built from web/ into explorer.html (npm run build) and carries
the packed dataset (dataset.py)."""

import json
import shutil
from importlib import resources
from pathlib import Path

from . import dataset


def runs(directory):
    """(directory, document) of every run under a reports directory, oldest
    first; latest, a link to one of them, is skipped."""
    found, seen = [], set()
    for results in Path(directory).glob("*/results.json"):
        if results.parent.is_symlink():
            continue
        document = load(results)
        if document is None:
            continue
        key = document["meta"].get("id") or str(results.resolve())
        if key in seen:
            continue
        seen.add(key)
        found.append((results.parent, document))
    found.sort(key=lambda r: (r[1]["meta"].get("stamp")
                              or r[1]["meta"].get("date", ""), r[0].name))
    return found


def load(path):
    try:
        document = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return document if document.get("schema") == 1 else None


def page(packed, project):
    """The built page (web/, npm run build) with the packed data in it."""
    template = resources.files(__package__).joinpath("explorer.html").read_text()
    title = f"{project} bench".strip().replace("<", "&lt;")
    return (template.replace("__NBENCH_TITLE__", title)
            .replace("__NBENCH_DATA__", packed))


def write_run(out, document):
    """report.html of one run, linking to the reports directory's page when
    it is one of its runs."""
    out = Path(out)
    project = document["meta"].get("project", "")
    back = "../explorer.html" if document["meta"].get("explorer") else ""
    packed = dataset.build([(out, document)], project, back,
                           href=lambda directory: "./")
    path = out / "report.html"
    path.write_text(page(packed, project))
    return path


def export(path, limit=None):
    """The packed dataset of a run directory or a reports directory, for
    the page's development (web/fixtures)."""
    path = Path(path)
    if (path / "results.json").exists():
        found = [(path, load(path / "results.json"))]
    else:
        found = runs(path)[-limit:] if limit else runs(path)
    if not found:
        return None
    project = found[-1][1]["meta"].get("project", "")
    return dataset.build(found, project, href=lambda directory: "")


def import_runs(paths, directory):
    """Copies runs into a reports directory: a run's directory or its
    results.json, or a reports directory of runs (another machine's, a CI
    artifact's). A run already there (by its id) is left out. Returns the
    directories made."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    have = {d["meta"].get("id") or p.name for p, d in runs(directory)}
    made = []
    for path in map(Path, paths):
        if path.is_file():
            sources = [path.parent]
        elif (path / "results.json").exists():
            sources = [path]
        else:
            sources = [p for p, _ in runs(path)]
        for source in sources:
            document = load(source / "results.json")
            if document is None:
                continue
            key = document["meta"].get("id") or source.name
            if key in have:
                continue
            target = directory / source.name
            if target.exists():
                target = directory / (f"{source.name}-"
                                      f"{document['meta'].get('machine', 'imported')}")
            n = 2
            while target.exists():
                target = directory / f"{source.name}-{n}"
                n += 1
            shutil.copytree(source, target, symlinks=True)
            have.add(key)
            made.append(target)
    return made


def write_directory(directory, project="", limit=None):
    """explorer.html of every run in a reports directory (the last `limit`);
    None when it has none."""
    found = runs(directory)
    if limit:
        found = found[-limit:]
    if not found:
        return None
    project = project or found[-1][1]["meta"].get("project", "")
    packed = dataset.build(found, project,
                           href=lambda directory: f"{directory.name}/")
    out = Path(directory) / "explorer.html"
    out.write_text(page(packed, project))
    return out
