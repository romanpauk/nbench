#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""report.md and report.html of a run, and the explorer of a reports
directory."""

from pathlib import Path

from .. import store
from ..errors import NbenchError
from . import explorer, markdown


def write(out, document, threshold=None):
    """report.md and report.html (the explorer of this one run)."""
    out = Path(out)
    (out / "report.md").write_text(markdown.render(document, threshold))
    return out / "report.md", explorer.write_run(out, document)


def load(path):
    """A results document from results.json or the report directory."""
    document = store.load(path)
    if document is None:
        raise NbenchError(f"no results in {path}")
    return document
