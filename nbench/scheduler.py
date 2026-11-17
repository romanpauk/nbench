"""Runs jobs pinned to the host's cores, side by side where they do not
disturb each other."""

import platform
import shutil
import subprocess
import time
from typing import Any


class Job:
    """One run of one case under one variant.

    placement  "core": one physical core beside other such jobs; "group": a
               whole last-level cache group; "alone": the machine
    resources  names no two running jobs share (a GPU)
    part       which of a run's `parts` passes it is (perf events in groups)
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
    ):
        self.suite, self.case, self.variant = suite, case, variant
        self.repetition, self.part, self.parts = repetition, part, parts
        self.argv, self.env, self.parse, self.raw = argv, env, parse, raw
        self.threads, self.placement = threads, placement
        self.resources = frozenset(resources)


def prefix(cpus):
    command = ["taskset", "-c", cpus] if shutil.which("taskset") else []
    if shutil.which("setarch"):
        command += ["setarch", platform.machine(), "-R"]
    return command


def schedule(phases, host, serial, progress):
    """Run each phase's jobs, one phase after another, in the order given.

    A core job takes a physical core, its first CPU, beside other core jobs,
    at most half the cores of a cache group at once so that neighbours leave
    it some cache and memory bandwidth. A group job takes a whole cache group,
    so its threads share that cache and no other job runs there. An alone
    job, and one with more threads than a group, gets the machine. Serial
    runs one job at a time, pinned to the first cores. progress(job, metrics)
    is called as each job ends."""
    cores, groups, order = host.cores, host.groups, host.order
    for jobs in phases:
        pending = list(jobs)
        running: list[Any] = []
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
                # the process's own files, closed when it ends (below)
                out = open(job.raw, "w")  # noqa: SIM115
                err = open(errors, "w")  # noqa: SIM115
                try:
                    process = subprocess.Popen(
                        prefix(",".join(map(str, cpus))) + job.argv,
                        env=job.env,
                        stdout=out,
                        stderr=err,
                    )
                except OSError as error:
                    out.close()
                    err.close()
                    free_cores |= taken
                    held -= job.resources
                    progress(job, {"error": str(error)})
                    continue
                running.append((job, process, taken, (out, err, errors)))
            time.sleep(0.005)
            for entry in list(running):
                job, process, taken, (out, err, errors) = entry
                if process.poll() is None:
                    continue
                running.remove(entry)
                free_cores |= taken
                held -= job.resources
                out.close()
                err.close()
                stdout = job.raw.read_text(errors="replace")
                stderr = errors.read_text(errors="replace")
                errors.unlink()
                with open(job.raw, "a") as file:
                    file.write("\n--- stderr\n" + stderr)
                progress(job, job.parse(stdout, stderr, process.returncode))
