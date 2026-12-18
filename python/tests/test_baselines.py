#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""What each case of a run is compared with under --baseline previous: the
latest earlier run that holds it, not a failed gate's, whichever cases ran
with it (baselines.py); a case that no run holds is compared with nothing
and says so. The cases are of a Python suite whose metric `work` each
test sets, a count with no noise."""

import contextlib
import io
import json
import shutil
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from nbench import cli

GATE = ["--baseline", "previous", "--fail-on", "regression", "--fail-metrics", "work"]


class Previous(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.config = self.dir / "nbench_conf.py"
        self.config.write_text(
            textwrap.dedent(f"""
            import json
            from pathlib import Path
            from nbench import *

            def measure(case, variant):
                values = json.loads(Path({str(self.dir / "work.json")!r}).read_text())
                return {{"work": values[case]}}

            cases = json.loads(Path({str(self.dir / "cases.json")!r}).read_text())
            config = Config(
                default_variants=lambda run: [("one", "1")], repetitions=1,
                metrics=[Metric("work", "Work", "", better="lower", noise=0)],
                suites=[Python("s", cases, measure, primary="work")],
                reports="reports", cache="cache")
            """)
        )
        self.cases(["a", "b", "c"])
        self.work(a=1, b=1, c=1)

    def cases(self, names):
        (self.dir / "cases.json").write_text(json.dumps(names))

    def work(self, **values):
        path = self.dir / "work.json"
        known = json.loads(path.read_text()) if path.exists() else {}
        path.write_text(json.dumps({**known, **values}))

    def run_cases(self, *names, gate=True, baseline="previous"):
        """nbench run --json of the cases named on standard input (all of
        them for none), with the gate against `baseline`: (exit status, its
        end lines by case, its summary line, its text)."""
        args = ["run", "-C", str(self.config), "--json"]
        if names:
            args.append("--case-stdin")
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            mock.patch("sys.stdin", io.StringIO("".join(f"s/{n}\n" for n in names))),
        ):
            given = [x if x != "previous" else baseline for x in GATE]
            code = cli.main(args + (given if gate else []))
        lines = [json.loads(x) for x in out.getvalue().splitlines()]
        ends = {x["case"]: x for x in lines if "end" in x}
        return code, ends, lines[-1], err.getvalue()

    def test_a_subset_after_a_full_run(self):
        code, _, full, _ = self.run_cases(gate=False)
        self.assertEqual(code, 0)
        self.work(a=2)
        code, ends, summary, text = self.run_cases("a")
        self.assertEqual(code, 1, text)
        self.assertEqual(ends["a"]["outcome"], "failed")
        self.assertEqual(
            (ends["a"]["compared"], ends["a"]["against"]), (True, [full["run"]])
        )
        self.assertEqual(summary["against"], [full["run"]])
        self.assertIn("worse   s/a [one] work: 1 -> 2 (+100%)", text)
        # the other cases: against the full run still; the failed run,
        # which holds none of them, is passed over for none
        code, ends, _, text = self.run_cases("b", "c")
        self.assertEqual(code, 0, text)
        self.assertEqual(ends["b"]["against"], [full["run"]])
        self.assertNotIn("skipped", text)

    def test_two_subsets_then_their_union(self):
        # no earlier run holds either: each is compared with nothing
        code, ends, first, text = self.run_cases("a")
        self.assertEqual(code, 0, text)
        self.assertEqual((ends["a"]["compared"], ends["a"]["against"]), (False, []))
        self.assertIn("the baselines: none, no earlier run holds a case", text)
        self.assertIn("new     s/a [one]", text)
        code, ends, second, _ = self.run_cases("b")
        self.assertEqual(ends["b"]["against"], [])
        # together, each against the run that ran it
        self.work(a=3)
        code, ends, summary, text = self.run_cases("a", "b")
        self.assertEqual(code, 1, text)
        self.assertEqual(
            [(ends[c]["outcome"], ends[c]["against"]) for c in ("a", "b")],
            [("failed", [first["run"]]), ("passed", [second["run"]])],
        )
        self.assertEqual(summary["against"], [first["run"], second["run"]])
        self.assertIn(
            "the baselines: of each case the latest run that holds it, 2", text
        )
        self.assertIn(
            f"  run {first['run']}, a full run of no known commit: 1 case", text
        )

    def test_a_case_added_after_the_last_full_run(self):
        code, _, _, _ = self.run_cases(gate=False)
        self.cases(["a", "b", "c", "d"])
        self.work(d=1)
        code, ends, alone, text = self.run_cases("d")
        self.assertEqual((code, ends["d"]["compared"]), (0, False), text)
        # worse against its own last run, though the last full run of all
        # the others lacks it
        self.work(d=2)
        code, ends, _, text = self.run_cases("a", "b", "d")
        self.assertEqual(code, 1, text)
        self.assertEqual(
            (ends["d"]["outcome"], ends["d"]["against"]), ("failed", [alone["run"]])
        )
        self.assertEqual(ends["a"]["outcome"], "passed")

    def test_a_failed_gate_is_no_baseline_of_its_cases(self):
        code, _, full, _ = self.run_cases(gate=False)
        self.work(a=2)
        code, _, failed, _ = self.run_cases("a", "b")
        self.assertEqual(code, 1)
        # again: against the full run, not the failed run that holds a and b
        code, ends, _, text = self.run_cases("a")
        self.assertEqual((code, ends["a"]["against"]), (1, [full["run"]]), text)
        self.assertIn(f"skipped {failed['run']}: its gate failed", text)
        code, ends, _, text = self.run_cases("b")
        self.assertEqual((code, ends["b"]["against"]), (0, [full["run"]]), text)
        # back: it passes, and is the baseline of a from now on
        self.work(a=1)
        code, ends, back, _ = self.run_cases("a")
        self.assertEqual((code, ends["a"]["against"]), (0, [full["run"]]))
        code, ends, _, _ = self.run_cases("a")
        self.assertEqual(ends["a"]["against"], [back["run"]])

    def test_no_earlier_run(self):
        self.assertFalse((self.dir / "reports").exists())
        code, ends, summary, text = self.run_cases("a", "b")
        self.assertEqual(code, 0, text)
        self.assertEqual(
            [(e["compared"], e["against"]) for e in ends.values()],
            [(False, []), (False, [])],
        )
        self.assertEqual(summary["against"], [])
        self.assertIn("not compared: 2 new", text)
        meta = json.loads(Path(summary["out"], "results.json").read_text())["meta"]
        self.assertEqual(
            meta["gate"], {"fail_on": "regression", "failed": False, "against": []}
        )
        # no latest link yet (a run by name moves none): compared with nothing
        code, ends, _, text = self.run_cases("a", baseline="latest")
        self.assertEqual((code, ends["a"]["compared"]), (0, False), text)
        self.assertIn("no latest report to compare with yet", text)


if __name__ == "__main__":
    unittest.main()
