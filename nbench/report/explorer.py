"""The explorer: one page of one run or of every run in a reports directory.

The page is built from web/ into explorer.html (npm run build) and carries
the packed dataset (dataset.py)."""

from importlib import resources
from pathlib import Path

from .. import store
from ..model import History
from ..store import Store
from . import dataset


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
    packed = dataset.build(History.of([(out, document)]), project, back,
                           href=lambda directory: "./")
    path = out / "report.html"
    path.write_text(page(packed, project))
    return path


def export(path, limit=None):
    """The packed dataset of a run directory or a reports directory, for
    the page's development (web/public/fixtures)."""
    path = Path(path)
    if (path / "results.json").exists():
        found = [(path, store.load(path))]
    else:
        found = Store(path).runs(limit)
    if not found:
        return None
    project = found[-1][1]["meta"].get("project", "")
    return dataset.build(History.of(found), project,
                         href=lambda directory: "")


def write_directory(directory, project="", limit=None):
    """explorer.html of every run in a reports directory (the last `limit`);
    None when it has none."""
    found = Store(directory).runs(limit)
    if not found:
        return None
    project = project or found[-1][1]["meta"].get("project", "")
    packed = dataset.build(History.of(found), project,
                           href=lambda directory: f"{directory.name}/")
    out = Path(directory) / "explorer.html"
    out.write_text(page(packed, project))
    return out
