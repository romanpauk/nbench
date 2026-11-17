"""What a report records about the run: the project's commit, the host and
the artifacts compared."""

import datetime
import hashlib
import os
import platform
import shutil
import subprocess
import uuid
from pathlib import Path

from .topology import cpu_model


def git(root, *arguments):
    result = subprocess.run(
        ["git", "-C", str(root), *arguments], capture_output=True, text=True
    )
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


def machine_name(configured=None):
    """What the run calls its machine: --machine, the config's, NBENCH_MACHINE,
    else the host's short name."""
    return (
        configured
        or os.environ.get("NBENCH_MACHINE")
        or platform.node().split(".")[0]
        or "unknown"
    )


def ci_branch():
    """The branch a CI build is of, where its checkout has none (a detached
    commit): a pull request's own branch, else the branch pushed."""
    env = os.environ
    if env.get("GITHUB_ACTIONS"):
        return env.get("GITHUB_HEAD_REF") or (
            env.get("GITHUB_REF_NAME", "")
            if env.get("GITHUB_REF", "").startswith("refs/heads/")
            else ""
        )
    return (
        env.get("CI_MERGE_REQUEST_SOURCE_BRANCH_NAME")  # GitLab
        or env.get("CI_COMMIT_BRANCH")
        or ""
    )


def host_meta(root, host, machine=None, tags=None):
    now = datetime.datetime.now()
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch in ("HEAD", ""):
        branch = ci_branch()
    return {
        "id": uuid.uuid4().hex,
        "date": f"{now:%Y-%m-%d %H:%M}",
        "stamp": f"{now:%Y-%m-%d-%H%M%S}",
        "machine": machine_name(machine),
        "branch": "" if branch == "HEAD" else branch,
        "tags": dict(tags or {}),
        "commit": git(root, "rev-parse", "--short", "HEAD"),
        "dirty": bool(git(root, "status", "--porcelain", "--untracked-files=no")),
        "cpu": cpu_model(),
        "cpu_count": len(host.allowed),
        "kernel": platform.release(),
        "cpus": ",".join(map(str, sorted(host.allowed))),
    }
