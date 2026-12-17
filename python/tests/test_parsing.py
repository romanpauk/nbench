#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""From a program's output to results: variants' expansion, parsers,
repetitions aggregated, derived values."""

import json
import unittest
from typing import Any

from nbench import parsers
from nbench.aggregate import aggregate, disagreements
from nbench.derive import Expression, difference, steady_state
from nbench.metrics import Metric, Metrics
from nbench.variants import Missing, expand, from_spec, plain


class Expand(unittest.TestCase):
    def test_known_placeholders_only(self):
        known = {"build", "text"}
        self.assertEqual(
            expand("gawk '{print $1}' {text}", {"text": "/t"}, known),
            "gawk '{print $1}' /t",
        )
        self.assertEqual(expand("{a}/x", {"a": "{b}", "b": "y"}), "y/x")
        with self.assertRaises(Missing) as caught:
            expand("{build}/bench", {}, known)
        self.assertEqual(caught.exception.name, "build")
        self.assertEqual(expand("jq '{name}'", {}, known), "jq '{name}'")

    def test_specs(self):
        v = from_spec("old", "git:main", plain, [])
        self.assertEqual(v.subst["build"], "{tree}")
        self.assertEqual(len(v.prepare), 1)
        v = from_spec("x", "cmake:-DA=1 -DB=2", plain, [])
        self.assertEqual(v.prepare[0].options, ["-DA=1", "-DB=2"])
        self.assertEqual(from_spec("p", "/a/b", plain, []).subst["build"], "/a/b")


PROTOCOL_LINE = json.dumps({"protocol": parsers.PROTOCOL})


class Parsers(unittest.TestCase):
    def test_native(self):
        out = "\n".join(
            [
                PROTOCOL_LINE,
                "noise",
                json.dumps({"context": "lib", "value": "/x.so"}),
                json.dumps(
                    {
                        "case": "c",
                        "threads": 2,
                        "iterations": 10,
                        "operations": 20,
                        "ns": 400,
                        "per_op": {"cycles": 100, "minor_faults": 2},
                        "values": {"rss_kb": 2048, "p50_ns": 7.5},
                    }
                ),
            ]
        )
        m = parsers.native(out, "", 0)
        self.assertEqual(m["ns_per_op"], 20)
        self.assertEqual(m["cycles"], 5)
        self.assertEqual(m["minor_faults"], 0.1)
        self.assertEqual(m["rss_mb"], 2)
        self.assertEqual(m["p50_ns"], 7.5)
        self.assertEqual(m["context"], {"lib": "/x.so"})
        self.assertNotIn("warnings", m)
        failed = PROTOCOL_LINE + "\n" + json.dumps({"case": "c", "error": "boom"})
        self.assertEqual(parsers.native(failed, "", 1)["error"], "boom")
        self.assertEqual(
            parsers.native("", "crashed\n", 139)["error"], "exit 139: crashed"
        )

    def test_native_counters_lacking(self):
        """What a result says its counters lacked is the run's warnings:
        counters not counted, by why, and counters scaled."""
        line = {
            "case": "c",
            "operations": 1,
            "ns": 5,
            "per_op": {"cycles": 9},
            "uncounted": {
                "instructions": "Too many open files",
                "l2_misses": "Too many open files",
                "dtlb_misses": "No such file or directory",
            },
            "scaled": {"cycles": 0.5},
        }
        m = parsers.native(PROTOCOL_LINE + "\n" + json.dumps(line), "", 0)
        self.assertEqual(m["cycles"], 9)
        self.assertEqual(len(m["warnings"]), 3)
        self.assertIn(
            "did not count instructions, l2_misses: Too many open files",
            m["warnings"][0],
        )
        self.assertIn("ulimit -n", m["warnings"][0])
        self.assertIn("dtlb_misses: No such file or directory", m["warnings"][1])
        self.assertIn("counted cycles only part of the time", m["warnings"][2])

    def test_native_subcases_of_repetitions(self):
        def result(repetition, ns):
            return {"case": "c", "repetition": repetition, "operations": 1, "ns": ns}

        def sub(value, **repetition):
            return {"case": "c/x", "parent": "c", **repetition, "values": {"v": value}}

        lines = [
            {"protocol": 4},
            result(0, 10),
            sub(1, repetition=0),
            result(1, 20),
            sub(2, repetition=1),
        ]
        m = parsers.native("\n".join(map(json.dumps, lines)), "", 0)
        self.assertEqual(m["subcases"], {"c/x": {"v": 1}})
        self.assertEqual(m["repeated"][0]["subcases"], {"c/x": {"v": 2}})
        once = [{"protocol": 4}, {"case": "c", "operations": 1, "ns": 5}, sub(3)]
        m = parsers.native("\n".join(map(json.dumps, once)), "", 0)
        self.assertEqual(m["subcases"], {"c/x": {"v": 3}})

    def test_native_protocol_versions(self):
        line = json.dumps({"case": "c", "operations": 1, "ns": 5})
        newer = json.dumps({"protocol": parsers.PROTOCOL + 1}) + "\n" + line
        error = parsers.native(newer, "", 0)["error"]
        self.assertIn(f"protocol {parsers.PROTOCOL + 1}", error)
        self.assertIn("update nbench", error)
        self.assertEqual(
            parsers.native(PROTOCOL_LINE + "\n" + line, "", 0)["ns_per_op"], 5
        )
        # nbench reads its own version only: a program of an older header
        # says an older one, or none
        older = json.dumps({"protocol": parsers.PROTOCOL - 1}) + "\n" + line
        self.assertIn("rebuild it", parsers.native(older, "", 0)["error"])
        error = parsers.native(line, "", 0)["error"]
        self.assertIn("says no nbench protocol version", error)
        self.assertIn("older nbench header", error)
        # a program of an older header rejects a flag with its usage only
        usage = "usage: [--list] [--run NAME] [--filter TEXT] [--json]\n"
        self.assertIn("older nbench header", parsers.native("", usage, 2)["error"])

    def test_gbench(self):
        report: dict[str, Any] = {
            "context": {"allocation_provider": "/a.so", "num_cpus": 4},
            "benchmarks": [
                {
                    "name": "x",
                    "run_type": "iteration",
                    "real_time": 2.5,
                    "time_unit": "us",
                    "iterations": 9,
                    "cycles": 3.0,
                    "family_index": 0,
                }
            ],
        }
        m = parsers.gbench(json.dumps(report), "", 0)
        self.assertEqual(m["ns_per_op"], 2500)
        self.assertNotIn("family_index", m)
        self.assertEqual(m["context"]["allocation_provider"], "/a.so")
        report["benchmarks"][0]["items_per_second"] = 1e9
        self.assertEqual(parsers.gbench(json.dumps(report), "", 0)["ns_per_op"], 1)

    def test_regex_and_combine(self):
        parse = parsers.regex(
            r"(\d+) instructions in ([\d.]+) s",
            ["guest_instructions", "seconds"],
            "stderr",
        )
        both = parsers.combine([parse, lambda _o, _e, _r: {"extra": 1}])
        m = both("", "rvg-run: 1200 instructions in 0.5 s\n", 0)
        self.assertEqual(m, {"guest_instructions": 1200, "seconds": 0.5, "extra": 1})
        self.assertIn("error", both("", "nothing", 0))
        named = parsers.regex(r"peak (?P<peak_mb>\d+) MB")
        self.assertEqual(named("peak 7 MB", "", 0), {"peak_mb": 7})


class Aggregation(unittest.TestCase):
    metrics = Metrics()

    def test_best_run(self):
        runs = [
            {"ns_per_op": 12, "cycles": 1},
            {"ns_per_op": 10, "cycles": 9},
            {"ns_per_op": 30, "cycles": 2},
            {"error": "x"},
        ]
        r = aggregate(runs, "ns_per_op", "lower", "best-run", self.metrics)
        self.assertEqual((r["ns_per_op"], r["cycles"]), (10, 9))
        self.assertEqual(r["ns_per_op_median"], 12)
        self.assertAlmostEqual(r["ns_per_op_spread"], 2.0)
        self.assertAlmostEqual(r["ns_per_op_noise"], 0.2)
        self.assertEqual(r["repetitions"], 3)

    def test_best_each_and_higher(self):
        runs = [{"rate": 5, "cycles": 3}, {"rate": 9, "cycles": 4}]
        metrics = Metrics([__import__("nbench").Metric("rate", better="higher")])
        r = aggregate(runs, "rate", "higher", "best-each", metrics)
        self.assertEqual((r["rate"], r["cycles"]), (9, 3))
        self.assertAlmostEqual(r["rate_spread"], 9 / 5 - 1)

    def test_errors_and_agreement(self):
        self.assertEqual(
            aggregate([{"error": "e"}], "x", "lower", "best-run", self.metrics),
            {"error": "e"},
        )
        found = disagreements(["n"], {"a": [{"n": 1}, {"n": 1}], "b": [{"n": 2}]})
        self.assertEqual(found, [("n", {"a": [1], "b": [2]})])
        self.assertEqual(disagreements(["n"], {"a": [{"n": 1}]}), [])


class Derived(unittest.TestCase):
    def test_expression(self):
        e = Expression("cycles / guest_instructions")
        self.assertEqual(e({"cycles": 10, "guest_instructions": 4}), 2.5)
        self.assertIsNone(e({"cycles": 10}))
        self.assertIsNone(e({"cycles": 1, "guest_instructions": 0}))
        self.assertEqual(Expression('m["a/b"] * 2')({"a/b": 3}), 6)
        with self.assertRaises(ValueError):
            Expression("__import__('os')")

    def test_tables(self):
        results = {
            "guest": {
                "hello": {"cycles": 100, "n": 10},
                "big": {"cycles": 1100, "n": 510},
            }
        }
        d = steady_state("guest", "hello", "n")
        self.assertEqual(d.fn(results, None), {"big": {"cycles_per_n": 2.0}})
        # ratios of the steady state: each count less hello's
        results["guest"]["hello"].update(slots=80, idle=5)
        results["guest"]["big"].update(slots=4080, idle=505)
        d = steady_state(
            "guest",
            "hello",
            "n",
            of=(),
            derive={
                "bound": "slots / (8 * cycles)",
                "latency": "idle / cycles",
                "never": "slots / missing",
            },
            metrics=[Metric("bound", "Bound", "of slots", better="higher")],
        )
        self.assertEqual(d.fn(results, None), {"big": {"bound": 0.5, "latency": 0.5}})
        self.assertEqual(d.primary, "bound")
        self.assertEqual(Metrics(d.metrics).get("bound").better, "higher")
        self.assertEqual(
            Metrics(d.metrics).get("latency").label, "idle / cycles, steady"
        )
        self.assertEqual(d.reads["guest"], ["n", "cycles", "idle", "missing", "slots"])
        d = difference("s", {"one more": ("b", "a", 4)}, ["code"])
        self.assertEqual(
            d.fn({"s": {"a": {"code": 10}, "b": {"code": 30}}}, None),
            {"one more": {"code": 5.0}},
        )
