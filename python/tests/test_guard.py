#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""What a run of a program may take before it is killed: its time and its
memory, of the command line, a suite and the config; the scheduler killing
it, and the run recording why."""

import contextlib
import io
import json
import shutil
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from nbench import Command, Config, Native, cli
from nbench.scheduler import Job, memory_limits, schedule
from nbench.settings import Settings, per_case
from nbench.suites import Case, seconds, size

HOST = SimpleNamespace(cores=[[0]], groups=[[0]], order=[0], widest=1)
LIMITS = memory_limits()


def settings_of(forced=None, **config):
    """The settings of a run of a config made of `config`, the command
    line setting `forced`."""
    return Settings.of(Config(**config), limits=forced)


def ran(argv, directory, **guard):
    """The metrics of one job of argv, and how long it took."""
    found = []
    job = Job(
        None,
        Case("c"),
        None,
        0,
        argv,
        None,
        lambda out, _err, code: {"out": out.strip(), "code": code},
        Path(directory) / "raw.txt",
        **guard,
    )
    start = time.monotonic()
    schedule(
        [[job]],
        HOST,
        True,
        lambda _job, metrics: found.append(metrics),
        LIMITS[1] if LIMITS[0] else True,
    )
    return found[0], time.monotonic() - start


class Guards(unittest.TestCase):
    def test_sizes_and_times(self):
        self.assertEqual(size("4G"), 4 << 30)
        self.assertEqual(size("512MiB"), 512 << 20)
        self.assertEqual(size("1.5k"), 1536)
        self.assertEqual(size(1000), 1000)
        self.assertEqual(seconds("10m"), 600)
        self.assertEqual(seconds("2min"), 120)
        self.assertEqual(seconds("1h"), 3600)
        self.assertEqual(seconds("5ms"), 0.005)
        with self.assertRaises(ValueError):
            size("lots")

    def test_per_case(self):
        spec = {"big": "8G", ".": "1G"}
        self.assertEqual(per_case(spec, "big/1"), "8G")
        self.assertEqual(per_case(spec, "small"), "1G")
        self.assertIsNone(per_case({"big": 1}, "small"))
        self.assertEqual(per_case("2G", "any"), "2G")

    def test_command_line_replaces_suite_replaces_config(self):
        suite = Command("s", "true", timeout={"slow": "1h"}, memory="2G")
        settings = settings_of(timeout="10m", memory="1G")
        self.assertEqual(suite.guard_of(Case("slow/x"), settings), (3600, 2 << 30))
        self.assertEqual(suite.guard_of(Case("fast"), settings), (600, 2 << 30))
        forced = settings_of({"timeout": "5s", "memory": "64M"}, timeout="10m")
        self.assertEqual(suite.guard_of(Case("slow"), forced), (5, 64 << 20))
        unset = Command("s", "true").guard_of(Case("c"), settings_of())
        self.assertEqual(unset, (None, None))

    def test_zero_is_no_limit(self):
        suite = Native("s", "prog", timeout=0, memory=0)
        self.assertEqual(suite.guard_of(Case("c"), settings_of()), (None, None))

    def test_native_gets_a_timeout_of_its_wall_time(self):
        suite = Native("s", "prog")
        self.assertEqual(suite.guard_of(Case("c"), settings_of())[0], 300)
        long = settings_of({"max_wall": "30s"})
        self.assertEqual(suite.guard_of(Case("c"), long)[0], 600)
        self.assertEqual(suite.guard_of(Case("c"), long, 3)[0], 1800)
        fixed = settings_of({"iterations": 100})
        self.assertIsNone(suite.guard_of(Case("c"), fixed)[0])


class Killing(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nbench-test-"))

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_a_run_past_its_time_is_killed(self):
        # the child of the shell too: the session is killed, not the shell
        metrics, took = ran(["sh", "-c", "sleep 30 & sleep 30"], self.dir, timeout=0.3)
        self.assertEqual(metrics, {"error": "timed out after 0.3 s"})
        self.assertLess(took, 5)
        self.assertIn("--- killed: timed out", (self.dir / "raw.txt").read_text())

    def test_a_run_in_time_is_parsed(self):
        metrics, _ = ran(["echo", "fine"], self.dir, timeout=30)
        self.assertEqual(metrics, {"out": "fine", "code": 0})

    @unittest.skipUnless(LIMITS[0], f"no memory limits here: {LIMITS[1]}")
    def test_a_run_over_its_memory_is_killed(self):
        grow = [sys.executable, "-c", "x = bytearray(400 << 20); print(len(x))"]
        metrics, _ = ran(grow, self.dir, memory=64 << 20)
        self.assertEqual(metrics, {"error": "over the memory limit of 64 MiB"})
        self.assertFalse((self.dir / "raw.txt.memory").exists())

    @unittest.skipUnless(LIMITS[0], f"no memory limits here: {LIMITS[1]}")
    def test_a_run_within_its_memory_ends_as_it_did(self):
        metrics, _ = ran(["sh", "-c", "echo $HOME; exit 3"], self.dir, memory=1 << 30)
        # $ reaches the program as it is; its status too
        self.assertEqual(metrics["code"], 3)
        self.assertTrue(metrics["out"].startswith("/"))
        killed, _ = ran(["sh", "-c", "kill -TERM $$"], self.dir, memory=1 << 30)
        self.assertEqual(killed["code"], -15)


class Required(unittest.TestCase):
    def test_a_memory_limit_that_cannot_hold_stops_the_run(self):
        from unittest import mock

        from nbench.errors import NbenchError
        from nbench.runner import Run

        run: Any = SimpleNamespace(expand_environment=True, memory_limit=None)
        here = Command("s", "true")
        phases = [[SimpleNamespace(memory=1 << 30, suite=here, variant=None)]]
        with (
            mock.patch("nbench.runner.memory_limits", return_value=(False, "none")),
            self.assertRaises(NbenchError) as stopped,
        ):
            Run.limit_memory(run, phases)
        self.assertIn("cannot be enforced here (none)", str(stopped.exception))
        # without a limit, nothing is asked of the host
        with mock.patch("nbench.runner.memory_limits") as probe:
            Run.limit_memory(run, [[SimpleNamespace(memory=None)]])
        probe.assert_not_called()
        with mock.patch("nbench.runner.memory_limits", return_value=(True, False)):
            Run.limit_memory(run, phases)
        self.assertEqual(run.memory_limit, "systemd-run")
        self.assertFalse(run.expand_environment)
        # nor where the program runs out of the cgroup's reach
        away = Command("w", "true")
        away.foreign = lambda _variant, _run: "a Windows program"  # type: ignore[method-assign]
        phases[0].append(SimpleNamespace(memory=1 << 30, suite=away, variant=None))
        with (
            mock.patch("nbench.runner.memory_limits", return_value=(True, False)),
            self.assertRaises(NbenchError) as stopped,
        ):
            Run.limit_memory(run, phases)
        self.assertIn("suite w, but cannot bind its program", str(stopped.exception))


class EndToEnd(unittest.TestCase):
    def test_a_hung_case_fails_and_the_run_goes_on(self):
        directory = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, directory)
        (directory / "nbench_conf.py").write_text(
            textwrap.dedent(
                """
                from nbench import *
                config = Config(
                    name="t",
                    variant=lambda name, value: Variant(name),
                    default_variants=lambda run: [("one", "1")],
                    suites=[Command("s", "{cmd}", values={"cmd": ["sleep 30", "true"]},
                                    timeout={"sleep": "0.5s"})],
                    reports="reports", cache="cache",
                )
                """
            )
        )
        out, err = io.StringIO(), io.StringIO()
        start = time.monotonic()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.main(
                [
                    "run",
                    "-C",
                    str(directory / "nbench_conf.py"),
                    "--out",
                    str(directory / "r"),
                    "-r",
                    "1",
                ]
            )
        self.assertLess(time.monotonic() - start, 20)
        doc = json.loads((directory / "r" / "results.json").read_text())
        cases = doc["suites"][0]["cases"]
        (hung,) = [c for name, c in cases.items() if "sleep" in name]
        self.assertIn("timed out after 0.5 s", json.dumps(hung))
        (fine,) = [c for name, c in cases.items() if "true" in name]
        self.assertNotIn("error", json.dumps(fine))


if __name__ == "__main__":
    unittest.main()
