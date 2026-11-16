"""report.md and report.html from a results document."""

import json
from importlib import resources
from pathlib import Path

from . import markdown


def html(document):
    page = resources.files(__package__).joinpath("page.html").read_text()
    data = json.dumps(document, separators=(",", ":"), default=str)
    data = data.replace("</", "<\\/")
    title = f"{document['meta'].get('project', '')} bench".strip()
    return (page.replace("__TITLE__", title.replace("<", "&lt;"))
            .replace("__DATA__", data))


def write(out, document, threshold=None):
    out = Path(out)
    (out / "report.md").write_text(markdown.render(document, threshold))
    (out / "report.html").write_text(html(document))
    return out / "report.md", out / "report.html"


def load(path):
    """A results document from results.json or the report directory."""
    path = Path(path)
    if path.is_dir():
        path = path / "results.json"
    return json.loads(path.read_text())
