"""What a report records about the run: the project's commit, the host and
the artifacts compared."""

import datetime
import hashlib
import platform
import shutil
import subprocess
from pathlib import Path

from .topology import cpu_model


def git(root, *arguments):
    result = subprocess.run(["git", "-C", str(root), *arguments],
                            capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def describe(path):
    """Hash and, where the package manager knows it, the package of a file."""
    if not path or not Path(path).is_file():
        return {"sha256": "", "package": ""}
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    package = ""
    for query in (["rpm", "-qf", path], ["dpkg", "-S", path]):
        if shutil.which(query[0]):
            result = subprocess.run(query, capture_output=True, text=True)
            if result.returncode == 0 and result.stdout.strip():
                package = result.stdout.strip().splitlines()[0]
                break
    return {"sha256": digest, "package": package}


def host_meta(root, host):
    now = datetime.datetime.now()
    return {"date": f"{now:%Y-%m-%d %H:%M}", "stamp": f"{now:%Y-%m-%d-%H%M%S}",
            "commit": git(root, "rev-parse", "--short", "HEAD"),
            "dirty": bool(git(root, "status", "--porcelain",
                              "--untracked-files=no")),
            "cpu": cpu_model(), "cpu_count": len(host.allowed),
            "kernel": platform.release(),
            "cpus": ",".join(map(str, sorted(host.allowed)))}
