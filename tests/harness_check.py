#!/usr/bin/env python3
"""Checks a program built with nbench/bench.hpp (a ctest test).

symbols      it calls no allocator, no exception machinery, no RTTI and no
             C++ library out of line (nm: undefined symbols)
allocations  under tests/alloc_count.c, --list and --run of a
             single-thread case allocate no more than an empty program
protocol     --list names cases and --run prints a result line

harness_check.py BENCH EMPTY ALLOC_COUNT_SO CASE

A Windows build (MinGW-w64): its object's undefined symbols, as above, and
the libraries the program imports (Windows' own only: no C++ library, no
winpthreads, no libgcc DLL); --run and --list where this host runs Windows
programs (WSL's interop, Wine), else it exits 77, skipped. Allocations are
not counted: there is no LD_PRELOAD to count them with.

harness_check.py --windows BENCH.exe BENCH.obj CASE
"""

import json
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


def protocol(command, case):
    """What --list and --run of the program lack."""
    failures = []
    listed = subprocess.run([*command, "--list"], capture_output=True, text=True)
    if case not in listed.stdout.split():
        failures.append(f"--list does not name {case}")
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


def windows(program, obj, case):
    failures = banned(undefined(obj, (tool("nm"),)))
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
        return windows(*sys.argv[2:5])
    bench, empty, shim, case = sys.argv[1:5]
    failures = banned(undefined(bench))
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
        elif case not in run.stdout.split():
            failures.append(f"--list does not name {case}")
    for failure in failures:
        print(failure)
    print(f"{len(failures)} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
