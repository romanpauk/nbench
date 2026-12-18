#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Hardware counters: Counters, where a suite's come from and what counts
them, perf events resolved to the harness's (perf's perf_event_attr, else
the kernel's generic events and sysfs), passes, and their metrics."""

import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from nbench import (
    Command,
    Config,
    Counters,
    GoogleBenchmark,
    Metric,
    Native,
    Programs,
    Python,
    cli,
    counters,
)
from nbench.collectors import PerfStat
from nbench.counters import InProcess, perf_attrs, resolve, table
from nbench.metrics import EVENTS

LINE = "-" * 60

# perf 7.3, AMD: instructions:u, which perf takes from the PMU's sysfs events
AMD = f"""Using CPUID AuthenticAMD-26-44-0
Attempt to add: cpu/instructions/
..after resolving event: cpu/event=0xc0/
instructions -> cpu/instructions/
Control descriptor is not initialized
{LINE}
perf_event_attr:
  type                             4 (cpu)
  size                             144
  config                           0xc0 (instructions)
  sample_type                      IDENTIFIER
  read_format                      TOTAL_TIME_ENABLED|TOTAL_TIME_RUNNING
  disabled                         1
  inherit                          1
  exclude_kernel                   1
  exclude_hv                       1
  enable_on_exec                   1
{LINE}
sys_perf_event_open: pid 1397009  cpu -1  group_fd -1  flags 0x8 = 3
instructions:u: -1: 138438 540834 540834
"""

# a PMU event of config1 and config2, which perf prints in braces
CONFIGS = f"""{LINE}
perf_event_attr:
  type                             4 (cpu)
  size                             144
  config                           0x1 (l1-instruction-load-ops)
  disabled                         1
  exclude_kernel                   1
  exclude_hv                       1
  {{ bp_addr, config1 }}             0x5
  {{ bp_len, config2 }}              0x7
{LINE}
sys_perf_event_open: pid 1399670  cpu -1  group_fd -1  flags 0x8 = 3
"""

# a hybrid CPU: cycles is an event of each core's PMU
HYBRID = f"""Using CPUID GenuineIntel-6-B7-1
{LINE}
perf_event_attr:
  type                             0 (PERF_TYPE_HARDWARE)
  size                             136
  config                           0xa00000000 (cpu_atom/PERF_COUNT_HW_CPU_CYCLES/)
  disabled                         1
  inherit                          1
  exclude_kernel                   1
  exclude_hv                       1
  enable_on_exec                   1
  exclude_guest                    1
{LINE}
sys_perf_event_open: pid 4242  cpu -1  group_fd -1  flags 0x8 = 3
{LINE}
perf_event_attr:
  type                             0 (PERF_TYPE_HARDWARE)
  size                             136
  config                           0x400000000 (cpu_core/PERF_COUNT_HW_CPU_CYCLES/)
  disabled                         1
  inherit                          1
  exclude_kernel                   1
  exclude_hv                       1
  enable_on_exec                   1
  exclude_guest                    1
{LINE}
sys_perf_event_open: pid 4242  cpu -1  group_fd -1  flags 0x8 = 4
"""

# an older perf, which leaves out fields of 0 (cycles' type and config)
OLD = f"""{LINE}
perf_event_attr:
  size                             112
  sample_type                      IDENTIFIER
  disabled                         1
  exclude_kernel                   1
  exclude_hv                       1
{LINE}
sys_perf_event_open: pid 77  cpu -1  group_fd -1  flags 0x8 = 3
"""

# perf trying again: an event without its exclude bits, then of
# exclude_kernel; instructions, then cpu-clock in place of it; its dummy
# event; an event it could not open, then the next one
RETRIES = f"""{LINE}
perf_event_attr:
  type                             0
  config                           0
{LINE}
sys_perf_event_open: pid 1  cpu -1  group_fd -1  flags 0x8
sys_perf_event_open failed, error -13
{LINE}
perf_event_attr:
  type                             0
  config                           0
  exclude_kernel                   1
{LINE}
sys_perf_event_open: pid 1  cpu -1  group_fd -1  flags 0x8 = 3
{LINE}
perf_event_attr:
  type                             0
  config                           0x1
{LINE}
sys_perf_event_open failed, error -2
{LINE}
perf_event_attr:
  type                             1 (PERF_TYPE_SOFTWARE)
  config                           0 (PERF_COUNT_SW_CPU_CLOCK)
{LINE}
sys_perf_event_open: pid 1  cpu -1  group_fd -1  flags 0x8 = 4
{LINE}
perf_event_attr:
  type                             1 (PERF_TYPE_SOFTWARE)
  config                           0x9 (PERF_COUNT_SW_DUMMY)
{LINE}
sys_perf_event_open: pid 1  cpu -1  group_fd -1  flags 0x8 = 5
{LINE}
perf_event_attr:
  type                             4
  config                           0xc0
{LINE}
sys_perf_event_open failed, error -2
{LINE}
perf_event_attr:
  type                             4
  config                           0x1a8
  exclude_user                     1
{LINE}
sys_perf_event_open: pid 1  cpu -1  group_fd -1  flags 0x8 = 6
"""


def fields(attr):
    return (attr["type"], attr["config"], attr["config1"], attr["config2"])


def perf_says(outputs):
    """subprocess.run of a perf that prints outputs[event] for `perf stat
    -vv -e event`, and an event syntax error for another."""

    def run(argv, **_):
        event = argv[argv.index("-e") + 1]
        if event in outputs:
            return subprocess.CompletedProcess(argv, 0, "", outputs[event])
        return subprocess.CompletedProcess(argv, 129, "", "event syntax error")

    return run


class Validation(unittest.TestCase):
    def test_counters(self):
        Counters({"llc_misses": "LLC-load-misses:u", "x2": "cpu/event=0x1,umask=2/u"})
        cases: list[dict[str, Any]] = [
            {"events": {"Big": "cycles"}},
            {"events": {"a-b": "cycles"}},
            {"events": {"x" * 64: "cycles"}},
            {"events": {"minor_faults": "minor-faults:u"}},
            {"events": {"x": ""}},
            {"events": {"x": "cycles:u instructions:u"}},
            {"events": {"x": "cycles:u,instructions:u"}},
            {"events": {"x": "{cycles,instructions}:u"}},
            {"events": ["cycles:u"]},
            {"source": "kernel"},
            {"limit": 0},
            {"limit": True},
        ]
        for given in cases:
            with self.subTest(given=given), self.assertRaises(ValueError):
                Counters(**given)


class Sources(unittest.TestCase):
    def suites(self):
        return [
            Native("native", "bench"),
            Command("command", "true"),
            Programs("programs", {"p": "true"}),
            GoogleBenchmark("gbench", "gb"),
            Python("python", ["c"], dict),
        ]

    def counting(self, config):
        return {
            s.name: type(s.counting).__name__ if s.counting else None
            for s in config.suites
        }

    def test_of_the_config(self):
        events = {"x": "instructions:u"}
        # by default the harness for Native, perf for Programs
        self.assertEqual(
            self.counting(Config(suites=self.suites())),
            {
                "native": "InProcess",
                "command": None,
                "programs": "PerfStat",
                "gbench": None,
                "python": None,
            },
        )
        config = Config(suites=self.suites(), counters=Counters(events))
        native, programs = config.suites[0].counting, config.suites[2].counting
        assert isinstance(native, InProcess) and isinstance(programs, PerfStat)
        self.assertEqual(native.counters.events, events)
        self.assertEqual(programs.wanted, events)
        # perf: every suite that runs a program
        self.assertEqual(
            self.counting(
                Config(suites=self.suites(), counters=Counters(source="perf"))
            ),
            {
                "native": "PerfStat",
                "command": "PerfStat",
                "programs": "PerfStat",
                "gbench": "PerfStat",
                "python": None,
            },
        )
        # the harness: a suite that cannot count with it counts nothing
        self.assertEqual(
            self.counting(
                Config(suites=self.suites(), counters=Counters(source="harness"))
            ),
            {
                "native": "InProcess",
                "command": None,
                "programs": None,
                "gbench": None,
                "python": None,
            },
        )
        self.assertEqual(
            set(self.counting(Config(suites=self.suites(), counters=None)).values()),
            {None},
        )

    def test_of_a_suite(self):
        perf = Counters(source="perf")
        config = Config(
            counters=perf,
            suites=[
                Native("none", "b", counters=None),
                Native("own", "b", counters=Counters({"x": "cycles:u"})),
                Native("inherits", "b"),
                Command(
                    "command", "true", counters=Counters({"x": "cycles:u"}, "perf")
                ),
            ],
        )
        none, own, inherits, command = (s.counting for s in config.suites)
        self.assertIsNone(none)
        assert isinstance(own, InProcess) and isinstance(command, PerfStat)
        self.assertEqual(own.counters.events, {"x": "cycles:u"})
        assert isinstance(inherits, PerfStat)
        self.assertIsNone(inherits.wanted.get("x"))
        # its own of a source it cannot count with is an error
        for make in [
            lambda: Command("c", "true", counters=Counters(source="harness")),
            lambda: Command("c", "true", counters=Counters({"x": "cycles:u"})),
            lambda: GoogleBenchmark("g", "gb", counters=Counters(source="harness")),
            lambda: Programs("p", {}, counters=Counters(source="harness")),
            lambda: Python("p", [], dict, counters=Counters(source="perf")),
        ]:
            with self.assertRaises(ValueError):
                make()
        with self.assertRaisesRegex(ValueError, 'source="perf"'):
            Command("c", "true", counters=Counters(source="harness"))

    def test_a_config_of_a_suite_that_cannot(self):
        """A config loaded with a suite's counters of a source it cannot
        count with stops."""
        directory = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, directory)
        (directory / "nbench_conf.py").write_text(
            "from nbench import *\n"
            "config = Config(suites=[Command('c', 'true', "
            "counters=Counters(source='harness'))])\n"
        )
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(ValueError):
            cli.main(["list", "-C", str(directory / "nbench_conf.py")])

    def test_perf_wraps(self):
        """perf wraps the command; a Native program counts nothing of its
        own then."""
        suite = Native("n", "b", counters=Counters(source="perf"))
        assert isinstance(suite.counting, PerfStat)
        suite.counting.events = {"instructions": "instructions:u"}
        suite.counting.groups = [suite.counting.events]
        self.assertEqual(suite.wrap(["b"])[:3], ["perf", "stat", "-x,"])
        self.assertEqual(suite.counter_flags(None, None), ["--no-counters"])
        self.assertEqual(Native("n", "b", counters=None).wrap(["b"]), ["b"])


class Resolve(unittest.TestCase):
    def test_perf_attrs(self):
        self.assertEqual([fields(a) for a in perf_attrs(AMD)], [(4, 0xC0, 0, 0)])
        self.assertEqual(
            [
                (a["exclude_user"], a["exclude_kernel"], a["exclude_hv"])
                for a in perf_attrs(AMD)
            ],
            [(0, 1, 1)],
        )
        self.assertEqual([fields(a) for a in perf_attrs(CONFIGS)], [(4, 1, 5, 7)])
        self.assertEqual(
            [fields(a) for a in perf_attrs(HYBRID)],
            [(0, 0xA00000000, 0, 0), (0, 0x400000000, 0, 0)],
        )
        self.assertEqual([fields(a) for a in perf_attrs(OLD)], [(0, 0, 0, 0)])
        self.assertEqual(
            [fields(a) for a in perf_attrs(RETRIES)],
            [(0, 0, 0, 0), (0, 1, 0, 0), (4, 0xC0, 0, 0), (4, 0x1A8, 0, 0)],
        )
        self.assertEqual(perf_attrs("event syntax error: 'nope'"), [])

    def test_of_perf(self):
        outputs = {
            "instructions:u": AMD,
            "cycles:u": HYBRID,
            "cycles": HYBRID,
            "cpu/event=0x1,config1=5,config2=7/uk": CONFIGS.replace(
                "  exclude_kernel                   1\n", ""
            ),
        }
        with (
            mock.patch.object(counters.shutil, "which", return_value="/usr/bin/perf"),
            mock.patch.object(counters.subprocess, "run", perf_says(outputs)),
        ):
            self.assertEqual(resolve("instructions:u"), ["4:0xc0/u"])
            self.assertEqual(
                resolve("cycles:u"), ["0:0xa00000000/u", "0:0x400000000/u"]
            )
            # without a modifier: user mode, as the harness counts
            self.assertEqual(resolve("cycles"), ["0:0xa00000000/u", "0:0x400000000/u"])
            self.assertEqual(
                resolve("cpu/event=0x1,config1=5,config2=7/uk"), ["4:0x1:0x5:0x7/uk"]
            )
            # what perf does not know, the kernel's generic events may
            self.assertEqual(resolve("branch-misses:k"), ["0:0x5/k"])
            self.assertEqual(resolve("vendor.event:u"), [])

    def test_without_perf(self):
        with mock.patch.object(counters.shutil, "which", return_value=None):
            self.assertEqual(resolve("instructions:u"), ["0:0x1/u"])
            self.assertEqual(resolve("cycles"), ["0:0x0/u"])
            self.assertEqual(resolve("cpu-cycles:ukh"), ["0:0x0/ukh"])
            self.assertEqual(resolve("L1-dcache-load-misses:u"), ["3:0x10000/u"])
            self.assertEqual(resolve("dTLB-load-misses:u"), ["3:0x10003/u"])
            self.assertEqual(resolve("LLC-loads:u"), ["3:0x2/u"])
            self.assertEqual(resolve("L1-dcache-prefetches"), ["3:0x200/u"])
            self.assertEqual(resolve("r01c2:u"), ["4:0x1c2/u"])
            self.assertEqual(resolve("page-faults:u"), ["1:0x2/u"])
            self.assertEqual(resolve("ls_dmnd_fills_from_sys.dram_io_all:u"), [])
            self.assertEqual(resolve("L1-dcache-loadses"), [])

    def test_sysfs(self):
        root = Path(tempfile.mkdtemp(prefix="nbench-sysfs-"))
        self.addCleanup(shutil.rmtree, root)
        cpu = root / "cpu"
        (cpu / "format").mkdir(parents=True)
        (cpu / "events").mkdir()
        (cpu / "type").write_text("4\n")
        for term, bits in {
            "event": "config:0-7,32-35",
            "umask": "config:8-15",
            "edge": "config:18",
            "ldlat": "config1:0-15",
            "fe": "config2:0-63",
        }.items():
            (cpu / "format" / term).write_text(bits + "\n")
        (cpu / "events" / "mem-loads").write_text("event=0xcd,umask=0x1,ldlat=3\n")
        self.assertEqual(table("cpu/event=0xc2,umask=0x01/u", root), (4, 0x1C2, 0, 0))
        # an event's bits past the first range go in the next
        self.assertEqual(table("cpu/event=0x1c2/", root), (4, 0x1_0000_00C2, 0, 0))
        self.assertEqual(table("cpu/event=0x3c,edge/", root), (4, 0x4003C, 0, 0))
        self.assertEqual(table("cpu/mem-loads/", root), (4, 0x1CD, 3, 0))
        self.assertEqual(table("cpu/mem-loads,ldlat=9/u", root), (4, 0x1CD, 9, 0))
        self.assertEqual(table("cpu/config=0x5,fe=2/", root), (4, 5, 0, 2))
        self.assertEqual(table("cpu/event=0x1,name=x/", root), (4, 1, 0, 0))
        self.assertIsNone(table("cpu/event=0x1000/", root))
        self.assertIsNone(table("cpu/nope=1/", root))
        self.assertIsNone(table("cpu/nope/", root))
        self.assertIsNone(table("other/event=1/", root))
        with (
            mock.patch.object(counters.shutil, "which", return_value=None),
            mock.patch.object(counters, "SYSFS", root),
        ):
            self.assertEqual(
                resolve("cpu/event=0xc2,umask=0x01/u", root), ["4:0x1c2/u"]
            )
            self.assertEqual(resolve("cpu/mem-loads/k", root), ["4:0x1cd:0x3/k"])


class Passes(unittest.TestCase):
    def setUp(self):
        patched = mock.patch.dict(counters.RESOLVED, clear=True)
        patched.start()
        self.addCleanup(patched.stop)
        known = {
            "a": ["0:0x1/u"],
            "b": ["0:0x0/u"],
            "c": ["0:0x5/u"],
            "hybrid": ["0:0xa00000001/u", "0:0x400000001/u"],
        }
        resolving = mock.patch.object(counters, "resolve", lambda e: known.get(e, []))
        resolving.start()
        self.addCleanup(resolving.stop)

    def test_harness(self):
        own = InProcess(Counters())
        self.assertEqual((own.passes(), own.flags(0)), (1, []))
        four = InProcess(Counters(limit=4))
        self.assertEqual(four.passes(), 2)
        self.assertEqual(
            four.flags(1), ["--counter", "l2_misses", "--counter", "dtlb_misses"]
        )
        events = {"x": "a", "y": "b", "z": "c", "gone": "nope:u"}
        split = InProcess(Counters(events, limit=2))
        self.assertEqual(split.passes(), 2)
        self.assertEqual(
            split.flags(0), ["--counter", "x=0:0x1/u", "--counter", "y=0:0x0/u"]
        )
        self.assertEqual(split.flags(1), ["--counter", "z=0:0x5/u"])
        self.assertEqual(split.flags(2), ["--no-counters"])
        # a Windows program counts by name: cycles; it says it counts no x
        windows = InProcess(Counters({"cycles": "b", "x": "a"}))
        self.assertEqual(
            windows.flags(0, foreign=True),
            ["--counter", "cycles", "--counter", "x=0:0x1/u"],
        )
        self.assertEqual(
            split.warnings(),
            [
                "counters: neither perf nor the kernel's generic events name "
                "nope:u: not counted"
            ],
        )
        # a hybrid CPU's events, one counter; at most 16 events a pass
        hybrid = InProcess(Counters({f"h{i}": "hybrid" for i in range(10)}, limit=10))
        self.assertEqual(hybrid.passes(), 2)
        self.assertEqual(
            hybrid.flags(1)[:4],
            ["--counter", "h8=0:0xa00000001/u", "--counter", "h8=0:0x400000001/u"],
        )
        none = InProcess(Counters({"gone": "nope"}))
        self.assertEqual((none.passes(), none.flags(0)), (1, ["--no-counters"]))

    def test_suite(self):
        suite = Native("n", "b", counters=Counters({"x": "a", "y": "b"}, limit=1))
        self.assertEqual(suite.passes(), 2)


class Definitions(unittest.TestCase):
    def test_counted_keys(self):
        config = Config(
            metrics=[Metric("defined", "Defined", "/op", section="cpu")],
            suites=[
                Native(
                    "n",
                    "b",
                    counters=Counters(
                        {"llc_misses": "LLC-load-misses:u", "defined": "r1:u"}
                    ),
                ),
                Programs(
                    "p",
                    {},
                    counters=Counters(
                        {"instructions": "instructions:u", "stalls": "r2:u"}
                    ),
                ),
            ],
        )
        native, programs = config.suites
        by_key = {m.key: m for m in native.metrics}
        self.assertEqual(set(by_key), {"llc_misses"})
        llc = by_key["llc_misses"]
        self.assertEqual(
            (llc.unit, llc.section, llc.min_events, llc.better),
            ("/op", "cache", EVENTS, "lower"),
        )
        by_key = {m.key: m for m in programs.metrics}
        self.assertEqual(
            (by_key["instructions"].label, by_key["instructions"].unit),
            ("Instructions", "per run"),
        )
        self.assertEqual(
            (by_key["stalls"].unit, by_key["stalls"].min_events), ("per run", EVENTS)
        )


class Runs(unittest.TestCase):
    """Counters through a run, of a program that counts what --counter
    names, 6 per operation, and says the flags it was given."""

    PROGRAM = """#!/bin/sh
if [ "$1" = --list ]; then
  echo '{"protocol": 4}'
  echo '{"case": "one", "file": "f.cpp", "line": 1}'; exit
fi
echo "$@" >&2
keys=""
while [ $# -gt 0 ]; do
  case "$1" in --counter) keys="$keys ${2%%=*}"; shift;; esac
  shift
done
echo '{"protocol": 4}'
per="" sep=""
for k in $keys; do per="$per$sep\\"$k\\": 12"; sep=", "; done
echo "{\\"case\\": \\"one\\", \\"operations\\": 2, \\"ns\\": 5, \\"per_op\\": {$per}}"
"""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nbench-test-"))
        self.addCleanup(shutil.rmtree, self.dir)
        program = self.dir / "prog"
        program.write_text(self.PROGRAM)
        program.chmod(0o755)
        patched = mock.patch.dict(counters.RESOLVED, clear=True)
        patched.start()
        self.addCleanup(patched.stop)
        known = {"a": ["0:0x1/u"], "b": ["0:0x0/u"], "c": ["0:0x5/u"]}
        resolving = mock.patch.object(counters, "resolve", lambda e: known.get(e, []))
        resolving.start()
        self.addCleanup(resolving.stop)

    def nbench(self, *args):
        config = self.dir / "nbench_conf.py"
        config.write_text(
            textwrap.dedent(f"""
            from nbench import *

            config = Config(
                default_variants=lambda run: [("one", "x")],
                repetitions=1,
                counters=Counters({{"x": "a", "y": "b", "z": "c"}}, limit=2),
                suites=[Native("nat", "{self.dir / "prog"}")],
                reports="reports", cache="cache")
            """)
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main([args[0], "-C", str(config), *args[1:]])
        return code, out.getvalue()

    def test_counters_in_passes(self):
        code, out = self.nbench("list")
        self.assertEqual(code, 0)
        self.assertIn("one [core, 2 passes]", out)
        self.nbench("run", "--out", str(self.dir / "r"))
        doc = json.loads((self.dir / "r" / "results.json").read_text())
        one = doc["suites"][0]["cases"]["one"]["one"]
        self.assertEqual({k: one[k] for k in "xyz"}, {"x": 6, "y": 6, "z": 6})
        self.assertEqual(doc["suites"][0]["metrics"]["x"]["unit"], "/op")
        raw = self.dir / "r" / "raw" / "nat"
        self.assertIn(
            "--counter x=0:0x1/u --counter y=0:0x0/u",
            (raw / "one-0.1-one.txt").read_text(),
        )
        self.assertIn("--counter z=0:0x5/u", (raw / "one-0.2-one.txt").read_text())


if __name__ == "__main__":
    unittest.main()
