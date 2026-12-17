#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Runs jobs pinned to the host's cores, side by side where they do not
disturb each other."""

import os
import platform
import shutil
import signal
import subprocess
import time
from typing import Any

from .scale import quantity


class Job:
    """One run of one case under one variant.

    placement  "core": one physical core beside other such jobs; "group": a
               whole last-level cache group; "alone": the machine
    resources  names no two running jobs share (a GPU)
    part       which of a run's `parts` passes it is (perf events in groups)
    timeout    seconds after which it is killed, None for never
    memory     bytes it may use, in a cgroup of its own, None for no limit
    pin        the flag by which the program pins itself to the CPUs that
               follow it, in place of taskset and setarch -R, which do not
               reach it (a Windows program run from WSL); None: they pin it
    """

    def __init__(
        self,
        suite,
        case,
        variant,
        repetition,
        argv,
        env,
        parse,
        raw,
        threads=1,
        placement="core",
        resources=(),
        part=0,
        parts=1,
        timeout=None,
        memory=None,
        pin=None,
    ):
        self.suite, self.case, self.variant = suite, case, variant
        self.repetition, self.part, self.parts = repetition, part, parts
        self.argv, self.env, self.parse, self.raw = argv, env, parse, raw
        self.threads, self.placement = threads, placement
        self.resources = frozenset(resources)
        self.timeout, self.memory, self.pin = timeout, memory, pin


def prefix(cpus):
    command = ["taskset", "-c", cpus] if shutil.which("taskset") else []
    if shutil.which("setarch"):
        command += ["setarch", platform.machine(), "-R"]
    return command


# Runs the command in its scope's cgroup, then writes the cgroup's memory
# events (oom_kill: how many of its processes the limit killed) to $1, and
# ends as the command did, by its signal too.
WRAPPER = (
    'e=$1; shift; "$@"; s=$?; '
    "read -r l < /proc/self/cgroup; "
    'cat "/sys/fs/cgroup${l#0::}/memory.events" > "$e" 2>/dev/null; '
    "if [ $s -gt 128 ] && [ $s -lt 160 ]; then kill -$((s - 128)) $$; fi; "
    "exit $s"
)


def scope(memory, events, expand=True):
    """The command that runs what follows in a systemd scope of the user's
    manager, its memory (swap included) at most `memory` bytes. systemd
    254 and later expand $ in it unless told not to: `expand` is whether
    systemd-run takes --expand-environment."""
    return [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        *(["--expand-environment=no"] if expand else []),
        "-p",
        f"MemoryMax={memory}",
        "-p",
        "MemorySwapMax=0",
        # the wrapper outlives a process the limit kills, to say so
        "-p",
        "OOMPolicy=continue",
        "--",
        "sh",
        "-c",
        WRAPPER,
        "nbench",
        str(events),
    ]


def memory_limits():
    """How a run's memory is limited here: (True, expand) when
    systemd-run starts a scope with the memory controller, else (False,
    why not)."""
    if not shutil.which("systemd-run"):
        return False, "no systemd-run"
    probe = 'read -r l < /proc/self/cgroup; cat "/sys/fs/cgroup${l#0::}/memory.max"'
    why = ""
    for expand in (True, False):
        command = [*scope(1 << 30, os.devnull, expand)[:-5], "sh", "-c", probe]
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as error:
            return False, str(error)
        if done.returncode == 0 and done.stdout.strip() == str(1 << 30):
            return True, expand
        lines = done.stderr.strip().splitlines()
        why = lines[-1] if lines else f"exit {done.returncode}"
    return False, f"systemd-run --user --scope: {why}"


def killed(events):
    """Whether a memory limit killed a process of the run, by the memory
    events the wrapper wrote."""
    try:
        text = events.read_text()
    except OSError:
        return False
    counts = dict(line.split() for line in text.splitlines() if len(line.split()) == 2)
    return int(counts.get("oom_kill", 0)) > 0


def stop(process):
    """Kill a run and every process it started (its own session)."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def schedule(phases, host, serial, progress, expand=True):
    """Run each phase's jobs, one phase after another, in the order given.

    A core job takes a physical core, its first CPU, beside other core jobs,
    at most half the cores of a cache group at once so that neighbours leave
    it some cache and memory bandwidth. A group job takes a whole cache group,
    so its threads share that cache and no other job runs there. An alone
    job, and one with more threads than a group, gets the machine. Serial
    runs one job at a time, pinned to the first cores. A job is pinned with
    taskset, address randomization off (setarch -R); one whose program pins
    itself (Job.pin) is given its CPUs by that flag instead. progress(job,
    metrics) is called as each job ends.

    A job runs in a session of its own: one still running after its timeout
    is killed with every process it started, and so is every job when the
    schedule is interrupted. A job with a memory limit runs in a systemd
    scope with that limit (`expand`: see scope())."""
    running: list[Any] = []
    try:
        run_phases(phases, host, serial, progress, expand, running)
    finally:
        for _job, process, *_ in running:
            stop(process)
            process.wait()


def run_phases(phases, host, serial, progress, expand, running):
    cores, groups, order = host.cores, host.groups, host.order
    for jobs in phases:
        pending = list(jobs)
        free_cores = set(range(len(cores)))
        held: set[Any] = set()
        while pending or running:
            while pending:
                job = pending[0]
                if job.resources & held:
                    break
                whole = serial or job.placement == "alone" or job.threads > host.widest
                if whole:
                    if running:
                        break
                    taken = set(free_cores)
                    cpus = (
                        order
                        if job.threads > len(cores)
                        else order[1:2] or order[:1]
                        if job.threads == 1
                        else order[: job.threads]
                    )
                elif job.placement == "core" and job.threads == 1:
                    busy = [len(set(g) - free_cores) for g in groups]
                    single = [
                        k
                        for gi, g in enumerate(groups)
                        if busy[gi] < (len(g) + 1) // 2
                        for k in g[::2]
                        if k in free_cores
                    ]
                    if not single:
                        break
                    taken = {single[0]}
                    cpus = [cores[single[0]][0]]
                else:
                    whole_free = [g for g in groups if set(g) <= free_cores]
                    if not whole_free:
                        break
                    g = whole_free[0]
                    taken = set(g)
                    cpus = [cores[k][0] for k in g[: max(job.threads, 1)]]
                pending.pop(0)
                free_cores -= taken
                held |= job.resources
                job.raw.parent.mkdir(parents=True, exist_ok=True)
                errors = job.raw.with_name(job.raw.name + ".stderr")
                events = job.raw.with_name(job.raw.name + ".memory")
                guard = scope(job.memory, events, expand) if job.memory else []
                listed = ",".join(map(str, cpus))
                command = (
                    [*job.argv, job.pin, listed]
                    if job.pin
                    else prefix(listed) + job.argv
                )
                # the process's own files, closed when it ends (below)
                out = open(job.raw, "w")  # noqa: SIM115
                err = open(errors, "w")  # noqa: SIM115
                try:
                    process = subprocess.Popen(
                        guard + command,
                        env=job.env,
                        stdout=out,
                        stderr=err,
                        start_new_session=True,
                    )
                except OSError as error:
                    out.close()
                    err.close()
                    free_cores |= taken
                    held -= job.resources
                    progress(job, {"error": str(error)})
                    continue
                deadline = time.monotonic() + job.timeout if job.timeout else None
                running.append(
                    (job, process, taken, (out, err, errors, events), deadline)
                )
            time.sleep(0.005)
            for entry in list(running):
                job, process, taken, (out, err, errors, events), deadline = entry
                late = deadline is not None and time.monotonic() > deadline
                if process.poll() is None:
                    if not late:
                        continue
                    stop(process)
                    process.wait()
                running.remove(entry)
                free_cores |= taken
                held -= job.resources
                out.close()
                err.close()
                stdout = job.raw.read_text(errors="replace")
                stderr = errors.read_text(errors="replace")
                errors.unlink()
                over = job.memory is not None and killed(events)
                events.unlink(missing_ok=True)
                if late:
                    failure = f"timed out after {job.timeout:g} s"
                elif over:
                    failure = f"over the memory limit of {quantity(job.memory, 'B')}"
                else:
                    failure = None
                with open(job.raw, "a") as file:
                    file.write("\n--- stderr\n" + stderr)
                    if failure:
                        file.write(f"\n--- killed: {failure}\n")
                progress(
                    job,
                    {"error": failure}
                    if failure
                    else job.parse(stdout, stderr, process.returncode),
                )
