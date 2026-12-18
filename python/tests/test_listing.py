#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""What a tool that runs some cases reads: the cases of a config, each with
its program and where it is registered (nbench list --json, of a program's
--list); cases run by their exact names (--case, --case-stdin); and each
case's outcome of a run (nbench run --json). NBENCH_PROTOCOL, else the
program beside NBENCH_EXAMPLE, when set, is the program of
cpp/tests/protocol.cpp."""

import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from nbench import cli, parsers
from support import CONFIG, ROOT


def protocol_program():
    if os.environ.get("NBENCH_PROTOCOL"):
        return os.environ["NBENCH_PROTOCOL"]
    if os.environ.get("NBENCH_EXAMPLE"):
        beside = Path(os.environ["NBENCH_EXAMPLE"]).with_name("nbench_protocol")
        if beside.exists():
            return str(beside)
    return None


class Listing(unittest.TestCase):
    """parsers.listing: the lines of --list."""

    def test_cases_and_where(self):
        out = (
            '{"protocol":4}\n'
            '{"case":"a/\\"q\\"\\\\b","file":"/s/x\\\\\\"y.cpp","line":7}\n'
            '{"case":"b","file":"b.cpp","line":1}\n'
        )
        self.assertEqual(
            parsers.listing(out),
            [('a/"q"\\b', '/s/x\\"y.cpp', 7), ("b", "b.cpp", 1)],
        )
        self.assertEqual(parsers.listing('{"protocol":4}\n'), [])

    def test_another_version_or_none(self):
        # a program of an older header: its names, or its version
        for out in ("hash\nsum/64\n", '{"case":"a"}\n', ""):
            with self.assertRaisesRegex(
                ValueError, "says no nbench protocol version: built with an older"
            ):
                parsers.listing(out)
        with self.assertRaisesRegex(
            ValueError, "speaks nbench protocol 3, this nbench reads 4: rebuild"
        ):
            parsers.listing('{"protocol":3}\n')
        with self.assertRaisesRegex(ValueError, "protocol 5, .*: update nbench"):
            parsers.listing('{"protocol":5}\n')

    def test_a_line_that_is_no_case(self):
        with self.assertRaisesRegex(ValueError, "line 3 is no case: oops"):
            parsers.listing('{"protocol":4}\n{"case":"a","file":"f","line":1}\noops\n')
        with self.assertRaisesRegex(ValueError, 'line 2 is no case: {"case":"a"}'):
            parsers.listing('{"protocol":4}\n{"case":"a"}\n')


class Selected(unittest.TestCase):
    """Configs of programs that list as the harness does, or as an older
    one does; cases asked for by name; the outcome of each case of a run."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.calls = self.dir / "calls"

    def program(self, name, listing):
        """A program whose --list prints `listing` and whose runs print a
        result; it records each command line."""
        program = self.dir / name
        (self.dir / f"{name}.list").write_text(listing)
        program.write_text(
            "#!/bin/sh\n"
            f'echo "$*" >> "{self.calls}"\n'
            f'if [ "$1" = --list ]; then cat "{self.dir}/{name}.list"; exit; fi\n'
            "echo '{\"protocol\": 4}'\n"
            'echo \'{"case": "\'"$2"\'", "operations": 1, "ns": 5}\'\n'
        )
        program.chmod(0o755)
        return program

    def listed(self, *names):
        """--list of these cases, each at a line of f.cpp."""
        return "".join(
            [json.dumps({"protocol": 4}) + "\n"]
            + [
                json.dumps({"case": n, "file": "f.cpp", "line": i}) + "\n"
                for i, n in enumerate(names, 1)
            ]
        )

    def nbench(self, *args, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            mock.patch("sys.stdin", io.StringIO(stdin)),
        ):
            code = cli.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def config(self, suites):
        (self.dir / "nbench_conf.py").write_text(
            textwrap.dedent(f"""
            from nbench import *

            def measure(case, variant):
                return {{"work": 1}}

            config = Config(
                default_variants=lambda run: [("one", "1")], repetitions=1,
                suites=[{suites}],
                reports="reports", cache="cache")
            """)
        )
        return self.dir / "nbench_conf.py"

    def lines(self, out):
        return [json.loads(line) for line in out.splitlines()]

    def test_listed_with_where_each_is(self):
        current = self.program(
            "current",
            '{"protocol":4}\n'
            '{"case":"q\\"\\\\x","file":"/s/a b.cpp","line":12}\n'
            '{"case":"b/threads:2","file":"/s/a b.cpp","line":12}\n',
        )
        gbench = self.dir / "gbench"
        gbench.write_text(
            "#!/bin/sh\n"
            f'echo "$*" >> "{self.calls}"\n'
            'if [ "$1" = --benchmark_list_tests ]; then echo g; exit; fi\n'
        )
        gbench.chmod(0o755)
        config = self.config(
            f'Native("now", "{current}"), Python("py", ["p"], measure), '
            'Command("cmd", "true", values={"n": [1]}), '
            f'GoogleBenchmark("gb", "{gbench}"), '
            'Command("tools", {"t": ("true", "nbench-no-such-tool")})'
        )
        code, out, err = self.nbench("list", "-C", config, "--json")
        self.assertEqual(code, 0, err)
        here = str(self.dir)
        self.assertEqual(
            self.lines(out),
            [
                {
                    "suite": "now",
                    "case": 'q"\\x',
                    "name": 'now/q"\\x',
                    "variant": "one",
                    "program": f"{here}/current",
                    "file": "/s/a b.cpp",
                    "line": 12,
                },
                {
                    "suite": "now",
                    "case": "b/threads:2",
                    "name": "now/b/threads:2",
                    "variant": "one",
                    "program": f"{here}/current",
                    "file": "/s/a b.cpp",
                    "line": 12,
                },
                # a Python suite's case, where its measure is defined
                {
                    "suite": "py",
                    "case": "p",
                    "name": "py/p",
                    "variant": "one",
                    "file": str(config),
                    "line": 4,
                },
                # no place where the suite gives none
                {"suite": "cmd", "case": "1", "name": "cmd/1", "variant": "one"},
                {
                    "suite": "gb",
                    "case": "g",
                    "name": "gb/g",
                    "variant": "one",
                    "program": f"{here}/gbench",
                },
                # then what is skipped, and why
                {
                    "skipped": {
                        "suite": "tools",
                        "case": "t",
                        "variant": "one",
                        "reason": "nbench-no-such-tool is not installed",
                    }
                },
            ],
        )
        # listing runs no case
        self.assertEqual(
            sorted(self.calls.read_text().splitlines()),
            ["--benchmark_list_tests", "--list"],
        )
        # the text
        code, out, _ = self.nbench("list", "-C", config, "-s", "now")
        self.assertEqual(
            out.splitlines(),
            [
                "now (native, 2 cases, primary ns_per_op): one",
                '  q"\\x [core]',
                "  b/threads:2 [group]",
            ],
        )

    def test_a_program_of_another_protocol(self):
        # an older harness: names alone, which stop the run, saying why
        older = self.program("older", "a\nb\n")
        config = self.config(f'Native("old", "{older}"), Python("py", ["p"], measure)')
        for command in ("list", "run"):
            code, _, err = self.nbench(command, "-C", config)
            self.assertEqual(code, 1)
            self.assertEqual(
                err.splitlines()[-1],
                f"nbench: suite old under one: {older} --list: the program says "
                "no nbench protocol version: built with an older nbench header? "
                "rebuild it with this nbench's cpp/include/nbench (protocol 4)",
            )
        self.assertNotIn("--run", self.calls.read_text())

    def test_cases_by_name(self):
        program = self.program("prog", self.listed("a", "a/b", 'q"x', "spaced name"))
        config = self.config(
            f'Native("s", "{program}"), Native("t", "{program}"), '
            'Python("py", ["p"], measure)'
        )

        def ran(*args, stdin=""):
            code, out, err = self.nbench(
                "list", "-C", config, "--json", *args, stdin=stdin
            )
            self.assertEqual(code, 0, err)
            return [x["name"] for x in self.lines(out)]

        # a case's name, of every suite that has it, or suite/name
        self.assertEqual(ran("--case", "a/b"), ["s/a/b", "t/a/b"])
        self.assertEqual(ran("--case", "s/a", "--case", "py/p"), ["s/a", "py/p"])
        # one a line; a \r before its end and empty lines left out
        self.assertEqual(
            ran("--case-stdin", stdin='t/q"x\r\n\nt/spaced name\n'),
            ['t/q"x', "t/spaced name"],
        )
        self.assertEqual(
            ran("--case", "s/a", "--case-stdin", stdin="t/a\n"), ["s/a", "t/a"]
        )
        # an unknown name is an error naming it
        code, _, err = self.nbench(
            "list", "-C", config, "--case", "s/a", "--case", "s/nope", "--case", "x"
        )
        self.assertEqual(code, 1)
        self.assertEqual(err, "nbench: no such case: s/nope, x\n")
        code, _, err = self.nbench("list", "-C", config, "--case-stdin", stdin="\n")
        self.assertEqual(err, "nbench: --case-stdin: no case named on standard input\n")
        code, _, err = self.nbench("list", "-C", config, "-f", "a", "--case", "s/a")
        self.assertEqual(err, "nbench: -f, or --case and --case-stdin: not both\n")
        # a run of names: exactly those, its selection the filter of them all,
        # whatever their order
        code, _, err = self.nbench(
            "run",
            "-C",
            config,
            "--out",
            self.dir / "r1",
            "--case",
            "t/a",
            "--case",
            's/q"x',
        )
        self.assertEqual(code, 0, err)
        doc = json.loads((self.dir / "r1" / "results.json").read_text())
        self.assertEqual(
            {s["name"]: list(s["cases"]) for s in doc["suites"]},
            {"s": ['q"x'], "t": ["a"]},
        )
        self.assertEqual(doc["meta"]["selection"]["filter"], '^(s/q"x|t/a)$')
        code, _, _ = self.nbench(
            "run",
            "-C",
            config,
            "--out",
            self.dir / "r2",
            "--case-stdin",
            stdin='s/q"x\nt/a\n',
        )
        doc = json.loads((self.dir / "r2" / "results.json").read_text())
        self.assertEqual(doc["meta"]["selection"]["filter"], '^(s/q"x|t/a)$')

    def test_outcome_of_each_case(self):
        config = self.dir / "nbench_conf.py"
        config.write_text(
            textwrap.dedent(CONFIG)
            .replace("NATIVE", "")
            .replace("{{", "{")
            .replace("}}", "}")
        )

        def run(*args):
            code, out, err = self.nbench(
                "run", "-C", config, "--json", "--quick", *args
            )
            return code, self.lines(out), err

        text = config.read_text().splitlines()
        defined = text.index("def operations(case, variant):") + 1
        code, lines, err = run("-s", "^(work|operations|same)$", "-v", "one=1")
        self.assertEqual(code, 0, err)
        # the text goes to stderr
        self.assertIn("report.md", err)
        failures = [x for x in lines if "failure" in x]
        self.assertEqual(
            failures,
            [
                {
                    "failure": "operations/runtime/unique",
                    "variant": "one",
                    "text": "operations/runtime/unique/broken [one] error: no record",
                    "file": str(config),
                    "line": defined,
                }
            ],
        )
        ends = [x for x in lines if "end" in x]
        self.assertEqual(
            [(x["end"], x["outcome"]) for x in ends],
            [
                ("work/n3", "passed"),
                ("work/n5", "passed"),
                ("same/1", "passed"),
                ("operations/runtime/unique", "failed"),
            ],
        )
        self.assertEqual(ends[0]["suite"], "work")
        self.assertEqual(ends[0]["case"], "n3")
        first = lines[-1]
        self.assertEqual(
            {k: first[k] for k in ("cases", "passed", "failed", "gone", "status")},
            {"cases": 4, "passed": 3, "failed": 1, "gone": 0, "status": 0},
        )
        self.assertNotIn("against", first)
        self.assertTrue(Path(first["out"], "results.json").exists())
        # twice the work, against the run before, a gate of work: each case
        # that got worse fails, with nbench's line of it; variants that
        # disagree fail too
        code, lines, err = run(
            "-s",
            "^(work|same)$",
            "-v",
            "one=2",
            "-v",
            "two=1",
            "--reference",
            "one",
            "--baseline",
            "previous",
            "--fail-on",
            "regression",
            "--fail-metrics",
            "work",
        )
        self.assertEqual(code, 1, err)
        failures = [x for x in lines if "failure" in x]
        self.assertEqual(
            [(x["failure"], x.get("variant"), x.get("metric")) for x in failures],
            [
                ("work/n3", "one", "work"),
                ("work/n5", "one", "work"),
                ("same/1", None, None),
            ],
        )
        self.assertEqual(
            failures[0]["text"],
            "work/n3 [one] work: 3 -> 6 (+100%), past its noise of 0%",
        )
        self.assertEqual(
            {k: failures[0][k] for k in ("was", "now", "change", "noise")},
            {"was": 3, "now": 6, "change": 1, "noise": 0},
        )
        self.assertEqual(
            failures[2]["text"],
            "same/1 count: the variants disagree (one: 2; two: 1)",
        )
        self.assertEqual(
            [(x["end"], x["outcome"]) for x in lines if "end" in x],
            [("work/n3", "failed"), ("work/n5", "failed"), ("same/1", "failed")],
        )
        self.assertEqual(lines[-1]["against"], [first["run"]])
        self.assertEqual(lines[-1]["status"], 1)
        # without a gate of regressions, worse is no failure
        code, lines, _ = run(
            "-s",
            "^work$",
            "-v",
            "one=4",
            "--baseline",
            "previous",
            "--fail-metrics",
            "work",
        )
        self.assertEqual(code, 0)
        self.assertEqual([x for x in lines if "failure" in x], [])


@unittest.skipUnless(protocol_program(), "no nbench_protocol program")
class Placed(unittest.TestCase):
    """nbench list --json of the program of cpp/tests/protocol.cpp: every
    instance of an NBENCH at its line, a name escaped."""

    def test_where_each_case_is(self):
        directory = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, directory)
        config = directory / "nbench_conf.py"
        config.write_text(
            textwrap.dedent(f"""
            from nbench import *
            config = Config(default_variants=lambda run: [("one", "1")],
                            suites=[Native("edges", {protocol_program()!r},
                                           include="^list/")],
                            reports="reports", cache="cache")
            """)
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["list", "-C", str(config), "--json"])
        self.assertEqual(code, 0, err.getvalue())
        lines = [json.loads(x) for x in out.getvalue().splitlines()]
        source = ROOT / "cpp" / "tests" / "protocol.cpp"
        text = source.read_text().splitlines()
        macro = text.index(next(t for t in text if t.startswith("NBENCH((sized"))) + 1
        quoted = text.index(next(t for t in text if 'NBENCH(hash, "list/' in t)) + 1
        sized = [
            f"list/sized<int, long>/{a}/threads:{t}" for a in (1, 2) for t in (1, 2)
        ]
        self.assertEqual([x["case"] for x in lines], [*sized, 'list/"quoted"\\name'])
        program = os.path.abspath(protocol_program() or "")
        self.assertTrue(all(x["program"] == program for x in lines))
        self.assertTrue(
            all(Path(x["file"]).resolve() == source.resolve() for x in lines[:5])
        )
        # of an NBENCH over two lines, the compiler's __LINE__: its first
        # line (GCC) or its last (Clang)
        self.assertIn(lines[0]["line"], (macro, macro + 1))
        self.assertEqual({x["line"] for x in lines[:4]}, {lines[0]["line"]})
        self.assertEqual(lines[4]["line"], quoted)
        self.assertTrue(re.fullmatch(r"edges/list/.*", lines[4]["name"]))


if __name__ == "__main__":
    unittest.main()
