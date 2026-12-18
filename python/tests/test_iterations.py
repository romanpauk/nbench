#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Runs that compare: a case runs the iterations of the run it is compared
with, so that its counts per operation (which hold what it does once over
its iterations) compare; what a run was asked to run, which run it is
compared with, and what is not compared (new, gone, of other iterations);
what a gate prints of what it judged (NBENCH_EXAMPLE, when set, is the
example harness program, run through a Native suite)."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace

from nbench import Config, GoogleBenchmark, Native, analysis, baselines, cli, present
from nbench.meta import relation
from nbench.metrics import Metrics
from nbench.model import History
from nbench.query import Query
from nbench.settings import Settings
from nbench.suites import Case
from support import CONFIG, document

SELECTION = {"suites": "", "filter": "", "quick": True, "variants": ["v"]}


def run_document(ident, cases, *, sizing=True, selection=None, date="01"):
    """A run of variant v on machine box: cases {suite: {case: result}};
    sizing: whether it kept iterations between runs (recorded by an nbench
    that does); selection: what it was asked to run (None: recorded before
    runs kept it)."""
    keys = {
        k
        for by_case in cases.values()
        for by_variant in by_case.values()
        for r in by_variant.values()
        for k in r
    }
    doc = document(["v"], {}, "v", Metrics().describe(keys | {"iterations"}))
    doc["suites"] = [
        {"name": name, "primary": "ns_per_op", "cases": dict(by_case)}
        for name, by_case in cases.items()
    ]
    meta = {"id": ident, "machine": "box", "date": f"2026-01-{date}", "quick": True}
    if sizing:
        meta["sizing"] = {"from": "", "calibrate": False, "limits": {}}
    if selection is not None:
        meta["selection"] = selection
    doc["meta"].update(meta)
    doc["schema"] = 1
    return {"schema": doc.pop("schema"), **doc}


def result(iterations, instructions, ns=10.0):
    return {
        "v": {
            "ns_per_op": ns,
            "instructions": instructions,
            "iterations": iterations,
            "operations": iterations,
            "rss_mb": 4,
        }
    }


class Sizing(unittest.TestCase):
    def test_a_case_runs_the_iterations_it_is_given(self):
        settings = Settings.of(Config())
        run = SimpleNamespace(
            settings=settings,
            expand=lambda text, _variant: text,
            sized={("s", "c", "v"): 4096},
        )
        variant = SimpleNamespace(name="v")
        argv = Native("s", "prog").argv(Case("c"), variant, run)
        self.assertEqual(argv, ["prog", "--run", "c", "--iterations", "4096"])
        # another case, or another variant, calibrates
        other = Native("s", "prog").argv(Case("d"), variant, run)
        self.assertIn("--min-time-ns", other)
        # fixed iterations are what a config says, whatever was kept
        fixed = Native("s", "prog", iterations={"^c$": 10})
        self.assertEqual(
            fixed.argv(Case("c"), variant, run)[-2:], ["--iterations", "10"]
        )
        gbench = GoogleBenchmark("s", "prog").argv(Case("c"), variant, run)
        self.assertIn("--benchmark_min_time=4096x", gbench)

    def test_the_limits_of_a_suite_as_given(self):
        config = SimpleNamespace(
            repetitions=2, quick_repetitions=3, min_time="0.1s", max_wall=None
        )
        suite = Native("s", "prog", min_time={".*": ("200ms", "50ms")})
        full = Settings.of(config)
        quick = Settings.of(config, quick=True)
        # quick and full runs share iterations: the same limits as given
        self.assertEqual(full.sizing(suite), quick.sizing(suite))
        forced = Settings.of(config, limits={"min_time": "5ms"})
        self.assertNotEqual(forced.sizing(suite), full.sizing(suite))
        self.assertTrue(Settings.of(config, calibrate=True).calibrate)


class Compared(unittest.TestCase):
    def test_other_iterations_are_not_compared_per_operation(self):
        before = run_document(
            "r0", {"s": {"same": result(1000, 100), "resized": result(1000, 100)}}
        )
        after = run_document(
            "r1",
            {
                "s": {
                    "same": result(1000, 110),
                    # its first fill over fewer iterations: more per operation
                    "resized": {"v": {**result(500, 120)["v"], "rss_mb": 40}},
                }
            },
        )
        h = History.of([(None, before), (None, after)])
        got = [(x.suite.cases[x.case], x.key) for x in analysis.changes(h, 1, 0)]
        # per operation it is not compared; its memory is
        self.assertEqual(sorted(got), [("resized", "rss_mb"), ("same", "instructions")])
        missing = analysis.uncompared(h, 1, 0)
        self.assertEqual(
            [(x.kind, x.case, x.was, x.now) for x in missing],
            [("resized", h.suites[0].index("resized"), 1000, 500)],
        )
        answer = Query(h).changes(1, 0)
        self.assertTrue(answer["counts_kept"])
        self.assertEqual(
            answer["uncompared"],
            [
                {
                    "kind": "resized",
                    "suite": "s",
                    "case": "resized",
                    "variant": "v",
                    "was": 1000,
                    "now": 500,
                }
            ],
        )

    def test_runs_recorded_before_compare_as_they_did(self):
        before = run_document("r0", {"s": {"c": result(1000, 100)}}, sizing=False)
        after = run_document("r1", {"s": {"c": result(700, 110)}}, sizing=False)
        h = History.of([(None, before), (None, after)])
        self.assertEqual([x.key for x in analysis.changes(h, 1, 0)], ["instructions"])
        self.assertEqual(analysis.uncompared(h, 1, 0), [])
        self.assertFalse(Query(h).changes(1, 0)["counts_kept"])

    def test_new_gone_and_outside_the_selection(self):
        everything = dict(SELECTION, quick=False)
        before = run_document(
            "r0",
            {
                "s": {"kept": result(10, 1), "dropped": result(10, 1)},
                "old": {"x": result(10, 1)},
            },
            selection=everything,
        )
        after = run_document(
            "r1",
            {"s": {"kept": result(10, 1), "added": result(10, 1)}, "fresh": {}},
            selection=everything,
        )
        after["suites"][1]["cases"] = {"y": result(10, 1), "z": result(10, 1)}
        h = History.of([(None, before), (None, after)])
        got = [
            (x.kind, x.suite.name, None if x.case is None else x.suite.cases[x.case])
            for x in analysis.uncompared(h, 1, 0)
        ]
        self.assertEqual(
            sorted(got, key=str),
            sorted(
                [
                    ("new", "s", "added"),
                    ("gone", "s", "dropped"),
                    ("gone", "old", None),
                    ("new", "fresh", None),
                ],
                key=str,
            ),
        )
        answer = Query(h).changes(1, 0)
        fresh = next(x for x in answer["uncompared"] if x["suite"] == "fresh")
        self.assertEqual((fresh["case"], fresh["cases"]), (None, 2))
        # a run of chosen suites lacks the others: not gone
        chosen = run_document(
            "r2",
            {"s": {"kept": result(10, 1), "dropped": result(10, 1)}},
            selection=dict(everything, suites="^s$"),
        )
        h = History.of([(None, before), (None, chosen)])
        self.assertEqual(analysis.uncompared(h, 1, 0), [])
        # a quick run after a full one: the cases it lacks may not be quick
        quick = run_document("r2", {"s": {"kept": result(10, 1)}}, selection=SELECTION)
        h = History.of([(None, before), (None, quick)])
        self.assertEqual(analysis.uncompared(h, 1, 0), [])
        # recorded before selections: a case its suite lacks is gone, a
        # suite is not (its suite filter is not known)
        old = run_document("r0", {"s": {"a": result(10, 1)}, "t": {}}, sizing=False)
        old["suites"][1]["cases"] = {"b": result(10, 1)}
        new = run_document("r1", {"s": {"c": result(10, 1)}}, sizing=False)
        old["meta"]["quick"] = new["meta"]["quick"] = False
        h = History.of([(None, old), (None, new)])
        self.assertEqual(
            [
                (x.kind, x.suite.name, x.suite.cases[x.case])
                for x in analysis.uncompared(h, 1, 0)
                if x.case is not None
            ],
            [("gone", "s", "a"), ("new", "s", "c")],
        )
        self.assertNotIn("t", [x.suite.name for x in analysis.uncompared(h, 1, 0)])


class Previous(unittest.TestCase):
    def history(self, *selections):
        return History.of(
            [
                (None, run_document(f"r{i}", {"s": {"c": result(1, 1)}}, selection=s))
                for i, s in enumerate(selections)
            ]
        )

    def test_a_run_of_what_this_run_asked_for_first(self):
        full = dict(SELECTION, quick=False)
        part = dict(full, suites="^s$")
        # a run of chosen suites is compared with the latest run of every
        # suite, not with the run of other suites after it
        h = self.history(full, dict(full, suites="^t$"), full)
        self.assertEqual(h.previous(2), 0)
        h = self.history(full, part, part)
        self.assertEqual(h.previous(2), 1)
        h = self.history(full, part, full)
        self.assertEqual(h.previous(2), 0)
        # a run of other variants does not cover; none covers: the latest
        h = self.history(dict(full, variants=["w"]), full)
        self.assertEqual(h.previous(1), 0)
        # recorded before runs kept their selection: the latest, as before
        h = self.history(None, part, None)
        self.assertEqual(h.previous(2), 1)

    def test_not_a_failed_gate(self):
        full = dict(SELECTION, quick=False)
        h = self.history(full, full, full)
        h.runs[1].failed_gate = True
        # the run of a failed gate is left out; named, it is the one
        self.assertEqual(h.previous(2), 0)
        q = Query(h)
        answer = q.changes(2, "previous")
        self.assertEqual((answer["against"], answer["skipped"]), ("r0", ["r1"]))
        self.assertEqual(q.changes(2, "r1")["skipped"], [])
        self.assertIn("skipped r1: its gate failed", "\n".join(present.changes(answer)))
        # a failed gate's run before an accepted one is not between them
        h = self.history(full, full, full, full)
        h.runs[0].failed_gate = True
        self.assertEqual(Query(h).changes(3, "previous")["skipped"], [])

    def test_the_baselines_of_a_reports_directory(self):
        work = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, work)
        full = dict(SELECTION, quick=False)
        for i, (selection, cases) in enumerate(
            [
                (full, {"c": result(1, 1), "d": result(1, 1)}),
                (dict(full, filter="c"), {"c": result(1, 1)}),
            ]
        ):
            doc = run_document(f"r{i}", {"s": cases}, selection=selection)
            doc["meta"]["started"] = f"2026-01-01-00000{i}"
            (work / f"r{i}").mkdir()
            (work / f"r{i}" / "results.json").write_text(json.dumps(doc))
        keys = [("s", "c", "v"), ("s", "d", "v"), ("s", "e", "v")]
        # each case its latest run that holds it, whatever it was asked for;
        # what is gone, of the latest that asked for all this run asks for
        new = {"id": "new", "machine": "box", "quick": True, "selection": full}
        found = baselines.choose(work, None, new, keys)
        self.assertEqual(
            found.chosen, {("s", "c", "v"): ("r1", "v"), ("s", "d", "v"): ("r0", "v")}
        )
        self.assertEqual((found.ids(), found.gone), (["r0", "r1"], "r0"))
        chosen = {**new, "selection": dict(full, filter="c")}
        self.assertEqual(baselines.choose(work, None, chosen, keys).gone, "r1")
        # recorded before runs kept their selection: no run covers it
        old = {"id": "new", "machine": "box", "quick": True}
        self.assertIsNone(baselines.choose(work, None, old, keys).gone)
        # a full run is not compared with quick runs
        whole = {**new, "quick": False}
        self.assertEqual(baselines.choose(work, None, whole, keys).chosen, {})
        # one named: of every case it holds
        named = baselines.choose(work, "r0", new, keys)
        self.assertEqual(set(named.chosen.values()), {("r0", "v")})
        self.assertTrue(named.named)

    def test_how_a_commit_stands_to_another(self):
        repo = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, repo)

        def git(*args):
            return subprocess.run(
                ["git", "-C", str(repo), *args],
                capture_output=True,
                text=True,
                check=True,
                env={
                    **os.environ,
                    "GIT_AUTHOR_NAME": "t",
                    "GIT_AUTHOR_EMAIL": "t@t",
                    "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@t",
                },
            ).stdout.strip()

        git("init", "-q", "-b", "main")
        commits = []
        for i in range(3):
            git("commit", "-q", "--allow-empty", "-m", f"c{i}")
            commits.append(git("rev-parse", "--short", "HEAD"))
        git("switch", "-q", "-c", "side", commits[0])
        git("commit", "-q", "--allow-empty", "-m", "side")
        side = git("rev-parse", "--short", "HEAD")
        self.assertEqual(relation(repo, commits[2], commits[2]), "the same commit")
        self.assertEqual(relation(repo, commits[0], commits[2]), "2 commits before it")
        self.assertEqual(relation(repo, commits[1], commits[2]), "1 commit before it")
        self.assertEqual(relation(repo, side, commits[2]), "not before it")
        self.assertEqual(relation(repo, "0" * 7, commits[2]), "")
        self.assertEqual(relation(repo, "", commits[2]), "")


class Gate(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, self.dir)

    def nbench(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def write(self, name, doc):
        (self.dir / name).mkdir()
        (self.dir / name / "results.json").write_text(json.dumps(doc))
        return self.dir / name

    def test_what_a_gate_judged_first_then_the_rest(self):
        full = dict(SELECTION, quick=False)
        many = {f"c{i:02}": result(1000, 100, ns=10) for i in range(70)}
        before = run_document("r0", {"s": many}, selection=full)
        before["suites"][0]["cases"]["gone"] = result(1000, 100)
        changed = {
            name: result(1000, 100, ns=10 * (1.1 + i / 100))
            for i, name in enumerate(many)
        }
        changed["c00"] = result(1000, 105)
        changed["c01"] = result(1000, 90)
        changed["c02"] = result(400, 300)
        changed["new"] = result(10, 1)
        after = run_document("r1", {"s": changed}, selection=full)
        after["calibrated"] = [
            {"suite": "s", "case": "c02", "variant": "v", "reason": "why not"}
        ]
        a, b = self.write("a", before), self.write("b", after)
        code, out, _ = self.nbench(
            "diff", a, b, "--fail-on", "regression", "--fail-metrics", "instructions"
        )
        lines = out.splitlines()
        self.assertEqual(code, 1)
        # the summary of every metric stays first, the verdict last
        # 67 times and 2 counts: the resized case's are not compared
        self.assertTrue(lines[0].startswith("69 metrics changed past their noise"))
        self.assertEqual(lines[-1], "1 worse of instructions")
        # every judged change, with the noise it moved past, before the rest
        self.assertEqual(
            lines[1],
            "judged (instructions): 1 worse, 1 better, 0 other past their noise",
        )
        self.assertEqual(
            lines[2],
            "  worse   s/c00 [v] instructions: 100 -> 105 /op (+5.0%), "
            "past its noise of 3%",
        )
        self.assertIn("better  s/c01 [v] instructions", lines[3])
        self.assertEqual(lines[4], "not compared: 1 new, 1 gone, 1 of other iterations")
        self.assertIn("  new     s/new [v]", lines)
        self.assertIn("  gone    s/gone [v]", lines)
        self.assertIn("  resized s/c02 [v]: 1000 iterations, now 400 (why not)", lines)
        self.assertIn("every metric, all 69 changes:", lines)
        code, out, _ = self.nbench(
            "diff", a, b, "--fail-metrics", "instructions", "--limit", "60"
        )
        self.assertIn("every metric, the 60 largest of 69 changes:", out)
        # gone fails only when asked to
        code, out, _ = self.nbench(
            "diff", a, b, "--fail-on", "regression", "--fail-metrics", "rss_mb"
        )
        self.assertEqual(code, 0, out)
        code, _, _ = self.nbench(
            "diff",
            a,
            b,
            "--fail-on",
            "regression",
            "--fail-metrics",
            "rss_mb",
            "--fail-gone",
        )
        self.assertEqual(code, 1)

    def test_a_failed_gate_is_no_baseline_unless_named(self):
        config = self.dir / "nbench_conf.py"
        config.write_text(
            textwrap.dedent(CONFIG)
            .replace("NATIVE", "")
            .replace("{{", "{")
            .replace("}}", "}")
        )
        reports = self.dir / "reports"

        def run(*args):
            # suite same: its variants disagree on a key of agree, which
            # fails --fail-on error
            code, out, _ = self.nbench(
                "run", "-C", config, "-s", "same", "--quick", *args
            )
            latest = sorted(reports.glob("*/results.json"))[-1]
            return code, out, json.loads(latest.read_text())["meta"]

        code, _, plain = run()
        self.assertEqual(code, 0)
        self.assertNotIn("gate", plain)
        code, out, failed = run("--fail-on", "error")
        self.assertEqual(code, 1)
        self.assertEqual(
            failed["gate"], {"fail_on": "error", "failed": True, "against": []}
        )
        self.assertIn("the gate failed", out)
        # the next one is compared with the run before the failed one
        code, out, after = run("--baseline", "previous")
        self.assertEqual(code, 0)
        self.assertIn(f"the baseline: run {plain['id']}, a quick run", out)
        self.assertIn(f"skipped {failed['id']}: its gate failed", out)
        self.assertEqual(after["sizing"]["from"], [plain["id"]])
        # named, it is the baseline
        code, out, _ = run("--baseline", "previous", "--baseline-run", failed["id"])
        self.assertIn(f"the baseline: run {failed['id']}", out)
        self.assertNotIn("skipped", out)
        # a gate that passed records so, and is a baseline as any run
        code, _, _ = self.nbench(
            "run", "-C", config, "-s", "work", "--quick", "--fail-on", "error"
        )
        self.assertEqual(code, 0)
        newest = max(reports.glob("*/results.json"), key=lambda p: p.parent.name)
        gate = json.loads(newest.read_text())["meta"]["gate"]
        self.assertFalse(gate["failed"])

    @unittest.skipUnless(os.environ.get("NBENCH_EXAMPLE"), "NBENCH_EXAMPLE not set")
    def test_a_run_takes_the_iterations_of_the_run_before(self):
        example = os.environ["NBENCH_EXAMPLE"]
        config = self.dir / "nbench_conf.py"
        config.write_text(
            textwrap.dedent(CONFIG)
            .replace(
                "NATIVE",
                f'Native("cases", "{example}", quick=["hash"], variants=["one"]),',
            )
            .replace("{{", "{")
            .replace("}}", "}")
        )
        reports = self.dir / "reports"

        def run(*args):
            # a wall time far past the minimum: a run held up by the host's
            # load still ends long before it
            code, out, err = self.nbench(
                "run", "-C", config, "-s", "cases", "--quick", *args
            )
            self.assertEqual(code, 0, err)
            latest = sorted(reports.glob("*/results.json"))[-1]
            return out, json.loads(latest.read_text())

        _, first = run("--min-time", "2ms", "--max-wall", "1s")
        self.assertEqual(first["meta"]["sizing"]["from"], [])
        self.assertEqual(
            first["meta"]["selection"],
            {
                "suites": "cases",
                "filter": "",
                "quick": True,
                "variants": ["one", "two"],
            },
        )
        iterations = first["suites"][0]["cases"]["hash"]["one"]["iterations"]
        _, second = run("--min-time", "2ms", "--max-wall", "1s")
        self.assertEqual(second["meta"]["sizing"]["from"], [first["meta"]["id"]])
        hashed = second["suites"][0]["cases"]["hash"]["one"]
        self.assertEqual(hashed["iterations"], iterations)
        self.assertEqual(second["calibrated"], [])
        # other limits: calibrated anew, and said why
        _, third = run("--min-time", "3ms", "--max-wall", "1s")
        self.assertEqual(
            [(c["case"], c["reason"]) for c in third["calibrated"]],
            [("hash", "the limits of its suite changed since")],
        )
        # the same limits as given, but a budget's: what took under a tenth
        # of the minimum time now, or past the wall time, calibrates anew
        # (one at a time, a budget of 3 runs: 1 ms each, then 200 ms)
        run("--serial", "--budget", "3ms")
        _, slower = run("--serial", "--budget", "600ms")
        self.assertRegex(
            slower["calibrated"][0]["reason"],
            r"^its \d+ iterations took .* ms there, under a tenth of its minimum "
            r"time of 100 ms$",
        )
        _, faster = run("--serial", "--budget", "3ms")
        self.assertRegex(
            faster["calibrated"][0]["reason"], r"past its wall time of 2 ms$"
        )
        # --calibrate: every case anew, from no run
        _, fourth = run("--min-time", "3ms", "--calibrate")
        self.assertEqual(fourth["meta"]["sizing"]["from"], [])
        self.assertTrue(fourth["meta"]["sizing"]["calibrate"])
        # a gate against a run: which run, and the commit it is of
        metric = (
            "instructions"
            if "instructions" in first["suites"][0]["cases"]["hash"]["one"]
            else "ns_per_op"
        )
        out, _ = run(
            "--min-time",
            "3ms",
            "--baseline",
            reports / sorted(p.name for p in reports.iterdir() if p.is_dir())[0],
            "--fail-on",
            "regression",
            # of other iterations than the baseline's: not compared, and
            # so not failed (its time could be, by the host's load)
            "--fail-metrics",
            metric,
        )
        self.assertIn(f"the baseline: run {first['meta']['id']}, a quick run", out)
        self.assertIn(f"judged ({metric}): 0 worse", out)
        self.assertIn("resized cases/hash [one]", out)


if __name__ == "__main__":
    unittest.main()
