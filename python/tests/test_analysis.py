#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""What is computed from results: gaps, changes, explanations, and the
page's copy of the rules (the vectors)."""

import unittest

from nbench import analysis
from nbench.aggregate import aggregate
from nbench.metrics import Metric, Metrics
from nbench.query import QueryError
from support import document, two_runs


class Gaps(unittest.TestCase):
    def test_gap_beyond_noise_with_reasons(self):
        from nbench.report.markdown import Reading

        cases = {
            "slow": {
                "ref": {"ns_per_op": 12, "instructions": 30, "ns_per_op_noise": 0.01},
                "a": {"ns_per_op": 10, "instructions": 20},
                "b": {"ns_per_op": 11, "instructions": 10},
            },
            "noisy": {
                "ref": {"ns_per_op": 12, "ns_per_op_noise": 0.5},
                "a": {"ns_per_op": 10},
            },
            "fine": {"ref": {"ns_per_op": 10}, "a": {"ns_per_op": 10.2}},
        }
        r = Reading(document(["ref", "a", "b"], cases, "ref"))
        gaps = r.gaps()
        h = r.history
        self.assertEqual(
            [(g.suite.cases[g.case], h.label(g.who)) for g in gaps], [("slow", "a")]
        )
        self.assertAlmostEqual(gaps[0].ratio, 1.2)
        self.assertEqual(gaps[0].counters, [("instructions", 30, 20)])

    def test_matrix_references(self):
        from nbench.report.markdown import Reading

        names = ["this[g++]", "this[clang]", "main[g++]", "main[clang]"]
        cells = {n: {"compiler": n.split("[")[1][:-1]} for n in names}
        r = Reading(document(names, {}, "this", cells=cells))
        self.assertEqual(r.reference_of("main[clang]"), "this[clang]")
        self.assertEqual(r.references(), ["this[g++]", "this[clang]"])
        self.assertEqual(r.peers("this[g++]"), ["main[g++]"])


class Analysis(unittest.TestCase):
    def test_changes_past_noise_from_zero_and_failures(self):
        from nbench.query import Query

        h = two_runs(
            {
                "a": {"x": {"ns_per_op": 10, "instructions": 0}},
                "b": {"x": {"ns_per_op": 10}},
                "c": {"x": {"ns_per_op": 10}},
            },
            {
                "a": {"x": {"ns_per_op": 10.1, "instructions": 5}},
                "b": {"x": {"ns_per_op": 13}},
                "c": {"x": {"error": "crashed"}},
            },
        )
        found = analysis.changes(h, 1, 0)
        got = [
            (
                x.suite.name,
                x.suite.cases[x.case],
                x.key,
                x.verdict,
            )
            for x in found
        ]
        # within 3% is no change; from 0 is; a new failure is worse
        self.assertEqual(
            sorted(got),
            sorted(
                [
                    ("s", "a", "instructions", "worse"),
                    ("s", "b", "ns_per_op", "worse"),
                    ("s", "c", "error", "worse"),
                ]
            ),
        )
        q = Query(h)
        self.assertEqual(q.run("previous", relative_to=1), 0)
        self.assertEqual(q.run("latest"), 1)
        self.assertEqual(q.run("-2"), 0)
        self.assertEqual(q.run("r0"), 0)
        self.assertEqual(q.run("machine:box"), 1)
        with self.assertRaises(QueryError):
            q.run("r9")

    def test_few_events_are_no_change(self):
        ops = 1e6

        def faults(n, per_run=None):
            out = {"ns_per_op": 10, "operations": ops, "minor_faults": n / ops}
            if per_run is not None:
                out["faults"] = per_run
            return out

        h = two_runs(
            {"a": {"x": faults(0, 5)}, "b": {"x": faults(0)}, "c": {"x": faults(1000)}},
            {
                "a": {"x": faults(3, 12)},
                "b": {"x": faults(50)},
                "c": {"x": faults(1100)},
            },
        )
        got = [(x.suite.cases[x.case], x.key) for x in analysis.changes(h, 1, 0)]
        # 3 faults more over a run, or 7 counted per run, are none; 50
        # from 0 are, after 10% more of a thousand
        self.assertEqual(got, [("c", "minor_faults"), ("b", "minor_faults")])

    def test_a_definition_over_the_default(self):
        m = Metrics(
            [
                Metric("minor_faults", min_events=100),
                Metric("branch_misses", unit="per run"),
            ]
        )
        faults = m.get("minor_faults").describe("minor_faults")
        self.assertEqual(
            (
                faults["label"],
                faults["unit"],
                faults["section"],
                faults["min_events"],
                faults["explain"],
            ),
            ("Page faults", "/op", "memory", 100, 0.001),
        )
        # of another unit: what is in the unit is not kept
        misses = m.get("branch_misses").describe("branch_misses")
        self.assertEqual(
            (
                misses["label"],
                misses["per_op"],
                misses["explain"],
                misses["min_events"],
            ),
            ("Branch misses", False, None, 10),
        )

    def test_explain_the_host_and_the_code(self):
        from nbench.query import Query

        before = {"ns_per_op": 10, "instructions": 100, "cycles": 40}
        h = two_runs(
            {"host": {"v": before}, "code": {"v": before}},
            {
                "host": {"v": dict(before, ns_per_op=13)},
                "code": {"v": dict(before, ns_per_op=13, instructions=130, cycles=52)},
            },
        )
        q = Query(h)
        host = q.explain("s", "host", run="latest")
        code = q.explain("s", "code", run="latest")
        self.assertEqual((host["cause"], code["cause"]), ("host", "code"))
        # one repetition each: past its noise, whether past its spread is
        # not known
        self.assertTrue(code["past_noise"])
        self.assertIsNone(code["real"])
        self.assertIsNone(code["spread"])
        self.assertIn("nbench ab -s s -c 'code'", code["confirm"])
        self.assertEqual(list(code["runs"]), ["r1", "r0"])
        self.assertEqual((code["run"], code["against"]), ("r1", "r0"))

    def test_real_past_the_spread_of_repetitions(self):
        from nbench.query import Query

        def result(time, spread):
            return {"ns_per_op": time, "ns_per_op_spread": spread, "repetitions": 5}

        h = two_runs(
            {"tight": {"v": result(10, 0.01)}, "loose": {"v": result(10, 0.5)}},
            {"tight": {"v": result(13, 0.01)}, "loose": {"v": result(13, 0.5)}},
        )
        q = Query(h)
        self.assertIs(q.explain("s", "tight", run="latest")["real"], True)
        loose = q.explain("s", "loose", run="latest")
        self.assertIs(loose["real"], False)
        self.assertIn("not shown to be real", loose["lines"][0])

    def test_one_repetition_has_no_spread(self):
        from nbench.model import History

        h = two_runs(
            {"v": {"x": {"ns_per_op": 1, "ns_per_op_spread": 0.0, "repetitions": 1}}},
            {"v": {"x": {"ns_per_op": 1, "repetitions": 1}}},
        )
        s = h.suites[0]
        self.assertIsNone(s.value(0, "ns_per_op_spread", h.by_run[0][0]))
        self.assertIsInstance(h, History)
        self.assertNotIn(
            "ns_per_op_spread",
            aggregate([{"ns_per_op": 1}], "ns_per_op", "lower", "best-run", Metrics()),
        )

    def test_band_steps(self):
        b = analysis.band([10, 10.1, 9.9, 10, 13, 13.1], [None] * 6, 0.03, 0, "lower")
        self.assertEqual(
            [(s["at"], s["dir"], s["worse"]) for s in b.steps],
            [(4, "up", True), (5, "up", True)],
        )
        self.assertIsNone(b.lo[0])


class Vectors(unittest.TestCase):
    def test_vectors_are_current(self):
        """explorer/test/vectors.json is what python/tests/vectors.py writes from
        the fixtures and python/nbench/analysis.py: the page is checked against what
        nbench computes now."""
        import vectors

        for path, written in vectors.files().items():
            self.assertEqual(
                path.read_text(),
                written,
                f"{path.name}: run python3 python/tests/vectors.py",
            )
