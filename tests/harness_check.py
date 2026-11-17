#!/usr/bin/env python3
"""Checks a program built with nbench/bench.hpp (a ctest test).

symbols      it calls no allocator, no exception machinery, no RTTI and no
             C++ library out of line (nm: undefined symbols)
allocations  under tests/alloc_count.c, --list and --run of a
             single-thread case allocate no more than an empty program
protocol     --list names cases and --run prints a result line

harness_check.py BENCH EMPTY ALLOC_COUNT_SO CASE
"""

import json
import re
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


def undefined(binary):
    out = subprocess.run(
        ["nm", "-D", "-C", "--undefined-only", binary],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [
        line.split()[-1] if len(line.split()) == 2 else " ".join(line.split()[1:])
        for line in out.splitlines()
        if line.strip()
    ]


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
    bench, empty, shim, case = sys.argv[1:5]
    failures = []
    for symbol in undefined(bench):
        for pattern, kind in BANNED:
            if re.search(pattern, symbol):
                failures.append(f"symbol {symbol}: {kind}")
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
