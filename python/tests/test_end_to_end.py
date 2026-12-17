#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""nbench run, report, diff, import, query, mcp and jobs on a project of
commands (NBENCH_EXAMPLE, when set, is the example harness program, run
through a Native suite; its Windows build, and that of cpp/tests/protocol.cpp,
where this host runs them, run from WSL)."""

import contextlib
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

from nbench import analysis, cli
from nbench.query import QueryError
from support import CONFIG, ROOT, packed_data, windows_program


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
        phases = [w for w in doc["warnings"] if "suite phases" in w]
        self.assertEqual(len(phases), 1, doc["warnings"])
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
        # every question answers as text too
        for argv in (
            ["runs"],
            ["changes", "-a", "-2"],
            ["gaps", "-r", "-2"],
            ["case", "-s", "work", "-c", "n3"],
            ["trend", "-s", "work", "-c", "n3"],
            ["compare", "-s", "work", "--dim", "machine"],
            ["explain", "-s", "work", "-c", "n3", "-a", "-2"],
        ):
            code, out, err = self.nbench("query", "--dir", str(reports), *argv)
            self.assertEqual(code, 0, (argv, err))
            self.assertTrue(out.strip(), argv)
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
        # each entry's cells consecutive, by case; a column of the cells
        # that have it (none listed when every cell does)
        self.assertEqual(work["entries"], [0, 1, 2, 3])
        n3 = work["cases"].index("n3")
        column = work["values"]["work"]
        everyone = range(len(work["cell_case"]))
        value = dict(zip(column.get("cells", everyone), column["values"], strict=True))
        frames = work["frames"]
        cells = [
            next(
                cell
                for cell in range(frames[k], frames[k + 1])
                if work["cell_case"][cell] == n3
            )
            for k in range(4)
        ]
        self.assertEqual([value[cell] for cell in cells], [3, 6, 3, 6])
        reps = work["reps"]["work"]
        j = reps["cells"].index(cells[0])
        self.assertEqual(
            reps["values"][reps["offsets"][j] : reps["offsets"][j + 1]], [3, 3]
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

    def test_runs_of_one_second(self):
        """Two runs started in the same second (the clock held there) are
        two runs: each its own directory and id, in the order they ran."""
        from datetime import datetime

        git = ["git", "-C", str(self.dir), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", str(self.dir)], check=True)
        subprocess.run([*git, "add", "nbench_conf.py"], check=True)
        subprocess.run([*git, "commit", "-qm", "one"], check=True)
        commit = subprocess.run(
            [*git, "rev-parse", "--short", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        reports = self.dir / "reports"
        times = [datetime(2026, 1, 2, 3, 4, 5, 100), datetime(2026, 1, 2, 3, 4, 5, 200)]
        with mock.patch("nbench.meta.datetime") as clock:
            clock.datetime.now.side_effect = times
            for _ in times:
                code, _, err = self.nbench("run", "-C", str(self.config))
                self.assertIn(code, (0, 1), err)
        first, second = (
            json.loads(p.read_text())
            for p in sorted(reports.glob("*/results.json"))
            if not p.parent.is_symlink()
        )
        name = f"2026-01-02-030405-{commit}"
        self.assertEqual(
            sorted(
                p.name for p in reports.iterdir() if p.is_dir() and not p.is_symlink()
            ),
            [name, name + "-2"],
        )
        self.assertEqual(first["meta"]["started"], "2026-01-02-030405.000100")
        self.assertEqual(second["meta"]["started"], "2026-01-02-030405.000200")
        self.assertNotEqual(first["meta"]["id"], second["meta"]["id"])
        self.assertEqual((reports / "latest").resolve().name, name + "-2")
        # the runs, the latest first; each named by its id
        _, out, _ = self.nbench("query", "runs", "--dir", str(reports), "--json")
        ids = [r["id"] for r in json.loads(out)["runs"]]
        self.assertEqual(ids, [second["meta"]["id"], first["meta"]["id"]])
        # the first by a prefix of its id; the latest of the commit by it
        for ref, run in ((ids[1][:8], ids[1]), (commit, ids[0])):
            _, out, _ = self.nbench(
                "query",
                "case",
                "-s",
                "work",
                "-c",
                "n3",
                "-r",
                ref,
                "--dir",
                str(reports),
                "--json",
            )
            self.assertEqual(json.loads(out)["run"], run)
        page = packed_data((reports / "explorer.html").read_text())
        self.assertEqual([r["href"] for r in page["runs"]], [f"{name}/", f"{name}-2/"])
        # each kept once in a history, in the order they ran
        archive = self.dir / "history.tar.zst"
        for added in ("2 runs", "0 runs"):
            _, out, _ = self.nbench(
                "history", "add", str(reports), "--to", str(archive)
            )
            self.assertIn(added, out)
        _, out, _ = self.nbench("query", "runs", "--dir", str(archive), "--json")
        self.assertEqual([r["id"] for r in json.loads(out)["runs"]], ids)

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
        # a run that cannot start fails, saying why
        nothing = jobs.start_run(suites="^nothing$")
        self.assertEqual(wait(jobs, nothing["id"])["state"], "failed")
        answer = jobs.job(nothing["id"])
        self.assertEqual((answer["exit"], answer["run"]), (1, None))
        self.assertIn("nbench: nothing to run", answer["log"])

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

    @unittest.skipUnless(os.environ.get("NBENCH_EXAMPLE"), "NBENCH_EXAMPLE not set")
    def test_subcases_of_repetitions_in_one_process(self):
        code, _, _ = self.nbench(
            "run",
            "-C",
            str(self.config),
            "--out",
            str(self.dir / "r"),
            "-s",
            "cases",
            "-f",
            "^latency$",
            "-r",
            "2",
            "--in-process",
        )
        self.assertEqual(code, 0)
        with open(self.dir / "r" / "results.csv") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(
            sorted(r["repetition"] for r in rows if r["case"] == "latency/mix"),
            ["0", "1"],
        )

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


@unittest.skipUnless(os.environ.get("NBENCH_EXAMPLE"), "NBENCH_EXAMPLE not set")
class Counted(unittest.TestCase):
    """The config's counters, counted by the example harness program: each
    a key of the results, or warned of as not counted (a host without a
    PMU); more than the limit in passes."""

    def test_counters_in_passes(self):
        directory = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, directory)
        config = directory / "nbench_conf.py"
        config.write_text(
            textwrap.dedent(
                f"""
                from nbench import *
                config = Config(
                    default_variants=lambda run: [("one", "1")],
                    counters=Counters({{"ins": "instructions:u",
                                        "cyc": "cycles:u",
                                        "brm": "branch-misses:u"}}, limit=2),
                    suites=[Native("work", {os.environ["NBENCH_EXAMPLE"]!r},
                                   include="^hash$", min_time="10ms")],
                    reports="reports", cache="cache",
                )
                """
            )
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["list", "-C", str(config)])
            code = cli.main(
                ["run", "-C", str(config), "--out", str(directory / "r"), "-r", "1"]
            )
        self.assertIn("hash [core, 2 passes]", out.getvalue())
        self.assertEqual(code, 0)
        doc = json.loads((directory / "r" / "results.json").read_text())
        suite = doc["suites"][0]
        hash_ = suite["cases"]["hash"]["one"]
        warned = " ".join(doc["warnings"])
        for key in ("ins", "cyc", "brm"):
            if key in hash_:
                self.assertGreater(hash_[key], 0)
                self.assertEqual(suite["metrics"][key]["unit"], "/op")
            else:
                self.assertRegex(warned, rf"did not count [^:]*\b{key}\b")
        # the harness's own six are not counted beside them
        self.assertNotIn("instructions", hash_)
        raw = directory / "r" / "raw" / "work"
        self.assertTrue((raw / "one-0.2-hash.txt").is_file())


WINDOWS_EXAMPLE, NO_WINDOWS = windows_program("nbench_example")
WINDOWS_PROTOCOL, _ = windows_program("nbench_protocol")


@unittest.skipUnless(WINDOWS_EXAMPLE and WINDOWS_PROTOCOL, NO_WINDOWS)
class Windows(unittest.TestCase):
    """nbench run, from WSL, of Windows builds of the harness: each pinned
    to the CPUs the scheduler gives it, by the program itself (--cpus);
    killed at its timeout; refused a memory limit it cannot be held to."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.config = self.dir / "nbench_conf.py"
        self.config.write_text(
            textwrap.dedent(
                f"""
                from nbench import *
                config = Config(
                    name="w",
                    variant=lambda name, value: Variant(name),
                    default_variants=lambda run: [("one", "1")],
                    suites=[
                        Native("work", {WINDOWS_EXAMPLE!r}, min_time="10ms",
                               include="^(hash|sum/4096)$"),
                        Native("edges", {WINDOWS_PROTOCOL!r},
                               include="^(affinity|sleep)$",
                               timeout={{"sleep": "1s"}}),
                    ],
                    reports="reports", cache="cache",
                )
                """
            )
        )

    def run_(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(
                ["run", "-C", str(self.config), "--out", str(self.dir / "r"), *args]
            )
        return code, err.getvalue()

    def rows(self):
        with open(self.dir / "r" / "results.csv") as file:
            return {r["case"]: r for r in csv.DictReader(file)}

    def test_runs_pinned_with_cycles_and_time(self):
        code, err = self.run_("-f", "^(hash|sum/4096|affinity)$", "-r", "1")
        self.assertEqual(code, 0, err)
        rows = self.rows()
        for case in ("hash", "sum/4096"):
            self.assertFalse(rows[case].get("error"), case)
            self.assertGreater(float(rows[case]["ns_per_op"]), 0)
            self.assertGreater(float(rows[case]["cycles"]), 0)
            self.assertFalse(rows[case].get("instructions"))
        pinned = rows["affinity"]
        self.assertEqual(float(pinned["cpus"]), 1)
        self.assertIn(int(float(pinned["first_cpu"])), os.sched_getaffinity(0))
        doc = json.loads((self.dir / "r" / "results.json").read_text())
        self.assertIn("not counted on Windows", json.dumps(doc["warnings"]))

    def test_counters_by_name(self):
        """A Windows program counts the config's counters by name: cycles,
        and no other."""
        text = self.config.read_text().replace(
            "suites=[",
            'counters=Counters({"cycles": "cycles:u", "ins": "instructions:u"}),\n'
            "suites=[",
        )
        self.config.write_text(text)
        code, err = self.run_("-f", "^hash$", "-r", "1")
        self.assertEqual(code, 0, err)
        rows = self.rows()
        self.assertGreater(float(rows["hash"]["cycles"]), 0)
        self.assertFalse(rows["hash"].get("ins"))
        doc = json.loads((self.dir / "r" / "results.json").read_text())
        self.assertRegex(json.dumps(doc["warnings"]), r"did not count ins\b")

    def test_a_run_past_its_timeout_is_killed(self):
        start = time.monotonic()
        self.run_("-f", "^sleep$", "-r", "1")
        self.assertLess(time.monotonic() - start, 30)
        self.assertIn("timed out after 1 s", self.rows()["sleep"]["error"])
        # the Windows process with the WSL process that started it
        if shutil.which("tasklist.exe"):
            time.sleep(0.5)
            left = subprocess.run(
                ["tasklist.exe", "/FI", "IMAGENAME eq nbench_protocol.exe", "/NH"],
                capture_output=True,
                text=True,
            ).stdout
            self.assertNotIn("nbench_protocol.exe", left)

    def test_a_memory_limit_stops_the_run(self):
        code, err = self.run_("-f", "^hash$", "-r", "1", "--memory", "1G")
        self.assertEqual(code, 1)
        self.assertIn("suite work, but cannot bind its program", err)
        self.assertIn("a Windows program", err)
        self.assertFalse((self.dir / "r" / "results.json").exists())
