#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""What a report records about the run: the project's commit, the host and
the artifacts compared."""

import datetime
import hashlib
import os
import platform
import re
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


def relation(root, earlier, later):
    """How commit `earlier` stands to commit `later` in the repository at
    root: "the same commit", "N commits before it", or "not before it"
    (another line: its counts hold changes the later lacks, or lack its
    own); "" when it is not known (no repository, or a commit it lacks)."""
    if not earlier or not later:
        return ""
    if earlier.startswith(later) or later.startswith(earlier):
        return "the same commit"
    for commit in (earlier, later):
        if not git(root, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"):
            return ""
    ancestor = subprocess.run(
        ["git", "-C", str(root), "merge-base", "--is-ancestor", earlier, later],
        capture_output=True,
    )
    if ancestor.returncode != 0:
        return "not before it"
    count = git(root, "rev-list", "--count", f"{earlier}..{later}")
    return f"{count} commit{'' if count == '1' else 's'} before it"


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


def commit_url(remote):
    """Where a commit of a repository is shown: its remote's web address
    with {commit} for the commit (GitHub, GitLab, Gitea: /commit/;
    Bitbucket: /commits/); "" for a remote that is no web host's. Any
    credentials in the remote are left out."""
    remote = remote.strip()
    found = re.match(r"^(?:[\w.+-]+@)?([\w.-]+):(?!//)(.+?)(?:\.git)?/?$", remote)
    if found:  # git@host:owner/repo.git
        host, path = found.groups()
    else:
        found = re.match(
            r"^(?:https?|ssh|git)://(?:[^@/]+@)?([\w.-]+)(?::\d+)?/(.+?)(?:\.git)?/?$",
            remote,
        )
        if not found:
            return ""
        host, path = found.groups()
    if "." not in host:  # a local path (C:/repo), not a host
        return ""
    where = "commits" if "bitbucket" in host else "commit"
    return f"https://{host}/{path}/{where}/{{commit}}"


def host_meta(root, host, machine=None, tags=None, commit_link=None):
    now = datetime.datetime.now()
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch in ("HEAD", ""):
        branch = ci_branch()
    return {
        "id": uuid.uuid4().hex,
        "date": f"{now:%Y-%m-%d %H:%M}",
        "stamp": f"{now:%Y-%m-%d-%H%M%S}",
        # what orders the runs of one second (store.started)
        "started": f"{now:%Y-%m-%d-%H%M%S.%f}",
        "machine": machine_name(machine),
        "branch": "" if branch == "HEAD" else branch,
        "tags": dict(tags or {}),
        "commit": git(root, "rev-parse", "--short", "HEAD"),
        # where a commit is shown: the config's, else the remote's web page
        "commit_url": commit_link
        if commit_link is not None
        else commit_url(git(root, "remote", "get-url", "origin")),
        "dirty": bool(git(root, "status", "--porcelain", "--untracked-files=no")),
        "cpu": cpu_model(),
        "cpu_count": len(host.allowed),
        "kernel": platform.release(),
        "cpus": ",".join(map(str, sorted(host.allowed))),
    }
