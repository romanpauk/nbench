#!/usr/bin/env python3
#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Checks a program built with nbench/bench.hpp (a ctest test).

symbols      it calls no allocator, no exception machinery, no RTTI and no
             C++ library out of line (nm: undefined symbols)
allocations  under cpp/tests/alloc_count.c, --list and --run of a
             single-thread case allocate no more than an empty program
protocol     --list says the protocol and names cases with their file and
             line, and --run prints a result line

harness_check.py BENCH EMPTY ALLOC_COUNT_SO CASE [LIBRARY]

LIBRARY: the harness the program links, static (.a) or shared, whose
undefined symbols are checked too, and a shared one's libraries: no C++
library.

A Windows build (MinGW-w64): its object's undefined symbols, as above, and
the libraries the program imports (Windows' own only: no C++ library, no
winpthreads, no libgcc DLL); --run and --list where this host runs Windows
programs (WSL's interop, Wine), else it exits 77, skipped. Allocations are
not counted: there is no LD_PRELOAD to count them with.

harness_check.py --windows BENCH.exe BENCH.obj CASE [LIBRARY.obj]

The counters --counter sets, of the program of cpp/tests/protocol.cpp: the six
defaults without it, a subset by name, a raw event, a name given twice
summed, the arguments it refuses (exit 2). Where the host counts nothing,
the counters are said uncounted, why: their values are checked only where
counted.

harness_check.py --counters PROTOCOL

A freestanding build on Linux, static and without the C library or hooks
(cpp/tests/freestanding_linux.cpp): no undefined symbol but the hooks it may
leave out, --list and --run, the default counters counted by perf or
uncounted with the kernel's error (not for want of perf), the thread's
faults and CPU time, resident memory, and --cpus pinned or refused.

harness_check.py --freestanding PROGRAM
"""

import json
import os
import re
import shutil
import subprocess
import sys

BANNED = [
    (r"^(operator new|operator delete)", "allocation"),
    (
        r"^(malloc|calloc|realloc|free|aligned_alloc|posix_memalign|strdup)(@|$)",
        "allocation",
    ),
    (r"^__cxa_(throw|allocate_exception|begin_catch|end_catch|rethrow)", "exceptions"),
    (r"^(__gxx_personality|_Unwind_Resume)", "exceptions"),
    (r"^std::", "c++ library out of line"),
    (r"^(typeinfo for|typeinfo name for|__dynamic_cast)", "rtti"),
]


# The DLLs a Windows build may import: the system's.
SYSTEM_DLL = re.compile(r"(kernel32|msvcrt|ucrtbase|api-ms-win-.*)\.dll", re.I)


def tool(name):
    """A binutils tool: MinGW-w64's for a Windows build, else the host's."""
    return shutil.which(f"x86_64-w64-mingw32-{name}") or name


def undefined(binary, nm=("nm", "-D")):
    out = subprocess.run(
        [*nm, "-C", "--undefined-only", binary],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [
        line.split()[-1] if len(line.split()) == 2 else " ".join(line.split()[1:])
        for line in out.splitlines()
        if line.strip()
    ]


def banned(symbols):
    return [
        f"symbol {symbol}: {kind}"
        for symbol in symbols
        for pattern, kind in BANNED
        if re.search(pattern, symbol.removeprefix("__imp_"))
    ]


# The version of the protocol the programs speak (bench.hpp).
PROTOCOL = 4


def placed(stdout, case):
    """Whether --list says the protocol, then names the case with a file and
    line."""
    try:
        lines = [json.loads(x) for x in stdout.splitlines()]
    except ValueError:
        return False
    return lines[:1] == [{"protocol": PROTOCOL}] and any(
        x.get("case") == case and x.get("file") and x.get("line", 0) > 0
        for x in lines[1:]
    )


def protocol(command, case):
    """What --list and --run of the program lack."""
    failures = []
    listed = subprocess.run([*command, "--list"], capture_output=True, text=True)
    if not placed(listed.stdout, case):
        failures.append(f"--list does not name {case} where it is: {listed.stdout}")
    run = subprocess.run(
        [*command, "--run", case, "--min-time-ns", "1000000"],
        capture_output=True,
        text=True,
    )
    lines = [json.loads(x) for x in run.stdout.splitlines() if x.startswith("{")]
    result = [x for x in lines if x.get("case") == case]
    if not result or "error" in result[0] or not result[0].get("ns"):
        failures.append(f"--run {case}: no result: {run.stdout}")
    return failures


def runner(program):
    """How this host runs a Windows program: itself (WSL's interop, or Wine
    by binfmt), or by wine; None when it cannot."""
    for command in ([program], ["wine", program]):
        try:
            done = subprocess.run([*command, "--list"], capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0:
            return command
    return None


def windows(program, obj, case, *library):
    failures = [
        failure
        for each in (obj, *library)
        for failure in banned(undefined(each, (tool("nm"),)))
    ]
    imports = subprocess.run(
        [tool("objdump"), "-p", program], capture_output=True, text=True, check=True
    ).stdout
    for dll in re.findall(r"DLL Name: (\S+)", imports):
        if not SYSTEM_DLL.fullmatch(dll):
            failures.append(f"imports {dll}: not Windows' own")
    print("allocations: not counted on Windows")
    command = runner(program)
    if command is not None:
        failures += protocol(command, case)
    for failure in failures:
        print(failure)
    print(f"{len(failures)} failures")
    if failures:
        return 1
    if command is None:
        print("protocol: this host cannot run a Windows program: skipped")
        return 77
    return 0


DEFAULTS = [
    "instructions",
    "cycles",
    "branch_misses",
    "l1d_misses",
    "l2_misses",
    "dtlb_misses",
]


def counted(program, case, *arguments):
    """The result of --run CASE with the arguments, its first line, and its
    counters: {name: count per op} of those counted, {name: why} of those
    not, in the order reported."""
    run = subprocess.run(
        [program, "--run", case, "--iterations", "20000", *arguments],
        capture_output=True,
        text=True,
    )
    lines = [json.loads(x) for x in run.stdout.splitlines() if x.startswith("{")]
    result: dict = next((x for x in lines if x.get("case") == case), {})
    if run.returncode != 0 or "error" in result or "per_op" not in result:
        raise AssertionError(f"{arguments}: no result: {run.stdout}{run.stderr}")
    harness = {"minor_faults", "cpu_ns"}
    per_op = {
        k: v / result["operations"]
        for k, v in result["per_op"].items()
        if k not in harness
    }
    return lines[0], result, per_op, result.get("uncounted", {})


def counters(program):
    failures = []

    def check(condition, text):
        if not condition:
            failures.append(text)

    def names(arguments, expected):
        first, _, per_op, uncounted = counted(program, "counters/alone", *arguments)
        check(first == {"protocol": PROTOCOL}, f"{arguments}: first line {first}")
        check(not set(per_op) & set(uncounted), f"{arguments}: {per_op} {uncounted}")
        check(
            sorted([*per_op, *uncounted]) == sorted(expected)
            and [k for k in expected if k in per_op] == list(per_op)
            and [k for k in expected if k in uncounted] == list(uncounted),
            f"{arguments}: counters {list(per_op)}, uncounted {uncounted}, "
            f"not {expected}",
        )
        check(
            all(isinstance(why, str) and why for why in uncounted.values()),
            f"{arguments}: uncounted without why: {uncounted}",
        )
        return per_op

    def near(per_op, name, base, times, arguments):
        if name in per_op and base in per_op and per_op[base] > 0:
            ratio = per_op[name] / (times * per_op[base])
            check(
                0.5 < ratio < 2,
                f"{arguments}: {name} {per_op[name]}, {base} "
                f"{per_op[base]}: not {times} times",
            )

    per_op = names([], DEFAULTS)
    if not per_op:
        print("counters: the host counts none: their values are not checked")
    names(
        ["--counter", "cycles", "--counter", "instructions"], ["cycles", "instructions"]
    )
    arguments = ["--counter", "cycles", "--counter", "cycles2=0:0"]
    near(names(arguments, ["cycles", "cycles2"]), "cycles2", "cycles", 1, arguments)
    arguments = [
        "--counter",
        "instructions",
        "--counter",
        "twice=0x0:0x1/u",
        "--counter",
        "twice=0:1:0:0",
    ]
    per_op = names(arguments, ["instructions", "twice"])
    near(per_op, "twice", "instructions", 2, arguments)
    # user and kernel mode: no fewer than in user mode
    arguments = ["--counter", "instructions", "--counter", "all=0:1/ukh"]
    near(names(arguments, ["instructions", "all"]), "all", "instructions", 1, arguments)
    # 16 events, the most
    names(
        [x for k in range(16) for x in ("--counter", f"e{k}=0:1")],
        [f"e{k}" for k in range(16)],
    )
    _, result, per_op, uncounted = counted(program, "counters/alone", "--no-counters")
    check(not per_op and not uncounted, f"--no-counters: {result}")

    # the counters' names at run time: a case's own key is refused for being
    # a counter's only while it is one
    _, result, _, _ = counted(
        program, "counters/names", "--counter", "l2_misses", "--counter", "x=4:0x3c"
    )
    check(
        result["values"]
        == {"named": 2, "cycles_at": -1, "absent_at": -1}
        | {k: v for k, v in result["values"].items() if k.endswith("rss_kb")},
        f"counters/names: {result['values']}",
    )
    _, result, _, _ = counted(program, "counters/names")
    check(
        result["values"]["named"] == 6 and result["values"]["cycles_at"] == 1,
        f"counters/names: {result['values']}",
    )
    clash = subprocess.run(
        [program, "--run", "clash/count", "--counter", "instructions"],
        capture_output=True,
        text=True,
    )
    check(
        clash.returncode == 0 and '"cycles":7' in clash.stdout,
        f"clash/count with --counter instructions: {clash.stdout}",
    )

    refused = [
        ["--counter"],
        ["--counter", ""],
        ["--counter", "Cycles"],
        ["--counter", "no-dash=0:0"],
        ["--counter", "=0:0"],
        ["--counter", "absent"],
        ["--counter", "x="],
        ["--counter", "x=0"],
        ["--counter", "x=0:"],
        ["--counter", "x=:1"],
        ["--counter", "x=0:1:2:3:4"],
        ["--counter", "x=0:1/"],
        ["--counter", "x=0:1/q"],
        ["--counter", "x=0:1/u/k"],
        ["--counter", "x=0x:1"],
        ["--counter", "x=0:1x"],
        ["--counter", "x=0:-1"],
        ["--counter", "x=4294967296:0"],
        ["--counter", "x=0:18446744073709551616"],
        ["--counter", "x=0:0x10000000000000000"],
        ["--counter", "a" * 64 + "=0:0"],
        ["--counter", "cpu_ns=0:0"],
        ["--counter", "cycles", "--no-counters"],
        ["--no-counters", "--counter", "cycles"],
        [x for k in range(17) for x in ("--counter", f"e{k}=0:1")],
        [x for k in range(17) for x in ("--counter", "same=0:1")],
    ]
    for arguments in refused:
        run = subprocess.run(
            [program, "--run", "counters/alone", *arguments],
            capture_output=True,
            text=True,
        )
        check(
            run.returncode == 2 and "cannot take" in run.stderr and not run.stdout,
            f"{arguments[:4]}: exit {run.returncode}, not refused: {run.stderr}",
        )
    accepted = subprocess.run(
        [program, "--list", "--counter", "a" * 63 + "=0xFFFFFFFF:18446744073709551615"],
        capture_output=True,
        text=True,
    )
    check(
        accepted.returncode == 0, f"a long name, the largest numbers: {accepted.stderr}"
    )
    for failure in failures:
        print(failure)
    print(f"{len(failures)} failures")
    return 1 if failures else 0


# What a freestanding program on Linux may leave undefined: the hooks, weak.
HOOKS = re.compile(r"w nbench_(now_ns|write|cycles|instret)")


def freestanding(program):
    failures = []

    def check(condition, text):
        if not condition:
            failures.append(text)

    out = subprocess.run(
        ["nm", "--undefined-only", program], capture_output=True, text=True, check=True
    ).stdout
    for line in out.splitlines():
        check(HOOKS.fullmatch(line.strip()), f"undefined: {line.strip()}")
    failures += protocol([program], "counters/alone")
    _, result, per_op, uncounted = counted(program, "counters/alone")
    check(
        sorted([*per_op, *uncounted]) == sorted(DEFAULTS),
        f"counters {list(per_op)}, uncounted {uncounted}, not {DEFAULTS}",
    )
    check(
        all(
            why and why != "this build has no counter for it"
            for why in uncounted.values()
        ),
        f"uncounted without the kernel's why: {uncounted}",
    )
    if "instructions" in per_op:
        check(
            1 < per_op["instructions"] < 100,
            f"instructions per operation {per_op['instructions']}",
        )
    else:
        print("counters: the host counts none: their values are not checked")
    _, result, _, _ = counted(program, "touch", "--iterations", "64")
    check(result["per_op"].get("minor_faults", 0) >= 1, f"touch: {result}")
    check(result["per_op"].get("cpu_ns", 0) > 0, f"touch: {result}")
    check(
        result["values"].get("peak_rss_kb", 0) >= result["values"].get("rss_kb", 0) > 0,
        f"touch: {result}",
    )
    cpu = min(os.sched_getaffinity(0))
    _, result, _, _ = counted(program, "counters/names", "--cpus", str(cpu))
    refused = subprocess.run(
        [program, "--run", "counters/names", "--cpus", "1023"],
        capture_output=True,
        text=True,
    )
    check(
        refused.returncode == 1 and "cannot run on CPUs 1023" in refused.stderr,
        f"--cpus 1023: exit {refused.returncode}: {refused.stderr}",
    )
    for failure in failures:
        print(failure)
    print(f"{len(failures)} failures")
    return 1 if failures else 0


# The C++ libraries, which a shared harness does not need.
CXX_LIBRARY = re.compile(r"lib(stdc\+\+|c\+\+)\.so")


def library_failures(library):
    """What the harness's library lacks: a static one's undefined symbols, a
    shared one's (its dynamic ones) and the libraries it needs."""
    if library.endswith(".a"):
        return banned(undefined(library, ("nm",)))
    failures = banned(undefined(library))
    dynamic = subprocess.run(
        ["objdump", "-p", library], capture_output=True, text=True, check=True
    ).stdout
    for needed in re.findall(r"NEEDED\s+(\S+)", dynamic):
        if CXX_LIBRARY.match(needed):
            failures.append(f"{library} needs {needed}")
    return failures


def allocations(command, shim):
    run = subprocess.run(
        command,
        capture_output=True,
        text=True,
        env={"LD_PRELOAD": shim, "PATH": "/usr/bin:/bin"},
    )
    found = re.search(r"^allocations (\d+)$", run.stderr, re.M)
    if not found:
        sys.exit(f"no allocation count from {command}: {run.stderr}")
    return int(found.group(1)), run


def main():
    if sys.argv[1] == "--windows":
        return windows(*sys.argv[2:])
    if sys.argv[1] == "--counters":
        return counters(sys.argv[2])
    if sys.argv[1] == "--freestanding":
        return freestanding(sys.argv[2])
    bench, empty, shim, case, *library = sys.argv[1:]
    failures = banned(undefined(bench))
    for each in library:
        failures += library_failures(each)
    floor, _ = allocations([empty], shim)
    for command in (
        [bench, "--list"],
        [bench, "--run", case, "--min-time-ns", "1000000"],
    ):
        count, run = allocations(command, shim)
        if count > floor:
            failures.append(
                f"{' '.join(command[1:])}: {count} allocations, "
                f"an empty program makes {floor}"
            )
        if command[1] == "--run":
            lines = [
                json.loads(line)
                for line in run.stdout.splitlines()
                if line.startswith("{")
            ]
            result = [x for x in lines if x.get("case") == case]
            if not result or "error" in result[0] or not result[0].get("ns"):
                failures.append(f"--run {case}: no result: {run.stdout}")
        elif not placed(run.stdout, case):
            failures.append(f"--list does not name {case} where it is: {run.stdout}")
    for failure in failures:
        print(failure)
    print(f"{len(failures)} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
