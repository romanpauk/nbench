"""How long a case runs: the limits the command line, a suite and the config
set, the budget of a run, repetitions in one process, and the harness's
calibration within the loop (NBENCH_EXAMPLE, when set, is the example
harness program)."""

import json
import os
import subprocess
import unittest
from types import SimpleNamespace
from typing import Any

from nbench import Native, parsers
from nbench.runner import Run
from nbench.suites import Case, fraction


def run_of(forced=None, **config):
    """What limits_of reads of a run."""
    defaults = {
        "max_wall": None,
        "min_iterations": None,
        "stable": None,
        "iterations": None,
    }
    return SimpleNamespace(
        forced=forced or {},
        config=SimpleNamespace(**{**defaults, **config}),
        quick=False,
        min_time="0.1s",
    )


class Limits(unittest.TestCase):
    def test_command_line_replaces_suite_replaces_config(self):
        suite = Native("s", "prog", min_time="0.5s", stable="5%", max_wall="2s")
        case = Case("c")
        limits = suite.limits_of(case, run_of(stable="1%", min_iterations=10))
        self.assertEqual(limits["min_time"], 0.5)
        self.assertEqual(limits["stable"], 0.05)
        self.assertEqual(limits["max_wall"], 2.0)
        self.assertEqual(limits["min_iterations"], 10)
        forced = suite.limits_of(
            case, run_of({"min_time": "5ms", "stable": "2%", "iterations": 7})
        )
        self.assertEqual(forced["min_time"], 0.005)
        self.assertEqual(forced["stable"], 0.02)
        self.assertEqual(forced["iterations"], 7)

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
        run.expand = lambda text, _variant: text
        argv = suite.argv(Case("c"), None, run, 0, 3)
        self.assertEqual(argv[:5], ["prog", "--run", "c", "--min-time-ns", "1000000"])
        for pair in (
            ["--max-wall-ns", "10000000"],
            ["--min-iterations", "64"],
            ["--stable-pct", "2"],
            ["--repetitions", "3"],
        ):
            index = argv.index(pair[0])
            self.assertEqual(argv[index : index + 2], pair)

    def test_fraction(self):
        self.assertEqual(fraction("2%"), 0.02)
        self.assertEqual(fraction(0.5), 0.5)

    def test_budget_divides_among_runs(self):
        plans = [
            SimpleNamespace(
                suite=Native("s", "prog"), cases=[Case("a")] * 10, variants=["x", "y"]
            )
        ]
        said: list[str] = []
        run: Any = SimpleNamespace(
            budget=4.0,
            serial=False,
            host=SimpleNamespace(cores=[0, 1]),
            forced={},
            say=said.append,
            repetitions=2,
            forced_repetitions=None,
        )
        run.repetitions_of = lambda suite: Run.repetitions_of(run, suite)
        Run.apply_budget(run, plans)
        # 40 runs on 2 cores in 4 s: 0.2 s each
        self.assertAlmostEqual(run.forced["min_time"], 0.1)
        self.assertAlmostEqual(run.forced["max_wall"], 0.16)
        self.assertTrue(said)


class FileNames(unittest.TestCase):
    def test_names_that_differ_have_files_that_differ(self):
        from nbench.runner import safe

        self.assertNotEqual(safe("resolve D<i> &"), safe("resolve D<i> *"))
        self.assertEqual(safe("plain-name.1"), "plain-name.1")
        self.assertLessEqual(len(safe("x" * 400)), 150)


class Repeated(unittest.TestCase):
    def test_native_lines_of_repetitions(self):
        lines = [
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
    def results(self, *options):
        out = subprocess.run(
            [os.environ["NBENCH_EXAMPLE"], "--run", "hash", *options],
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
            "--stable-pct",
            "10",
        )
        self.assertLess(found["ns"], 2000000000)

    def test_max_wall_ends_a_run(self):
        (found,) = self.results(
            "--min-time-ns", "10000000000", "--max-wall-ns", "20000000"
        )
        self.assertLess(found["ns"], 100000000)

    def test_repetitions_in_one_process(self):
        found = self.results("--min-time-ns", "1000000", "--repetitions", "3")
        self.assertEqual([r["repetition"] for r in found], [0, 1, 2])


if __name__ == "__main__":
    unittest.main()
