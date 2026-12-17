#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""How long a case runs: the limits the command line, a suite and the config
set, the budget of a run, repetitions in one process, and the harness's
calibration within the loop (NBENCH_EXAMPLE, when set, is the example
harness program; NBENCH_PROTOCOL, else the program beside it, the program of
cpp/tests/protocol.cpp; their Windows builds, in windows/ beside them, where
this host runs them)."""

import json
import os
import resource
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from nbench import Command, Config, Native, parsers
from nbench.runner import scheduled_runs
from nbench.settings import Settings
from nbench.suites import Case, fraction
from support import windows_program


def settings_of(forced=None, **config):
    """The settings of a run of a config made of `config`, the command
    line setting `forced`."""
    return Settings.of(Config(**config), limits=forced)


def run_of(forced=None, **config):
    """What argv reads of a run: its settings, and templates expanded."""
    return SimpleNamespace(
        settings=settings_of(forced, **config), expand=lambda text, _variant: text
    )


class Limits(unittest.TestCase):
    def test_command_line_replaces_suite_replaces_config(self):
        suite = Native("s", "prog", min_time="0.5s", stable="5%", max_wall="2s")
        case = Case("c")
        limits = suite.limits_of(case, settings_of(stable="1%", min_iterations=10))
        self.assertEqual(limits["min_time"], 0.5)
        self.assertEqual(limits["stable"], 0.05)
        self.assertEqual(limits["max_wall"], 2.0)
        self.assertEqual(limits["min_iterations"], 10)
        forced = suite.limits_of(
            case, settings_of({"min_time": "5ms", "stable": "2%", "iterations": 7})
        )
        self.assertEqual(forced["min_time"], 0.005)
        self.assertEqual(forced["stable"], 0.02)
        self.assertEqual(forced["iterations"], 7)
        # a minimum time of (full, quick); repetitions in one process
        timed = Native("s", "prog", min_time={"^c$": ("1s", "2ms")})
        quick = Settings.of(Config(), quick=True)
        self.assertEqual(timed.limits_of(case, quick)["min_time"], 0.002)
        self.assertEqual(timed.limits_of(Case("d"), quick)["min_time"], 0.1)
        self.assertEqual(quick.repetitions, Config().quick_repetitions)
        self.assertFalse(suite.in_process_of(quick))
        self.assertTrue(suite.in_process_of(settings_of({"in_process": True})))
        # a native program runs them all in one process; a command one each
        together = Settings.of(Config(repetitions=3), limits={"in_process": True})
        self.assertEqual(suite.together(together), 3)
        self.assertEqual(Command("c", "true").together(together), 1)
        self.assertEqual(suite.together(settings_of()), 1)

    def test_native_arguments(self):
        suite = Native("s", "prog")
        run = run_of(
            {
                "min_time": "1ms",
                "max_wall": "10ms",
                "min_iterations": 64,
                "stable": "2%",
            }
        )
        argv = suite.argv(Case("c"), None, run, 0, 3)
        self.assertEqual(argv[:5], ["prog", "--run", "c", "--min-time-ns", "1000000"])
        for pair in (
            ["--max-wall-ns", "10000000"],
            ["--min-iterations", "64"],
            ["--stable-ppm", "20000"],
            ["--repetitions", "3"],
        ):
            index = argv.index(pair[0])
            self.assertEqual(argv[index : index + 2], pair)

    def test_native_arguments_fine_stable_default_wall_fixed_iterations(self):
        suite = Native("s", "prog")
        run = run_of({"min_time": "2ms", "stable": 0.001})
        argv = suite.argv(Case("c"), None, run)
        index = argv.index("--stable-ppm")
        self.assertEqual(argv[index + 1], "1000")
        # nbench owns the default wall time: ten times the minimum time
        index = argv.index("--max-wall-ns")
        self.assertEqual(argv[index + 1], "20000000")
        # with fixed iterations no limit means anything
        run = run_of({"stable": "2%", "iterations": 50, "min_iterations": 5})
        argv = suite.argv(Case("c"), None, run)
        self.assertEqual(argv, ["prog", "--run", "c", "--iterations", "50"])

    def test_fraction(self):
        self.assertEqual(fraction("2%"), 0.02)
        self.assertEqual(fraction(0.5), 0.5)

    def test_budget_divides_among_runs(self):
        plans: Any = [
            SimpleNamespace(
                suite=Native("s", "prog"), cases=[Case("a")] * 10, variants=["x", "y"]
            )
        ]
        settings = Settings.of(Config(repetitions=2), budget=4.0)
        runs = scheduled_runs(plans, settings)
        self.assertEqual(runs, 40)
        shared = settings.shared(runs, 2)
        # 40 runs on 2 cores in 4 s: 0.2 s each
        self.assertAlmostEqual(shared.forced["min_time"], 0.1)
        self.assertAlmostEqual(shared.forced["max_wall"], 0.16)
        self.assertEqual(shared.meta()["limits"], dict(shared.forced))
        self.assertEqual(shared.meta()["min_time"], "0.1")
        # what the command line sets stays; the settings divided are new
        mine = Settings.of(Config(), limits={"min_time": "5ms"}, budget=4.0)
        self.assertEqual(mine.shared(40, 2).forced["min_time"], "5ms")
        self.assertEqual(mine.forced, {"min_time": "5ms"})
        # without a budget, nothing
        self.assertEqual(Settings.of(Config()).shared(40, 2).forced, {})


class FileNames(unittest.TestCase):
    def test_names_that_differ_have_files_that_differ(self):
        from nbench.runner import safe

        self.assertNotEqual(safe("resolve D<i> &"), safe("resolve D<i> *"))
        self.assertEqual(safe("plain-name.1"), "plain-name.1")
        self.assertLessEqual(len(safe("x" * 400)), 150)


class Repeated(unittest.TestCase):
    def test_native_lines_of_repetitions(self):
        lines = [
            {"protocol": 4},
            {
                "case": "c",
                "repetition": 0,
                "iterations": 10,
                "operations": 10,
                "ns": 100,
                "per_op": {"instructions": 50},
            },
            {
                "case": "c",
                "repetition": 1,
                "iterations": 20,
                "operations": 20,
                "ns": 400,
                "per_op": {"instructions": 100},
            },
        ]
        found = parsers.native("\n".join(map(json.dumps, lines)), "", 0)
        self.assertEqual(found["ns_per_op"], 10)
        self.assertEqual(found["instructions"], 5)
        self.assertEqual(len(found["repeated"]), 1)
        self.assertEqual(found["repeated"][0]["ns_per_op"], 20)


@unittest.skipUnless(os.environ.get("NBENCH_EXAMPLE"), "NBENCH_EXAMPLE not set")
class Harness(unittest.TestCase):
    program = os.environ.get("NBENCH_EXAMPLE", "")

    def results(self, *options, case="hash"):
        out = subprocess.run(
            [self.program, "--run", case, *options],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return [
            json.loads(line)
            for line in out.splitlines()
            if line.startswith("{") and '"case"' in line
        ]

    def test_min_iterations_ends_a_run(self):
        (found,) = self.results(
            "--min-time-ns", "10000000000", "--min-iterations", "1000"
        )
        self.assertGreaterEqual(found["iterations"], 1000)
        self.assertLess(found["iterations"], 2000)

    def test_stable_ends_before_the_minimum_time(self):
        (found,) = self.results(
            "--min-time-ns",
            "10000000000",
            "--max-wall-ns",
            "2000000000",
            "--stable-ppm",
            "100000",
        )
        self.assertLess(found["ns"], 2000000000)

    def test_max_wall_ends_a_run(self):
        (found,) = self.results(
            "--min-time-ns", "10000000000", "--max-wall-ns", "20000000"
        )
        self.assertLess(found["ns"], 100000000)

    def test_stable_ends_a_threaded_run(self):
        # attempts of 1, 10, 100 ms ... agree before the 2 s wall time: one
        # of 10 s would run without stable
        (found,) = self.results(
            "--min-time-ns",
            "10000000000",
            "--max-wall-ns",
            "2000000000",
            "--stable-ppm",
            "100000",
            case="parallel/threads:2",
        )
        self.assertLess(found["ns"], 2000000000)

    def test_repetitions_in_one_process(self):
        found = self.results("--min-time-ns", "1000000", "--repetitions", "3")
        self.assertEqual([r["repetition"] for r in found], [0, 1, 2])

    def test_subcases_of_repetitions(self):
        found = self.results("--repetitions", "2", case="latency")
        self.assertEqual(
            [(r["case"], r["repetition"]) for r in found],
            [("latency", 0), ("latency/mix", 0), ("latency", 1), ("latency/mix", 1)],
        )
        out = subprocess.run(
            [self.program, "--run", "latency", "--repetitions", "2"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        metrics = parsers.native(out, "", 0)
        self.assertEqual(list(metrics["subcases"]), ["latency/mix"])
        self.assertEqual(list(metrics["repeated"][0]["subcases"]), ["latency/mix"])
        self.assertIsNot(
            metrics["subcases"]["latency/mix"],
            metrics["repeated"][0]["subcases"]["latency/mix"],
        )

    def test_protocol_version_and_flags_it_does_not_take(self):
        out = subprocess.run(
            [self.program, "--run", "hash", "--min-time-ns", "1000"],
            capture_output=True,
            text=True,
        ).stdout
        self.assertEqual(json.loads(out.splitlines()[0]), {"protocol": 4})
        self.assertEqual(json.loads(out.splitlines()[0])["protocol"], parsers.PROTOCOL)
        # --stable-pct went with the programs of older headers
        rejected = subprocess.run(
            [self.program, "--run", "hash", "--stable-pct", "5"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(rejected.returncode, 2)
        error = parsers.native(rejected.stdout, rejected.stderr, 2)["error"]
        self.assertIn("cannot take --stable-pct", error)
        self.assertIn("older nbench header", error)
        # nor does a number of more than 64 bits pass
        rejected = subprocess.run(
            [self.program, "--run", "hash", "--iterations", "9" * 20],
            capture_output=True,
            text=True,
        )
        self.assertEqual(rejected.returncode, 2)


def protocol_program():
    if os.environ.get("NBENCH_PROTOCOL"):
        return os.environ["NBENCH_PROTOCOL"]
    if os.environ.get("NBENCH_EXAMPLE"):
        beside = Path(os.environ["NBENCH_EXAMPLE"]).with_name("nbench_protocol")
        if beside.exists():
            return str(beside)
    return None


WINDOWS_EXAMPLE, NO_WINDOWS_EXAMPLE = windows_program("nbench_example")


@unittest.skipUnless(WINDOWS_EXAMPLE, NO_WINDOWS_EXAMPLE)
class WindowsHarness(Harness):
    """The example's Windows build."""

    program = WINDOWS_EXAMPLE or ""


@unittest.skipUnless(protocol_program(), "no nbench_protocol program")
class Protocol(unittest.TestCase):
    """The program of cpp/tests/protocol.cpp."""

    program = protocol_program() or ""
    # the seconds a process takes to start, which a test of how long a run
    # takes allows for
    start = 0.0

    def lines(self, case, *options, files=None):
        """The run of a case and its lines; files: the limit of open files
        it runs under."""
        run = subprocess.run(
            [
                self.program,
                "--run",
                case,
                "--min-time-ns",
                "1000000",
                *options,
            ],
            capture_output=True,
            text=True,
            preexec_fn=(
                (lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (files, files)))
                if files
                else None
            ),
        )
        return run, [json.loads(line) for line in run.stdout.splitlines()]

    def result(self, case, *options):
        _, lines = self.lines(case, *options)
        (found,) = [line for line in lines if line.get("case") == case]
        return found

    def test_a_line_longer_than_the_buffer(self):
        run, lines = self.lines("long_line")
        self.assertEqual(run.returncode, 0)
        (found,) = [line for line in lines if "case" in line]
        key = max(found["values"], key=len)
        self.assertEqual(len(key), 5999)
        self.assertEqual(found["values"][key], 1.5)

    def test_keys_a_case_may_not_take(self):
        for case, key in (
            ("clash/count", "cycles"),
            ("clash/value", "rss_kb"),
            ("clash/both", "bytes"),
        ):
            run, _ = self.lines(case)
            self.assertEqual(run.returncode, 1)
            error = parsers.native(run.stdout, run.stderr, run.returncode)["error"]
            self.assertIn(f'"{key}"', error)

    def test_values_of_every_size(self):
        found = self.result("values")["values"]
        self.assertEqual(found["tiny"], 1e-7)
        self.assertAlmostEqual(found["third"], 1 / 3, places=14)
        self.assertEqual(found["big"], 1.5e20)
        self.assertEqual(found["negative"], -2.5)
        self.assertEqual(found["whole"], 2048)
        self.assertEqual(found["zero"], 0)
        self.assertEqual(found["small"], 0.00125)

    def test_loops_left_early_report_what_ran(self):
        for case, threads in (
            ("early/fixed", 1),
            ("early/calibrated", 1),
            ("early/fixed_threads/threads:2", 2),
            ("early/while", 1),
        ):
            found = self.result(case)
            self.assertEqual(found["iterations"], 10, case)
            self.assertEqual(found["operations"], 10 * threads, case)
            if "seen" in found["values"]:
                self.assertEqual(found["values"]["seen"], 10, case)

    def counting(self):
        """Skips a test of the counters where the host counts none."""
        alone = self.result("counters/alone", "--min-time-ns", "50000000")
        if "instructions" not in alone["per_op"]:
            self.skipTest(f"no counters here: {alone.get('uncounted')}")
        return alone

    def per_op(self, case, *options, env=None, program=None):
        """Instructions per operation of a run of a case."""
        run = subprocess.run(
            [program or self.program, "--run", case, *options],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        (found,) = [
            json.loads(line)
            for line in run.stdout.splitlines()
            if '"case"' in line and '"per_op"' in line
        ]
        return found["per_op"]["instructions"] / found["operations"]

    def test_a_count_moves_with_nothing_above_main(self):
        """The environment, the program's path and its arguments are on the
        stack above main's frame: the harness places main's frame at one
        offset in a page whatever they hold, so a case whose work follows
        where its stack is in a line counts the same under each (unplaced,
        it took 4 counts, 155 to 397 an operation, in steps of 16 bytes)."""
        self.counting()
        if self.program.endswith(".exe"):
            self.skipTest("a Windows program: its environment is not on its stack")
        links = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, links)
        found = set()
        for n in (0, 8, 16, 24, 32, 40, 48, 56):
            env = {"PATH": os.environ.get("PATH", ""), "PAD": "x" * n}
            found.add(
                round(self.per_op("stack/align", "--iterations", "100000", env=env), 1)
            )
            link = links / ("p" * (1 + n)) / "program"
            link.parent.mkdir()
            link.symlink_to(Path(self.program).resolve())
            found.add(
                round(
                    self.per_op(
                        "stack/align", "--iterations", "100000", program=str(link)
                    ),
                    1,
                )
            )
        self.assertEqual(len(found), 1, found)

    def test_calibrated_and_given_iterations_count_alike(self):
        """One loop of the harness for iterations it is given and those it
        calibrates: the same instructions an iteration, so a count of one
        compares with a count of the other."""
        self.counting()
        given = self.per_op("counters/alone", "--iterations", "2000000")
        calibrated = self.per_op("counters/alone", "--min-time-ns", "20000000")
        self.assertAlmostEqual(given, calibrated, delta=0.01)

    def test_counters_not_opened_are_said(self):
        self.counting()
        # 3 files open, 20 at most: of 8 threads with 6 counters each, some
        # cannot open theirs
        run, lines = self.lines("counters/threads/threads:8", files=20)
        self.assertEqual(run.returncode, 0)
        (found,) = [line for line in lines if "case" in line]
        self.assertNotIn("instructions", found["per_op"])
        self.assertIn("open files", found["uncounted"]["instructions"])
        metrics = parsers.native(run.stdout, run.stderr, run.returncode)
        (warning,) = metrics["warnings"]
        self.assertIn("did not count instructions, cycles", warning)
        self.assertIn("ulimit -n", warning)

    def test_counters_shared_are_scaled(self):
        """The harness's counters share the core's with the case's own:
        scaled by the share of the loop's time they ran, the count is the
        one they count alone."""
        alone = self.counting()
        run, lines = self.lines("counters/shared", "--min-time-ns", "50000000")
        (found,) = [line for line in lines if "case" in line]
        self.assertLess(found["scaled"]["instructions"], 1)
        self.assertGreater(found["scaled"]["instructions"], 0)
        self.assertNotIn("scaled", alone)
        per_op = [r["per_op"]["instructions"] / r["operations"] for r in (alone, found)]
        self.assertAlmostEqual(per_op[1] / per_op[0], 1, delta=0.1)
        metrics = parsers.native(run.stdout, run.stderr, run.returncode)
        self.assertIn("scaled", metrics["warnings"][0])

    def test_a_pause_costs_little(self):
        """A pause and resume read the counters, all in one system call,
        rather than enabling and disabling each (which, in a VM, took
        about 120 us a pair); they count a clock read or two."""
        began = time.monotonic()
        found = self.result("pause/each")
        took = time.monotonic() - began
        self.assertLess(took, 0.2 + self.start)
        if "instructions" in found["per_op"]:
            self.assertLess(found["per_op"]["instructions"] / 2000, 500)

    def test_wall_time_ends_a_run_that_pauses(self):
        """A case paused most of its time ends by its wall time, near it:
        its next check is as near as the wall time per iteration puts the
        end, not twice its iterations."""
        began = time.monotonic()
        found = self.result(
            "pause/most", "--min-time-ns", "10000000000", "--max-wall-ns", "300000000"
        )
        took = time.monotonic() - began
        self.assertLess(found["ns"], 300000000)
        self.assertLess(took, 0.4 + self.start)

    def test_cpus_pin_the_process(self):
        cpus = sorted(os.sched_getaffinity(0))[:2]
        found = self.result("affinity", "--cpus", str(cpus[-1]))["values"]
        self.assertEqual((found["cpus"], found["first_cpu"]), (1, cpus[-1]))
        both = f"{cpus[0]},{cpus[-1]}-{cpus[-1]}"
        found = self.result("affinity", "--cpus", both)["values"]
        self.assertEqual((found["cpus"], found["first_cpu"]), (len(set(cpus)), cpus[0]))
        # a list that is not one is an argument it does not take
        run, _ = self.lines("affinity", "--cpus", "2-1")
        self.assertEqual(run.returncode, 2)
        # CPUs it cannot run on fail the case, saying why
        run, _ = self.lines("affinity", "--cpus", "5000")
        self.assertEqual(run.returncode, 1)
        error = parsers.native(run.stdout, run.stderr, run.returncode)["error"]
        self.assertIn("cannot run on CPUs 5000", error)


WINDOWS_PROTOCOL, NO_WINDOWS_PROTOCOL = windows_program("nbench_protocol")


@unittest.skipUnless(WINDOWS_PROTOCOL, NO_WINDOWS_PROTOCOL)
class WindowsProtocol(Protocol):
    """The Windows build of cpp/tests/protocol.cpp: started through WSL's
    interop, a process takes some 60 ms more to start."""

    program = WINDOWS_PROTOCOL or ""
    start = 0.15


if __name__ == "__main__":
    unittest.main()
