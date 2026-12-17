#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""The explorer: one page of one run or of every run in a reports directory.

The page is built from explorer/ into explorer.html (npm run build) and carries
the packed dataset (dataset.py)."""

import os
from importlib import resources
from pathlib import Path

from .. import store
from ..model import History
from ..store import Store
from . import dataset

# the runs a page shows by default: a page opened from a file carries every
# run it shows, about 30 KB each
WINDOW = 200


def page(packed, project):
    """The built page (explorer/, npm run build) with the packed data in it."""
    template = resources.files(__package__).joinpath("explorer.html").read_text()
    title = f"{project} bench".strip().replace("<", "&lt;")
    return template.replace("__NBENCH_TITLE__", title).replace(
        "__NBENCH_DATA__", packed
    )


def write_run(out, document):
    """report.html of one run, linking to the reports directory's page when
    it is one of its runs."""
    out = Path(out)
    project = document["meta"].get("project", "")
    back = "../explorer.html" if document["meta"].get("explorer") else ""
    packed = dataset.build(
        History.of([(out, document)]), project, back, href=lambda _: "./"
    )
    path = out / "report.html"
    path.write_text(page(packed, project))
    return path


def export(path, limit=None):
    """The packed dataset of a run directory or a reports directory, for
    the page's development (explorer/public/fixtures)."""
    path = Path(path)
    found: list[tuple[Path | None, store.Document]]
    if (path / "results.json").exists():
        document = store.load(path)
        found = [(path, document)] if document else []
    else:
        found = Store(path).runs(limit)
    if not found:
        return None
    project = found[-1][1]["meta"].get("project", "")
    return dataset.build(History.of(found), project, href=lambda _: "")


def write_directory(directory, project="", limit=WINDOW, out=None):
    """explorer.html of the last `limit` runs (None: every one) of a
    reports directory, history or archive, into the directory (beside an
    archive) or `out`; None when it has none."""
    h = Store(directory).history(limit)
    if not h.runs:
        return None
    project = project or h.runs[-1].meta.get("project", "")
    out = (
        Path(out)
        if out
        else (
            Path(directory).parent if store.is_archive(directory) else Path(directory)
        )
        / "explorer.html"
    )

    def href(run_directory):
        # a run directory's reports, from the page; a run file has none
        if run_directory is None:
            return ""
        return os.path.relpath(run_directory, out.parent).replace(os.sep, "/") + "/"

    packed = dataset.build(h, project, href=href)
    out.write_text(page(packed, project))
    return out
