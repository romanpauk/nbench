"""Tests of the runner and reports, without hardware counters or builds:
commands stand in for programs. NBENCH_EXAMPLE, when set, is the example
harness program, run through a Native suite."""

import contextlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from nbench import analysis, cli, parsers
from nbench.aggregate import aggregate, disagreements
from nbench.derive import Expression, difference, steady_state
from nbench.metrics import Metric, Metrics
from nbench.query import QueryError
from nbench.variants import Missing, expand, from_spec, plain

ROOT = Path(__file__).resolve().parent.parent


def packed_data(page):
    """The dataset in an explorer page."""
    from nbench.report import dataset

    found = re.search(r'<script id="nbench-data" type="text/plain">([^<]*)', page)
    return dataset.unpack(found.group(1))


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


class Parsers(unittest.TestCase):
    def test_native(self):
        out = "\n".join(
            [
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
        self.assertEqual(
            parsers.native(json.dumps({"case": "c", "error": "boom"}), "", 1)["error"],
            "boom",
        )
        self.assertIn("error", parsers.native("", "crashed\n", 139))

    def test_gbench(self):
        report = {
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


def document(variants, cases, reference, metrics=None, cells=None):
    cells = cells or {}
    return {
        "meta": {
            "variant_order": variants,
            "reference": reference,
            "threshold": 0.03,
            "variants": {
                v: {"base": v.split("[")[0], "cell": cells.get(v, {})} for v in variants
            },
        },
        "metrics": metrics
        or Metrics().describe(
            {k for c in cases.values() for r in c.values() for k in r}
        ),
        "suites": [{"name": "s", "primary": "ns_per_op", "cases": cases}],
    }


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


CONFIG = """
from nbench import *

def factory(name, value):
    # the example program reports example=minimal; value 9 rejects it
    return Variant(name, env={"SCALE": value}, scale=value,
                   verify=lambda ctx: None if ctx.get("example") == "minimal"
                   and value != "9" else "not ok")

def measure(case, variant):
    return {"object": {"code": len(case) * int(variant.values["scale"])},
            "seconds": 0.5}

def operations(case, variant):
    # one program counts several operations: a case each
    scale = int(variant.values["scale"])
    return {"cases": {f"{case}/register": {"instructions": 10 * scale},
                      f"{case}/resolve": {"instructions": 3 * scale},
                      f"{case}/broken": {"error": "no record"} } }

def phases(case, variant):
    # a phase's name in the key: what the warning is for
    return {f"phase{i}": i for i in range(30 if case == "a" else 1)}

config = Config(
    name="test",
    variant=factory,
    default_variants=lambda run: [("one", "1"), ("two", "2")],
    suites=[
        Command("work", "echo n=$(( {n} * $SCALE )) t={n}; echo extra >&2",
                values={"n": [3, 5]}, case="n{n}",
                parse=regex(r"n=(?P<work>\\d+) t=(?P<n>\\d+)"),
                derive={"per": "work / n"}, agree=["n"], primary="work",
                repetitions=2),
        Command("same", "echo count=$SCALE", values={"k": [1]},
                parse=regex(r"count=(?P<count>\\d+)"), agree=["count"],
                primary="count"),
        Python("compile", ["headers", "runtime/empty"], measure,
               primary="object/code"),
        Python("operations", {"runtime/unique": {"container": "runtime"} },
               operations, primary="instructions",
               params=r"/(?P<operation>[a-z]+)$",
               metrics=[Metric("instructions", "Instructions",
                               "per operation", noise=0)]),
        Python("phases", ["a", "b", "c"], phases),
        NATIVE
    ],
    metrics=[Metric("work", "Work", better="lower", noise=0),
             Metric("object/code", "Code", "B", noise=0)],
    derive=[difference("compile", {{"container": ("runtime/empty",
                                                  "headers")}},
                       ["object/code"], name="costs",
                       params=lambda c: {{"part": c}}),
            steady_state("work", "n3", "n", of={{"work": "work_steady"}})],
    reports="reports", cache="cache",
)
"""


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        example = os.environ.get("NBENCH_EXAMPLE")
        native = (
            f'Native("cases", "{example}", quick=["hash"], variants=["one"]),'
            if example
            else ""
        )
        (self.dir / "nbench_conf.py").write_text(
            textwrap.dedent(CONFIG)
            .replace("NATIVE", native)
            .replace("{{", "{")
            .replace("}}", "}")
        )
        self.config = self.dir / "nbench_conf.py"

    def tearDown(self):
        shutil.rmtree(self.dir)

    def nbench(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_run_report_diff(self):
        code, out, _ = self.nbench(
            "run",
            "-C",
            str(self.config),
            "--out",
            str(self.dir / "r1"),
            "--fail-on",
            "error",
            "--quick",
        )
        doc = json.loads((self.dir / "r1" / "results.json").read_text())
        suites = {s["name"]: s for s in doc["suites"]}
        work = suites["work"]["cases"]
        self.assertEqual(work["n3"]["one"]["work"], 3)
        self.assertEqual(work["n5"]["two"]["work"], 10)
        self.assertEqual(work["n5"]["two"]["per"], 2)
        self.assertEqual(work["n3"]["one"]["repetitions"], 2)
        # every run reports t=n, so they agree; count differs by variant
        self.assertEqual([d["key"] for d in doc["disagreements"]], ["count"])
        self.assertEqual(code, 1, "a disagreement fails --fail-on error")
        compile_ = suites["compile"]["cases"]
        self.assertEqual(compile_["headers"]["two"]["object/code"], 14)
        self.assertEqual(
            suites["costs"]["cases"]["container"]["one"], {"object/code": 6.0}
        )
        # sub-cases, their parameters, the suite's own metric definitions
        ops = suites["operations"]
        self.assertEqual(
            list(ops["cases"]),
            [
                "runtime/unique/register",
                "runtime/unique/resolve",
                "runtime/unique/broken",
            ],
        )
        self.assertEqual(
            ops["cases"]["runtime/unique/resolve"]["two"]["instructions"], 6
        )
        self.assertEqual(
            ops["cases"]["runtime/unique/broken"]["one"], {"error": "no record"}
        )
        self.assertEqual(
            ops["params"]["runtime/unique/register"],
            {"container": "runtime", "operation": "register"},
        )
        self.assertEqual(ops["metrics"]["instructions"]["unit"], "per operation")
        self.assertEqual(suites["costs"]["params"]["container"], {"part": "container"})
        # the steady state joins the work suite's cases
        self.assertEqual(work["n5"]["two"]["work_steady"], 2)
        self.assertNotIn("steady", suites)
        self.assertEqual(len(doc["warnings"]), 1)
        self.assertIn("suite phases", doc["warnings"][0])
        if "cases" in suites:
            hash_ = suites["cases"]["cases"]["hash"]
            self.assertEqual(list(hash_), ["one"])
            self.assertGreater(hash_["one"]["ns_per_op"], 0)
            self.assertIn(
                ("cases", "*", "two"),
                {(s["suite"], s["case"], s["variant"]) for s in doc["skipped"]},
            )
        report = (self.dir / "r1" / "report.md").read_text()
        for heading in (
            "## Variants",
            "## Gaps",
            "## work",
            "## operations",
            "## Disagreements",
            "## costs",
        ):
            self.assertIn(heading, report)
        page = (self.dir / "r1" / "report.html").read_text()
        self.assertNotIn("__NBENCH_DATA__", page)
        self.assertNotIn("https://", page)
        data = packed_data(page)
        self.assertEqual([r["href"] for r in data["runs"]], ["./"])
        self.assertEqual(
            {s["name"] for s in data["suites"]} - {"cases"},
            {"work", "same", "compile", "operations", "phases", "costs"},
        )

        # the same run again differs in nothing past its noise
        self.nbench(
            "run",
            "-C",
            str(self.config),
            "--out",
            str(self.dir / "r2"),
            "--quick",
            "-s",
            "work|compile",
            "--machine",
            "other",
            "--tag",
            "governor=powersave",
        )
        code, out, _ = self.nbench(
            "diff",
            str(self.dir / "r1"),
            str(self.dir / "r2"),
            "--fail-on",
            "regression",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("0 metrics changed", out)
        # a variant renamed: compared by --pair
        before = json.loads((self.dir / "r1" / "results.json").read_text())
        after = json.loads((self.dir / "r2" / "results.json").read_text())
        after["suites"][0]["cases"]["n3"]["one"]["work"] = 4
        from nbench.query import of_documents

        q = of_documents([(None, before), (None, after)])
        found = q.changes(1, 0)["items"]
        self.assertEqual(
            [(x["case"], x["metric"], x["verdict"]) for x in found],
            [("n3", "work", "worse")],
        )
        # judged by chosen metrics only; a filter naming none is an error
        self.assertEqual(q.changes(1, 0, metrics=["wo*"])["summary"]["worse"], 1)
        self.assertEqual(q.changes(1, 0, metrics="per")["summary"]["worse"], 0)
        with self.assertRaises(QueryError):
            q.changes(1, 0, metrics=["nope"])
        (self.dir / "r3").mkdir()
        (self.dir / "r3" / "results.json").write_text(json.dumps(after))
        for keys, failed in (("per", 0), ("per,work", 1)):
            code, out, _ = self.nbench(
                "diff",
                str(self.dir / "r1"),
                str(self.dir / "r3"),
                "--fail-on",
                "regression",
                "--fail-metrics",
                keys,
            )
            self.assertEqual(code, failed, out)
        h = q.h
        self.assertEqual(
            [
                (h.label(a), h.label(b))
                for a, b in analysis.pairs(h, 0, 1, [("one", "two")])
            ],
            [("one", "two")],
        )

        # both runs on one page, merged into a reports directory

        (self.dir / "latest").symlink_to("r2")
        reports = self.dir / "reports"
        code, out, _ = self.nbench(
            "import",
            "--dir",
            str(reports),
            str(self.dir / "r1"),
            str(self.dir / "r2" / "results.json"),
        )
        self.assertIn("2 runs imported", out)
        code, out, _ = self.nbench("import", "--dir", str(reports), str(self.dir))
        self.assertIn("0 runs imported", out)
        page = (reports / "explorer.html").read_text()
        data = packed_data(page)
        self.assertEqual([r["href"] for r in data["runs"]], ["r1/", "r2/"])
        self.assertEqual(
            [(e["run"], e["name"], e["dims"]["machine"]) for e in data["entries"]][2:],
            [(1, "one", "other"), (1, "two", "other")],
        )
        self.assertEqual(data["entries"][3]["dims"]["governor"], "powersave")
        self.assertIn("governor", data["run_dims"])
        self.assertNotIn("variant", data["run_dims"])
        work = next(s for s in data["suites"] if s["name"] == "work")
        # cases × entries, NaN where an entry has none
        cell = {
            (c, e): v
            for i, v in enumerate(work["values"]["work"])
            for c, e in [divmod(i, len(work["entries"]))]
        }
        n3 = work["cases"].index("n3")
        self.assertEqual([cell[(n3, i)] for i in range(4)], [3, 6, 3, 6])
        self.assertEqual(work["entries"], [0, 1, 2, 3])
        reps = work["reps"]["work"]
        self.assertEqual(
            reps["values"][reps["offsets"][n3 * 4] : reps["offsets"][n3 * 4 + 1]],
            [3, 3],
        )
        compile_ = next(s for s in data["suites"] if s["name"] == "compile")
        self.assertNotIn("object/code_median", compile_["keys"])
        # every entry names its reference
        self.assertEqual([e["ref"] for e in data["entries"]], [0, 0, 2, 2])

        # the same runs answered as JSON: what the agent interface gives
        def ask(*args):
            code, out, _ = self.nbench("query", *args, "--dir", str(reports), "--json")
            return code, json.loads(out)

        code, runs = ask("runs")
        self.assertEqual(code, 0)
        self.assertEqual(next(r["machine"] for r in runs["runs"]), "other")
        self.assertEqual(runs["runs"][0]["variants"], ["one", "two"])
        code, answer = ask("changes", "--against", "-2")
        self.assertEqual(answer["summary"]["worse"], 0)
        self.assertTrue(
            answer["view"].endswith(
                f"#run={runs['runs'][0]['id']}&vs={runs['runs'][1]['id']}"
            )
        )
        code, answer = ask("case", "-s", "work", "-c", "n3")
        self.assertEqual(
            answer["variants"],
            [{"name": "one", "reference": "one"}, {"name": "two", "reference": "one"}],
        )
        work_metric = next(m for m in answer["metrics"] if m["metric"] == "work")
        self.assertEqual(work_metric["values"]["two"]["ratio"], 2)
        self.assertTrue(work_metric["values"]["one"]["reference"])
        self.assertNotIn("ratio", work_metric["values"]["one"])
        self.assertEqual(work_metric["values"]["one"]["reps"], [3, 3])
        self.assertEqual(list(answer["runs"]), [answer["run"]])
        code, answer = ask("trend", "-s", "work", "-c", "n3", "-m", "work", "--quick")
        self.assertEqual([p["value"] for p in answer["points"]], [3, 3])
        code, answer = ask("compare", "-s", "work", "-m", "work", "--dim", "variant")
        self.assertEqual(answer["base"], "one")
        row = answer["rows"][0]["cells"]
        self.assertTrue(row["one"]["base"])
        self.assertEqual(row["two"]["ratio"], 2)
        self.assertEqual(answer["geomean"], {"one": 1, "two": 2})
        self.assertEqual(set(answer["runs"]), {row["one"]["run"]})
        code, answer = ask("case", "-s", "work", "-c", "nope")
        self.assertEqual(code, 2)
        self.assertIn("no case 'nope' in work", answer["error"])

        # and as tools of an agent: nbench mcp, its own process on stdio
        def message(i, method, params=None):
            return json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": i,
                    "method": method,
                    **({"params": params} if params else {}),
                }
            )

        session = (
            "\n".join(
                [
                    message(
                        1,
                        "initialize",
                        {
                            "protocolVersion": "2025-06-18",
                            "capabilities": {},
                            "clientInfo": {"name": "t", "version": "1"},
                        },
                    ),
                    json.dumps(
                        {"jsonrpc": "2.0", "method": "notifications/initialized"}
                    ),
                    message(2, "tools/list"),
                    message(
                        3,
                        "tools/call",
                        {"name": "case", "arguments": {"suite": "work", "case": "n3"}},
                    ),
                    message(
                        4,
                        "tools/call",
                        {
                            "name": "case",
                            "arguments": {"suite": "work", "case": "nope"},
                        },
                    ),
                    message(
                        5,
                        "tools/call",
                        {"name": "case", "arguments": {"suite": "work"}},
                    ),
                    message(6, "no/such"),
                ]
            )
            + "\n"
        )
        done = subprocess.run(
            [sys.executable, "-m", "nbench", "mcp", "--dir", str(reports)],
            input=session,
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=60,
        )
        replies = {r["id"]: r for r in map(json.loads, done.stdout.splitlines())}
        self.assertEqual(sorted(replies), [1, 2, 3, 4, 5, 6], done.stderr)
        self.assertEqual(replies[1]["result"]["protocolVersion"], "2025-06-18")
        tools = {x["name"]: x for x in replies[2]["result"]["tools"]}
        self.assertEqual(
            sorted(tools),
            sorted(["runs", "changes", "gaps", "case", "trend", "compare", "explain"]),
        )
        self.assertEqual(tools["case"]["inputSchema"]["required"], ["suite", "case"])
        called = replies[3]["result"]
        self.assertFalse(called["isError"])
        self.assertEqual(
            json.loads(called["content"][0]["text"]), called["structuredContent"]
        )
        self.assertEqual(called["structuredContent"]["case"], "n3")
        self.assertTrue(replies[4]["result"]["isError"])
        self.assertEqual(replies[5]["error"]["code"], -32602)
        self.assertEqual(replies[6]["error"]["code"], -32601)

    def test_jobs(self):
        """Measuring for an agent: nbench mcp --allow-run starts jobs that
        outlive it; their runs are then asked about like any other."""
        from nbench.config import load
        from nbench.jobs import JobError, Jobs
        from nbench.query import Query

        def wait(jobs, ident):
            for _ in range(600):
                job = jobs.read(ident)
                if job["state"] != "running":
                    return job
                time.sleep(0.1)
            self.fail(f"job {ident} still running: {jobs.answer(ident)}")

        def message(i, method, params=None):
            return json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": i,
                    "method": method,
                    **({"params": params} if params else {}),
                }
            )

        session = (
            "\n".join(
                [
                    message(
                        1,
                        "initialize",
                        {
                            "protocolVersion": "2025-06-18",
                            "capabilities": {},
                            "clientInfo": {"name": "t", "version": "1"},
                        },
                    ),
                    message(2, "tools/list"),
                    message(
                        3,
                        "tools/call",
                        {
                            "name": "start_run",
                            "arguments": {"suites": "work", "quick": True},
                        },
                    ),
                ]
            )
            + "\n"
        )
        done = subprocess.run(
            [
                sys.executable,
                "-m",
                "nbench",
                "mcp",
                "-C",
                str(self.config),
                "--allow-run",
            ],
            input=session,
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=60,
        )
        replies = {r["id"]: r for r in map(json.loads, done.stdout.splitlines())}
        self.assertIn("start_run", [x["name"] for x in replies[2]["result"]["tools"]])
        started = replies[3]["result"]["structuredContent"]
        self.assertEqual(started["kind"], "run")
        jobs = Jobs(load(self.config))
        job = wait(jobs, started["id"])
        self.assertEqual(job["state"], "done", jobs.answer(job["id"]))
        q = Query.open(self.dir / "reports")
        self.assertEqual(q.runs()["runs"][0]["id"], job["run"])
        self.assertEqual(q.runs()["runs"][0]["suites"], ["work"])

        # an ab: each case under each variant, from its own results
        ab = jobs.start_ab(["one=1", "two=2"], ["n3"], suites="work", repetitions=2)
        self.assertEqual(wait(jobs, ab["id"])["state"], "done")
        answer = jobs.job(ab["id"])
        self.assertEqual([c["case"] for c in answer["cases"]], ["n3"])
        work = next(m for m in answer["cases"][0]["metrics"] if m["metric"] == "work")
        self.assertEqual(work["values"]["two"]["ratio"], 2)

        # one at a time; a job stopped
        stopped = jobs.start_run(suites="work", quick=True)
        with self.assertRaisesRegex(JobError, "still running"):
            jobs.start_run()
        self.assertEqual(jobs.cancel_job(stopped["id"])["state"], "cancelled")
        from nbench.jobs import alive

        pid = jobs.read(stopped["id"])["pid"]
        for _ in range(50):
            if not alive(pid):
                break
            time.sleep(0.1)
        self.assertFalse(alive(pid), "the cancelled job still runs")
        self.assertEqual(
            [j["state"] for j in jobs.jobs()["jobs"]], ["cancelled", "done", "done"]
        )
        with self.assertRaisesRegex(JobError, "NAME=VALUE"):
            jobs.start_ab(["one", "two=2"], ["n3"])

        # without --allow-run there is no measuring
        done = subprocess.run(
            [sys.executable, "-m", "nbench", "mcp", "--dir", str(self.dir / "reports")],
            input=message(1, "tools/call", {"name": "start_run", "arguments": {}})
            + "\n",
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=60,
        )
        self.assertIn("--allow-run", json.loads(done.stdout)["error"]["message"])

    def test_verify_and_variants(self):
        code, out, _ = self.nbench("list", "-C", str(self.config), "-v", "solo=3")
        self.assertEqual(code, 0)
        self.assertIn("work (command, 2 cases", out)
        self.assertIn("  n3 [core]", out)
        if os.environ.get("NBENCH_EXAMPLE"):
            # verify rejects variant value 9: every case fails
            self.nbench(
                "run",
                "-C",
                str(self.config),
                "-v",
                "one=9",
                "--out",
                str(self.dir / "r"),
                "-s",
                "cases",
                "-f",
                "^hash$",
                "-r",
                "1",
            )
            doc = json.loads((self.dir / "r" / "results.json").read_text())
            self.assertEqual(
                doc["suites"][0]["cases"]["hash"]["one"], {"error": "not ok"}
            )


def two_runs(before, after, **meta):
    """A history of two runs of one suite (cases: {case: {variant:
    result}}), the second on the same machine."""
    from nbench.model import History

    docs = []
    for i, cases in enumerate((before, after)):
        names = list(dict.fromkeys(n for c in cases.values() for n in c))
        doc = document(names, cases, names[0])
        doc["meta"].update(
            {"id": f"r{i}", "machine": "box", "date": f"2026-01-0{i + 1}", **meta}
        )
        docs.append((None, doc))
    return History.of(docs)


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
                h.runs[0].document["suites"][0]["name"],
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


class Schemas(unittest.TestCase):
    """Every version of results.json that nbench ever wrote keeps loading:
    tests/schemas has a document of each."""

    SAMPLES = Path(__file__).parent / "schemas"

    def reports(self, documents):
        d = Path(tempfile.mkdtemp(prefix="nbench-schemas-"))
        self.addCleanup(shutil.rmtree, d)
        for i, document in enumerate(documents):
            (d / f"run{i}").mkdir()
            (d / f"run{i}" / "results.json").write_text(json.dumps(document))
        return d

    def test_every_version_loads(self):
        from nbench import store
        from nbench.query import Query
        from nbench.report import dataset

        self.assertTrue(
            (self.SAMPLES / f"results-{store.SCHEMA}.json").exists(),
            "a sample of the current version",
        )
        self.assertEqual(
            sorted(store.STEPS),
            list(range(1, store.SCHEMA)),
            "a step from each version to the next",
        )
        for path in sorted(self.SAMPLES.glob("results-*.json")):
            with self.subTest(path.name):
                d = self.reports([json.loads(path.read_text())])
                h = store.Store(d).history()
                self.assertEqual(len(h.runs), 1)
                q = Query(h)
                self.assertTrue(q.runs()["runs"])
                s = next(s for s in h.suites if s.primary and s.cases)
                self.assertTrue(q.case(s.name, s.cases[0]))
                q.gaps()
                dataset.build(h)

    def test_kept_small_and_read_the_same(self):
        """A run is kept compact, to six digits, without the statistics
        its repetitions give; read back, it is what was written."""
        from nbench import store

        path = self.SAMPLES / "results-1.json"  # as nbench wrote it before
        before = store.load(path)
        d = self.reports([])
        after = store.save(d / "results.json", store.load(path))
        written = (d / "results.json").read_text()
        self.assertLess(len(written), len(path.read_text()) * 0.7)
        # given back by the repetitions, where every one is kept
        self.assertLess(written.count("_median"), json.dumps(before).count("_median"))
        self.assertEqual(after, store.load(d / "results.json"))

        def close(a, b, where):
            if isinstance(a, dict):
                self.assertEqual(sorted(a), sorted(b), where)
                for k in a:
                    close(a[k], b[k], f"{where}/{k}")
            elif isinstance(a, list):
                self.assertEqual(len(a), len(b), where)
                for i, (x, y) in enumerate(zip(a, b, strict=True)):
                    close(x, y, f"{where}/{i}")
            elif isinstance(a, float):
                fraction = where.endswith(("_spread", "_noise"))
                self.assertTrue(
                    math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-5 if fraction else 0),
                    (where, a, b),
                )
            else:
                self.assertEqual(a, b, where)

        close(before["suites"], after["suites"], "suites")

    def test_a_newer_version_is_left_out_with_a_warning(self):
        from nbench import store

        newer = json.loads((self.SAMPLES / "results-1.json").read_text())
        newer["schema"] = store.SCHEMA + 1
        d = self.reports([newer])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(store.Store(d).runs(), [])
        self.assertIn("newer nbench", err.getvalue())

    def test_what_was_added_since_is_filled(self):
        from nbench import store

        document = json.loads((self.SAMPLES / "results-1.json").read_text())
        for d in [document["metrics"]] + [s["metrics"] for s in document["suites"]]:
            for definition in d.values():
                definition.pop("min_events", None)
                definition.pop("per_op", None)
        document["metrics"]["minor_faults"] = {
            "label": "Page faults",
            "unit": "per pair",
        }
        got = store.upgrade(document)["metrics"]["minor_faults"]
        self.assertEqual((got["min_events"], got["per_op"]), (10, True))

    def test_a_renamed_metric_is_one_series(self):
        from nbench import store

        old = document(
            ["a"],
            {"x": {"a": {"ns_per_op": 10, "faults": 4, "faults_spread": 0.1}}},
            "a",
        )
        new = document(["a"], {"x": {"a": {"ns_per_op": 10, "pf": 40}}}, "a")
        old["meta"].update(id="r0", date="2026-01-01", machine="box")
        new["meta"].update(id="r1", date="2026-01-02", machine="box")
        new["renamed"] = {"faults": "pf"}
        for doc in (old, new):
            doc["schema"] = store.SCHEMA
        h = store.Store(self.reports([old, new])).history()
        s = h.suite("s")
        self.assertNotIn("faults", s.keys)
        self.assertEqual([s.value(0, "pf", e.index) for e in h.entries], [4, 40])
        self.assertEqual(s.value(0, "pf_spread", 0), 0.1)
        self.assertEqual([x.key for x in analysis.changes(h, 1, 0)], ["pf"])

    def test_the_page_reads_the_data_version_nbench_packs(self):
        from nbench.report import dataset

        ts = (
            Path(__file__).parent.parent / "web" / "src" / "data" / "schema.ts"
        ).read_text()
        self.assertIn(f"export const SCHEMA = {dataset.SCHEMA};", ts)


class Histories(unittest.TestCase):
    """Runs kept between builds: a history of run files, or an archive."""

    def setUp(self):
        from nbench import store

        self.dir = Path(tempfile.mkdtemp(prefix="nbench-history-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.reports = self.dir / "reports"
        for i, (day, branch, commit, ns) in enumerate(
            [
                ("2026-01-01", "main", "aaaaaaa", 10),
                ("2026-03-01", "main", "bbbbbbb", 11),
                ("2026-03-02", "pr", "ccccccc", 12),
            ]
        ):
            doc = document(["a"], {"x": {"a": {"ns_per_op": ns}}}, "a")
            doc["schema"] = store.SCHEMA
            doc["meta"].update(
                id=f"run{i}",
                date=f"{day} 10:00",
                stamp=f"{day}-100000",
                branch=branch,
                commit=commit,
                machine="ci",
            )
            (self.reports / f"r{i}").mkdir(parents=True)
            store.save(self.reports / f"r{i}" / "results.json", doc)

    def ids(self, path):
        from nbench import store

        return [d["meta"]["id"] for _, d in store.Store(path).runs()]

    def test_add_once_into_a_history_and_an_archive(self):
        from nbench import history, store

        kept = self.dir / "history"
        self.assertEqual(len(history.add([self.reports], kept)), 3)
        self.assertEqual(history.add([self.reports / "r1"], kept), [])
        files = sorted(p.name for p in kept.iterdir())
        self.assertEqual(len(files), 3)
        self.assertTrue(all(f.endswith(".json.zst") for f in files), files)
        archive = self.dir / "history.tar.zst"
        history.add([kept / files[0]], archive)
        history.add([kept, self.reports], archive)
        self.assertEqual(self.ids(archive), ["run0", "run1", "run2"])
        # the same answers from any of them
        values = [
            [s.value(0, "ns_per_op", e.index) for s in h.suites for e in h.entries]
            for h in (store.Store(p).history() for p in (self.reports, kept, archive))
        ]
        self.assertEqual(values[0], values[1])
        self.assertEqual(values[0], values[2])

    def test_prune_by_age_branch_and_count(self):
        from datetime import datetime

        from nbench import history

        for to in (self.dir / "history", self.dir / "history.tar.zst"):
            history.add([self.reports], to)
            now = datetime(2026, 3, 10)
            history.prune(to, days=30, keep=["main"], now=now)
            self.assertEqual(self.ids(to), ["run0", "run1", "run2"])
            history.prune(to, days=30, now=now)
            self.assertEqual(self.ids(to), ["run1", "run2"])
            history.prune(to, runs=1)
            self.assertEqual(self.ids(to), ["run2"])

    def test_an_archive_is_zstd(self):
        from nbench import history

        with self.assertRaises(history.HistoryError):
            history.add([self.reports], self.dir / "history.tar.gz")

    def test_the_branch_of_a_ci_build(self):
        from unittest import mock

        from nbench.meta import ci_branch

        github = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_REF": "refs/pull/7/merge",
            "GITHUB_REF_NAME": "7/merge",
            "GITHUB_HEAD_REF": "fix",
        }
        with mock.patch.dict(os.environ, github, clear=True):
            self.assertEqual(ci_branch(), "fix")
        push = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_REF_NAME": "main",
        }
        with mock.patch.dict(os.environ, push, clear=True):
            self.assertEqual(ci_branch(), "main")
        with mock.patch.dict(os.environ, {"CI_COMMIT_BRANCH": "dev"}, clear=True):
            self.assertEqual(ci_branch(), "dev")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ci_branch(), "")

    def test_baseline_and_page_of_an_archive(self):
        from nbench import history
        from nbench.cli import baseline_of
        from nbench.report import explorer

        archive = self.dir / "ci" / "history.tar.zst"
        history.add([self.reports], archive)
        new = {"meta": {"id": "new", "machine": "ci"}}
        self.assertEqual(baseline_of(archive, None, new)[1]["meta"]["id"], "run2")
        self.assertEqual(
            baseline_of(archive, "branch:main", new)[1]["meta"]["id"], "run1"
        )
        whole = "aaaaaaa" + "0" * 33
        self.assertEqual(baseline_of(archive, whole, new)[1]["meta"]["id"], "run0")
        page = explorer.write_directory(archive)
        self.assertEqual(page, self.dir / "ci" / "explorer.html")
        self.assertIn("nbench-data", page.read_text())
        page = explorer.write_directory(self.reports, out=self.dir / "p.html")
        from nbench.report import dataset

        packed = re.search(r'id="nbench-data"[^>]*>([^<]+)<', page.read_text()).group(1)
        self.assertEqual(
            [r["href"] for r in dataset.unpack(packed)["runs"]],
            ["reports/r0/", "reports/r1/", "reports/r2/"],
        )


class Vectors(unittest.TestCase):
    def test_vectors_are_current(self):
        """web/test/vectors.json is what tests/vectors.py writes from the
        fixtures and nbench/analysis.py: the page is checked against what
        nbench computes now."""
        from tests import vectors

        self.assertEqual(
            vectors.OUT.read_text(), vectors.build(), "run: python3 tests/vectors.py"
        )


class Worktree(unittest.TestCase):
    def test_commit_tree(self):
        repo = Path(tempfile.mkdtemp(prefix="nbench-repo-"))
        try:
            git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo / "f.txt").write_text("one\n")
            subprocess.run([*git, "add", "."], check=True)
            subprocess.run([*git, "commit", "-qm", "one"], check=True)
            (repo / "f.txt").write_text("two\n")
            from nbench.variants import Context, worktree

            with open(repo / "log", "w") as log:
                made = worktree("HEAD")(Context(repo, repo / "cache", log), {})
            self.assertEqual((Path(made["tree"]) / "f.txt").read_text(), "one\n")
        finally:
            shutil.rmtree(repo)


class Configs(unittest.TestCase):
    """Runs of small configs, each a project of its own."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nbench-conf-"))

    def tearDown(self):
        shutil.rmtree(self.dir)

    def run_config(self, text, *args):
        """The results of a run of the config, and its report."""
        config = self.dir / "nbench_conf.py"
        config.write_text("from nbench import *\n" + textwrap.dedent(text))
        out = self.dir / "r"
        shutil.rmtree(out, ignore_errors=True)
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            cli.main(["run", "-C", str(config), "--out", str(out), *args])
        doc = json.loads((out / "results.json").read_text())
        doc["suites"] = {s["name"]: s for s in doc["suites"]}
        return doc, (out / "report.md").read_text()

    def test_parser_of_every_suite(self):
        from nbench import Command, Native, Variant, regex

        stats = regex(r"guest=(?P<guest>\d+)", stream="stderr")
        bare, named = (
            Variant("bare", parse=stats),
            Variant("named", parse={"*": stats, "own": regex(r"x=(?P<y>\d+)")}),
        )
        out, err = "x=8\n", "guest=4\n"
        command = Command("runs", "true")
        own = Command("own", "true", parse=regex(r"x=(?P<x>\d+)"))
        self.assertEqual(command.parser(bare)(out, err, 0), {"guest": 4})
        self.assertEqual(command.parser(named)(out, err, 0), {"guest": 4})
        # a suite's own parser stays, unless the variant names the suite
        self.assertEqual(own.parser(bare)(out, err, 0), {"x": 8})
        self.assertEqual(own.parser(named)(out, err, 0), {"y": 8})
        self.assertEqual(command.parser(Variant("none"))(out, err, 0), {})
        # so does the protocol the harness prints
        line = '{"case": "c", "iterations": 1, "ns": 5}\n'
        self.assertEqual(Native("n", "b").parser(bare)(line, err, 0)["ns_per_op"], 5)

    def test_derive_lacking_a_key(self):
        doc, report = self.run_config("""
            def runner(name, value):
                return Variant(name, parse=None if value == "silent" else
                               regex(r"guest=(?P<guest>\\d+)"))

            config = Config(
                variant=runner, repetitions=1,
                default_variants=lambda run: [("one", "stats"),
                                              ("quiet", "silent")],
                suites=[Command("runs", "echo guest=4; echo x=2",
                                values={"n": [1, 3]},
                                derive={"half": "guest / 2"})],
                derive=[steady_state("runs", "1", "guest",
                                     of={"cycles": "steady"})],
                reports="reports", cache="cache")
        """)
        runs = doc["suites"]["runs"]["cases"]
        self.assertEqual(runs["1"]["one"]["half"], 2)
        self.assertNotIn("half", runs["1"]["quiet"])
        self.assertEqual(
            doc["warnings"],
            [
                "suite runs: no half under quiet: no run has guest",
                "derive steady: no case of runs has cycles under one",
                "derive steady: no case of runs has cycles, guest under quiet",
            ],
        )
        self.assertIn("## Warnings", report)
        self.assertIn("- suite runs: no half under quiet", report)

    def test_perf_events_in_groups(self):
        from unittest import mock

        from nbench import collectors, perf_stat

        def probe(argv, **_):
            event = argv[argv.index("-e") + 1]
            return subprocess.CompletedProcess(
                argv, 129 if event == "nope:u" else 0, "", ""
            )

        events = [f"e{i}:u" for i in range(8)] + ["nope:u"]
        with (
            mock.patch.object(collectors.shutil, "which", return_value="/usr/bin/perf"),
            mock.patch.object(collectors.subprocess, "run", probe),
        ):
            perf = perf_stat(events, limit=3)
            self.assertEqual(perf.passes(), 3)
            self.assertEqual(perf.argv(1)[-2:], ["e3:u,e4:u,e5:u", "--"])
            self.assertEqual(perf.argv(2)[-2:], ["e6:u,e7:u", "--"])
            self.assertEqual(perf.argv(3), [])
            # a pass's counts, whichever it was; one scaled is noted
            self.assertEqual(
                perf.parse(
                    "",
                    "7,,e3:u,100,100.00,,\n"
                    "9,,e4:u,100,60.00,,\n"
                    "<not counted>,,e5:u,0,0.00,,\n",
                    0,
                ),
                {"e3": 7, "e4": 9},
            )
            self.assertEqual(
                perf.warnings(),
                [
                    "perf_stat: the host does not count nope:u",
                    "perf_stat: e4:u shared a counter (counted part of the run "
                    "and scaled): lower the limit",
                ],
            )
            # the default list: the first `limit` the host counts, one pass
            preferred = perf_stat(limit=2)
            self.assertEqual(preferred.passes(), 1)
            self.assertEqual(list(preferred.probe()), ["instructions", "cycles"])
            self.assertEqual(preferred.warnings(), [])

    def test_passes(self):
        doc, _ = self.run_config("""
            import re
            from nbench.collectors import Collector

            class Groups(Collector):
                \"\"\"Two counts a pass, the pass's own: g0 g1, g2 g3, g4 g5.\"\"\"
                def passes(self):
                    return 3

                def argv(self, part=0):
                    return ["env", f"PART={part}"]

                def parse(self, stdout, stderr, returncode):
                    p = int(re.search(r"part=(\\d)", stdout).group(1))
                    return {f"g{k}": 10 * p + k for k in (2 * p, 2 * p + 1)}

            config = Config(
                repetitions=2, default_variants=lambda run: [("one", "1")],
                suites=[Command(
                    "work", "echo part=$PART guest=$(( {g} + $PART * {d} )) "
                            "wall=$PART",
                    values=[{"g": 4, "d": 0}, {"g": 4, "d": 1}],
                    case="d{d}", collectors=[Groups()], agree=["guest"],
                    parse=regex(r"guest=(?P<guest>\\d+) wall=(?P<wall>\\d+)"),
                    derive={"sum": "g0 + g5"}, primary="g0")],
                reports="reports", cache="cache")
        """)
        work = doc["suites"]["work"]["cases"]
        # every pass's group, the first pass's other keys, derived after
        self.assertEqual(
            {
                k: v
                for k, v in work["d0"]["one"].items()
                if k[0] in "gws" and "_" not in k
            },
            {
                "g0": 0,
                "g1": 1,
                "g2": 12,
                "g3": 13,
                "g4": 24,
                "g5": 25,
                "guest": 4,
                "wall": 0,
                "sum": 25,
            },
        )
        self.assertEqual(work["d0"]["one"]["repetitions"], 2)
        # passes that did not run the same work fail the run
        self.assertEqual(
            work["d1"]["one"]["error"], "guest is 4 in pass 1, 5 in pass 2"
        )
        raw = self.dir / "r" / "raw" / "work"
        self.assertTrue((raw / "one-1.3-d0.txt").is_file())
        rows = (self.dir / "r" / "results.csv").read_text().splitlines()
        self.assertEqual(len(rows), 1 + 2 * 2)

    def test_derivations_of_one_repetition(self):
        doc, _ = self.run_config(
            """
            # the first and the second run of a case print different counts
            RUN = ("r=$(( $(cat {out}/{suite}-{k} 2>/dev/null || echo 0) + 1 )); "
                   "echo $r > {out}/{suite}-{k}; "
                   "if [ $r = 1 ]; then echo n={n} cycles={c1} slots={s1} p=1; "
                   "else echo n={n} cycles={c2} slots={s2}; fi")
            CASES = [{"k": "base", "n": 1, "c1": 100, "s1": 50, "c2": 110,
                      "s2": 40},
                     {"k": "big", "n": 11, "c1": 1100, "s1": 500, "c2": 1200,
                      "s2": 300}]
            STATS = regex(r"n=(?P<n>\\d+) cycles=(?P<cycles>\\d+) "
                          r"slots=(?P<slots>\\d+)(?: p=(?P<p>\\d+))?")

            config = Config(
                repetitions=2, default_variants=lambda run: [("one", "1")],
                suites=[Command(name, RUN.replace("{suite}", name),
                                values=CASES, case="{k}", parse=STATS,
                                primary=primary, aggregate="best-each")
                        for name, primary in (("each", "cycles"),
                                              ("loose", "p"))],
                derive=[steady_state(name, "base", "n", of=("slots",),
                                     derive={"share": "slots / cycles"},
                                     name=f"{name}_steady")
                        for name in ("each", "loose")],
                reports="reports", cache="cache")
        """,
            "--serial",
        )
        big = doc["suites"]["each"]["cases"]["big"]["one"]
        # the suite's own: each metric's best (slots, informational: the
        # median); the steady state: the repetition best by cycles, both of
        # its counts
        self.assertEqual((big["cycles"], big["slots"]), (1100, 400))
        self.assertEqual(big["slots_per_n"], 45)
        self.assertEqual(big["share"], 0.45)
        self.assertEqual(
            doc["warnings"],
            [
                "derive loose_steady: not every run of loose has its primary p, "
                "so a case's metrics come from different repetitions"
            ],
        )


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    unittest.main()
