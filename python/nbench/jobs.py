#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Measurements started for someone else (an agent, through nbench mcp
--allow-run): nbench run or nbench ab in a process of their own, which
outlives whoever started them, kept in the reports directory's .jobs/.

    .jobs/ID/job.json   what was started, its state, how it ended
    .jobs/ID/log.txt    its output
    .jobs/ID/results.json   an ab's results (the next ab overwrites its own)

One job runs at a time: two measurements at once disturb each other. A
run's results land in the reports directory, where the questions of
query.py read them; an ab's are answered from its results.json.

    python -m nbench.jobs DIR   (the job's process) runs the command of
                                DIR/job.json and records how it ended"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import traceback
import uuid
from pathlib import Path

from .errors import NbenchError

JOBS = ".jobs"
TAIL = 30  # lines of a job's log in its answer


class JobError(NbenchError):
    """A job that cannot be started or found; the message says why."""


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Jobs:
    """The jobs of a project: its config, whose root they run in, and its
    reports directory, where they are kept."""

    def __init__(self, config):
        self.config = config
        self.root = Path(config.root)
        self.reports = self.root / config.reports
        self.directory = self.reports / JOBS

    # the record of a job ----------------------------------------------------

    def path(self, ident):
        found = self.directory / str(ident) / "job.json"
        if not found.is_file():
            raise JobError(
                f"no job {ident!r}"
                + (
                    "; there are " + ", ".join(j["id"] for j in self.all()[:5])
                    if self.all()
                    else ""
                )
            )
        return found

    def read(self, ident):
        job = json.loads(self.path(ident).read_text())
        if job["state"] == "running" and job.get("pid") and not alive(job["pid"]):
            job = self.update(ident, state="lost", finished=now())
        return job

    def update(self, ident, **changes):
        path = self.path(ident)
        job = {**json.loads(path.read_text()), **changes}
        write(path, job)
        return job

    def all(self):
        if not self.directory.is_dir():
            return []
        found = []
        for path in self.directory.glob("*/job.json"):
            try:
                found.append(json.loads(path.read_text()))
            except (OSError, json.JSONDecodeError):
                continue
        # by when each started, to the second, then (jobs of one second)
        # to the nanosecond, which a job recorded before has not
        return sorted(
            found, key=lambda j: (j["started"], j.get("created", 0)), reverse=True
        )

    def running(self):
        return next(
            (
                self.read(j["id"])
                for j in self.all()
                if j["state"] == "running" and self.read(j["id"])["state"] == "running"
            ),
            None,
        )

    # starting --------------------------------------------------------------

    def start(self, kind, arguments):
        """A job of nbench KIND ARGUMENTS, started."""
        busy = self.running()
        if busy:
            raise JobError(
                f"job {busy['id']} ({busy['kind']}, started "
                f"{busy['started']}) is still running: one "
                "measurement at a time; wait for it or cancel it"
            )
        ident = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        where = self.directory / ident
        where.mkdir(parents=True)
        command = [
            sys.executable,
            "-m",
            "nbench",
            kind,
            "-C",
            str(self.config.path),
            *arguments,
        ]
        job = {
            "id": ident,
            "kind": kind,
            "command": command[3:],
            "state": "running",
            "started": now(),
            # what orders the jobs of one second
            "created": time.time_ns(),
            "finished": None,
            "exit": None,
            "pid": None,
            "out": None,
            "run": None,
        }
        (where / "job.json").write_text(json.dumps(job, indent=1))
        # the same nbench as this one, whichever way it was found
        env = dict(os.environ)
        here = str(Path(__file__).resolve().parent.parent)
        env["PYTHONPATH"] = os.pathsep.join(
            [here] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
        )
        # through a process that starts the job's and ends: the job is no
        # child of this one (no zombie when it ends, however long this
        # one lives), and records its own pid
        with open(where / "log.txt", "w") as log:
            subprocess.run(
                [sys.executable, "-m", "nbench.jobs", "--detach", str(where)],
                cwd=self.root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
        for _ in range(100):
            job = json.loads((where / "job.json").read_text())
            if job["pid"]:
                return job
            time.sleep(0.05)
        raise JobError(f"job {ident} did not start; see {where / 'log.txt'}")

    def cancel(self, ident):
        job = self.read(ident)
        if job["state"] != "running":
            raise JobError(f"job {ident} is {job['state']}, not running")
        try:
            os.killpg(job["pid"], signal.SIGTERM)
        except ProcessLookupError:
            pass
        return self.update(ident, state="cancelled", finished=now())

    # answering -------------------------------------------------------------

    def answer(self, ident):
        """A job as an answer: its state and the end of its log; when a run
        has finished, its id (for the questions of query.py); when an ab
        has, each case under each variant."""
        job = self.read(ident)
        log = self.directory / ident / "log.txt"
        lines = log.read_text(errors="replace").splitlines() if log.exists() else []
        out = {
            k: job[k]
            for k in (
                "id",
                "kind",
                "command",
                "state",
                "started",
                "finished",
                "exit",
                "run",
            )
        }
        out["log"] = lines[-TAIL:]
        out["log_path"] = str(log)
        results = self.directory / ident / "results.json"
        if (
            job["kind"] == "ab"
            and job["state"] in ("done", "failed")
            and results.exists()
        ):
            from .query import QueryError, of_documents
            from .store import load

            document = load(results)
            q = of_documents([(results.parent, document)] if document else [])
            cases = []
            for s in q.h.suites:
                for c in s.cases:
                    try:
                        cases.append(q.case(s.name, c, run=0))
                    except QueryError:
                        continue
            out["cases"] = cases
        return out

    # the tools of nbench mcp --allow-run ---------------------------------

    def start_run(
        self,
        variants=None,
        suites=None,
        filter=None,
        quick=False,
        repetitions=None,
        reference=None,
        tags=None,
    ):
        """Starts nbench run in the background: every suite (or those
        matching `suites`) under the variants, each NAME=VALUE as the
        config's variant factory takes it (git:REF builds a commit; none:
        the config's default variants). Its results join the reports
        directory. It builds and runs the project's code and can take the
        machine for minutes to hours; one measurement runs at a time.
        Returns the job: poll job with its id; when it is done, ask changes
        or gaps of its run."""
        arguments = self.variant_arguments(variants or [])
        if suites:
            arguments += ["-s", suites]
        if filter:
            arguments += ["-f", filter]
        if quick:
            arguments.append("--quick")
        if repetitions:
            arguments += ["-r", str(int(repetitions))]
        if reference:
            arguments += ["--reference", reference]
        for tag in tags or []:
            if "=" not in tag:
                raise JobError(f"a tag is KEY=VALUE, not {tag!r}")
            arguments += ["--tag", tag]
        return self.answer(self.start("run", arguments)["id"])

    def start_ab(self, variants, cases, suites=None, repetitions=None):
        """Starts nbench ab in the background: chosen cases under two or
        more variants (NAME=VALUE each), one at a time and interleaved in
        one session, which is how a difference smaller than the host's
        drift between runs is told apart (explain gives the command's cases
        and repetitions). Returns the job: poll job with its id; when it is
        done it gives each case under each variant."""
        if len(variants) < 2:
            raise JobError("ab compares two or more variants")
        if not cases:
            raise JobError("ab needs the cases to run")
        arguments = ["-c", ";".join(cases), *self.variant_arguments(variants)]
        if suites:
            arguments += ["-s", suites]
        if repetitions:
            arguments += ["-r", str(int(repetitions))]
        return self.answer(self.start("ab", arguments)["id"])

    def job(self, id):
        """A job's state (running, done, failed, cancelled, lost), the end
        of its log, and when it is done: a run's id, to ask changes, gaps,
        case or trend of; an ab's cases under each variant."""
        return self.answer(id)

    def jobs(self):
        """Every job started, the latest first."""
        return {
            "jobs": [
                {
                    k: self.read(j["id"])[k]
                    for k in ("id", "kind", "state", "started", "finished", "run")
                }
                for j in self.all()
            ]
        }

    def cancel_job(self, id):
        """Stops a running job and what it started."""
        self.cancel(id)
        return self.answer(id)

    @staticmethod
    def variant_arguments(variants):
        arguments = []
        for v in variants:
            if "=" not in v:
                raise JobError(f"a variant is NAME=VALUE, not {v!r}")
            arguments += ["-v", v]
        return arguments


def measure(command):
    """Runs nbench run or ab in this process, its output going to the
    log: (exit status, the run's directory, None when it made none)."""
    from . import cli

    try:
        args = cli.parser().parse_args(command)
        done = cli.MEASURES[args.command](args)
        return done.status, done.run.out
    except NbenchError as error:
        return cli.failed(error), None
    except SystemExit as error:  # arguments it does not take
        return error.code if isinstance(error.code, int) else 2, None
    except Exception:
        traceback.print_exc()
        return 1, None
    finally:
        sys.stdout.flush()
        sys.stderr.flush()


def finish(where):
    """The job's own process: runs its command, then records how it ended,
    where its results are, and for an ab keeps them."""
    path = where / "job.json"
    job = {**json.loads(path.read_text()), "pid": os.getpid()}
    write(path, job)
    status, out = measure(job["command"])
    run = None
    if out is not None and (out / "results.json").exists():
        document = json.loads((out / "results.json").read_text())
        run = document["meta"].get("id")
        if job["kind"] == "ab":
            shutil.copy(out / "results.json", where / "results.json")
    job = {**json.loads(path.read_text())}
    if job["state"] == "running":  # not cancelled meanwhile
        # done when it wrote its results, whatever failed among its cases
        # (the exit status says whether something did)
        job.update(
            state="done" if run else "failed",
            exit=status,
            finished=now(),
            out=str(out) if out else None,
            run=run if job["kind"] == "run" else None,
        )
        write(path, job)


def write(path, job):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(job, indent=1))
    temporary.replace(path)


if __name__ == "__main__":
    if sys.argv[1] == "--detach":
        # the job's process in a session of its own (cancel stops all of
        # it), this one gone at once
        subprocess.Popen(
            [sys.executable, "-m", "nbench.jobs", sys.argv[2]],
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    else:
        finish(Path(sys.argv[1]))
