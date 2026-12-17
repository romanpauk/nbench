#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Configs: variants of git commits, collectors, parsers of every suite,
derivations."""

import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from nbench import cli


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

    def test_commit_tree_with_submodules(self):
        """A commit's submodules, nested ones too, are in its tree at the
        commits it pins, read from their repositories in a worktree of the
        project; a pinned commit not here fails, saying which."""
        top = Path(tempfile.mkdtemp(prefix="nbench-repo-"))
        try:

            def git(where, *arguments):
                done = subprocess.run(
                    [
                        *("git", "-C", str(where), "-c", "user.name=t"),
                        *("-c", "user.email=t@t", "-c", "protocol.file.allow=always"),
                        *arguments,
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                return done.stdout.strip()

            def commit(where, files):
                for name, text in files.items():
                    (where / name).write_text(text)
                git(where, "add", "-A")
                git(where, "commit", "-qm", "c")
                return git(where, "rev-parse", "HEAD")

            for name in ("inner", "lib", "app"):
                (top / name).mkdir()
                git(top / name, "init", "-q")
            commit(top / "inner", {"inner.txt": "inner\n"})
            git(top / "lib", "submodule", "add", "-q", top / "inner", "deps/inner")
            pinned = commit(top / "lib", {"lib.txt": "pinned\n"})
            later = commit(top / "lib", {"lib.txt": "later\n"})
            git(top / "app", "submodule", "add", "-q", top / "lib", "third_party/lib")
            git(top / "app" / "third_party" / "lib", "checkout", "-q", pinned)
            commit(top / "app", {"app.txt": "app\n"})
            # a worktree of the project, its submodules checked out there
            git(top / "app", "worktree", "add", "-q", top / "work")
            git(top / "work", "submodule", "update", "-q", "--init", "--recursive")
            # its checkout of lib elsewhere: the tree is of the pinned commit
            git(top / "work" / "third_party" / "lib", "checkout", "-q", later)
            from nbench.variants import Context, PrepareError, worktree

            with open(top / "log", "w") as log:
                ctx = Context(top / "work", top / "cache", log)
                tree = Path(worktree("HEAD")(ctx, {})["tree"])
                self.assertEqual((tree / "app.txt").read_text(), "app\n")
                lib = tree / "third_party" / "lib"
                self.assertEqual((lib / "lib.txt").read_text(), "pinned\n")
                self.assertEqual((lib / "deps/inner/inner.txt").read_text(), "inner\n")

                # a pinned commit the repositories here do not have
                elsewhere = commit(top / "lib", {"lib.txt": "not fetched\n"})
                git(
                    top / "work",
                    "update-index",
                    "--cacheinfo",
                    f"160000,{elsewhere},third_party/lib",
                )
                git(top / "work", "commit", "-qm", "c")
                with self.assertRaises(PrepareError) as raised:
                    worktree("HEAD")(ctx, {})
                for said in ("third_party/lib", elsewhere[:12], "fetch"):
                    self.assertIn(said, str(raised.exception))
        finally:
            shutil.rmtree(top)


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

    def test_a_config_runs_twice_alike(self):
        """A run keeps what it prepares and makes to itself: the config's
        variants and suites stay as the config made them."""
        import sys

        from nbench.config import load
        from nbench.runner import Run

        program = self.dir / "prog"
        program.write_text(
            "#!/bin/sh\n"
            "echo '{\"protocol\": 4}'\n"
            'if [ "$1" = --list ]; then\n'
            '  echo \'{"case": "one", "file": "f.cpp", "line": 1}\'; exit\n'
            "fi\n"
            'echo \'{"case": "one", "iterations": 1, "operations": 1, "ns": 5}\'\n'
        )
        program.chmod(0o755)
        (self.dir / "nbench_conf.py").write_text(
            textwrap.dedent(f"""
            from nbench import *

            built = []

            def step(ctx, values):
                return {{"made": "m" + values["scale"]}}

            def binary(variant):
                built.append(variant.name)
                return "{program}"

            def measure(case, variant):
                return {{"v": int(variant.values["scale"]),
                         "m": len(variant.resolve("{{made}}{{root}}"))}}

            SHARED = [Variant("a", prepare=[step], scale="2")]
            config = Config(
                default_variants=lambda run: SHARED, repetitions=1,
                suites=[
                    Python("py", ["c"], measure, derive={{"w": "v * 2"}}),
                    Native("nat", binary),
                    Command("cmd", "echo {{made}}", parse=regex(r"m(?P<n>\\d+)"),
                            derive={{"twice": "n * 2"}}),
                ],
                reports="reports", cache="cache")
            """)
        )
        config = load(self.dir / "nbench_conf.py")
        module = sys.modules["nbench_conf"]
        documents = []
        for i in range(2):
            run = Run(config, out=self.dir / f"r{i}", verbose=False)
            documents.append(run.execute())
        first, second = documents
        for document in documents:
            for k in ("id", "date", "stamp", "started"):
                del document["meta"][k]
        self.assertEqual(first, second)
        suites = {s["name"]: s["cases"] for s in first["suites"]}
        self.assertEqual(suites["py"]["c"]["a"]["w"], 4)
        self.assertEqual(suites["cmd"]["cmd"]["a"]["twice"], 4)
        self.assertEqual(suites["nat"]["one"]["a"]["ns_per_op"], 5)
        self.assertEqual(first["meta"]["variants"]["a"]["values"]["made"], "m2")
        # binary(variant) once in each run; nothing written into the config
        self.assertEqual(module.built, ["a", "a"])
        (shared,) = module.SHARED
        self.assertEqual((shared.subst, shared.values), ({"scale": "2"},) * 2)
        self.assertFalse(any(hasattr(s, "expressions") for s in config.suites))

    def test_errors_say_why(self):
        config = self.dir / "nbench_conf.py"
        config.write_text("from nbench import *\nconfig = Config(suites=[])\n")
        for argv, said in (
            (["list", "-v", "plain"], "nbench: -v NAME=VALUE, not 'plain'\n"),
            (["list"], "nbench: no variants: give -v NAME=VALUE\n"),
            (["run", "-v", "a=1", "-v", "a=2"], "nbench: variant names repeat: a a\n"),
            (["report", str(self.dir)], f"nbench: no results in {self.dir}\n"),
        ):
            err = io.StringIO()
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err),
            ):
                code = cli.main(
                    [
                        *argv[:1],
                        *(["-C", str(config)] if argv[0] != "report" else []),
                        *argv[1:],
                    ]
                )
            self.assertEqual((code, err.getvalue()), (1, said), argv)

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
        line = '{"protocol": 4}\n{"case": "c", "iterations": 1, "ns": 5}\n'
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

    def test_counters_a_program_lacked(self):
        """What a native program says its counters lacked is a warning of
        the run, once for the cases it was of; their results stay as they
        are."""
        program = self.dir / "prog"
        program.write_text(
            "#!/bin/sh\n"
            "echo '{\"protocol\": 4}'\n"
            'if [ "$1" = --list ]; then\n'
            "  for c in a b c; do\n"
            '    echo \'{"case": "\'$c\'", "file": "f.cpp", "line": 1}\'\n'
            "  done; exit\n"
            "fi\n"
            'if [ "$2" = c ]; then\n'
            '  echo \'{"case": "c", "operations": 1, "ns": 5}\'; exit\n'
            "fi\n"
            'echo \'{"case": "\'$2\'", "operations": 1, "ns": 5, '
            '"per_op": {"cycles": 4}, '
            '"uncounted": {"instructions": "Too many open files"}, '
            '"scaled": {"cycles": 0.5}}\'\n'
        )
        program.chmod(0o755)
        doc, report = self.run_config(f"""
            config = Config(default_variants=lambda run: [("one", "x")],
                            repetitions=2,
                            suites=[Native("nat", "{program}")],
                            reports="reports", cache="cache")
        """)
        self.assertEqual(
            doc["warnings"],
            [
                "suite nat: the program did not count instructions: Too many "
                "open files (each thread opens a file for each counter: raise "
                "ulimit -n) (in a, b)",
                "suite nat: the program counted cycles only part of the time "
                "(the kernel multiplexed the core's counters) and scaled the "
                "counts (in a, b)",
            ],
        )
        cases = doc["suites"]["nat"]["cases"]
        self.assertEqual(cases["a"]["one"]["cycles"], 4)
        self.assertNotIn("warnings", cases["a"]["one"])
        self.assertIn("- suite nat: the program did not count", report)

    def test_perf_events_in_groups(self):
        from unittest import mock

        from nbench import Command, Counters, collectors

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
            suite = Command(
                "c",
                "true",
                counters=Counters(
                    {e.split(":")[0]: e for e in events}, source="perf", limit=3
                ),
            )
            perf = suite.counting
            assert isinstance(perf, collectors.PerfStat)
            self.assertEqual(suite.passes(), 3)
            self.assertEqual(suite.wrap(["x"], 1)[-3:], ["e3:u,e4:u,e5:u", "--", "x"])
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
                    "counters: the host does not count nope:u",
                    "counters: e4:u shared a counter (counted part of the run "
                    "and scaled): lower the limit",
                ],
            )
            # the default list: the first `limit` the host counts, one pass
            preferred = collectors.PerfStat(limit=2)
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
