#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""How a case's instructions per operation move with the size of the
process's environment, the length of its working directory's path (PWD, as
a shell sets it) and of its program's path: each is on the stack above
main's frame, so a byte more of any moves where the stack starts (address
randomization off, as nbench runs every case).

    g++ -O2 -std=c++17 -Icpp/include examples/environment/stack.cpp -o stack
    g++ -O2 -std=c++17 -Icpp/include -DUNPLACED examples/environment/stack.cpp \
        -o stack_unplaced
    python3 environment.py OUT PROGRAM@CASE@ITERATIONS...

runs each case (one thread, pinned to one CPU, setarch -R, fixed
iterations) with the environment padded by 0, 8 ... 256 bytes, from working
directories whose paths are 0, 8 ... 64 bytes longer, and through program
paths (symbolic links) 0, 8 ... 64 bytes longer, each twice, and writes
OUT/environment.json (every count) and prints a table: which cases move, by
how much, with what period. Nothing else runs meanwhile, or its counts are
of its own."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PADS = range(0, 257, 8)
LONGER = range(0, 65, 8)
CPU = os.environ.get("CPU", "2")


def count(program, case, iterations, env, cwd):
    """Instructions per operation of one run of a case."""
    done = subprocess.run(
        [
            "setarch",
            "-R",
            "taskset",
            "-c",
            CPU,
            program,
            "--run",
            case,
            "--iterations",
            str(iterations),
        ],
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    for line in done.stdout.splitlines():
        record = json.loads(line) if line.startswith("{") else {}
        if record.get("case") == case and "per_op" in record:
            return record["per_op"]["instructions"] / record["operations"]
        if record.get("case") == case and "error" in record:
            raise RuntimeError(f"{case}: {record['error']}")
    raise RuntimeError(f"{program} --run {case}: {done.stderr.strip()[-200:]}")


def twice(*args):
    """The mean count of two runs, which must agree to a hundredth of an
    instruction per operation (a few instructions over the run: the
    kernel's entries) else the case moves by itself, not with the stack
    alone: then both, as a list."""
    a, b = count(*args), count(*args)
    return (a + b) / 2 if abs(a - b) < 0.01 else [a, b]


def base_env(pwd):
    return {"PATH": "/usr/bin:/bin", "PWD": str(pwd)}


def period(values):
    """The least step in bytes (of 8) after which the values, to a tenth,
    repeat over the pads measured; None when they do not within them."""
    steps = len(values)
    shown = [None if v is None else round(v, 1) for v in values]
    for p in range(1, steps // 2 + 1):
        if all(shown[i] == shown[i + p] for i in range(steps - p)):
            return p * 8
    return None


def main():
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = out / "dirs"
    found = {}
    for spec in sys.argv[2:]:
        program, case, iterations = spec.split("@")
        name = f"{Path(program).name} {case}"
        here = out / "d"
        here.mkdir(exist_ok=True)
        env = base_env(here)
        pads = [
            twice(program, case, iterations, {**env, "PAD": "x" * n}, here)
            for n in PADS
        ]
        dirs = []
        for n in LONGER:
            where = work / ("d" + "x" * n)
            where.mkdir(parents=True, exist_ok=True)
            dirs.append(twice(program, case, iterations, base_env(where), where))
        paths = []
        for n in LONGER:
            link = out / "links" / ("p" + "x" * n) / Path(program).name
            link.parent.mkdir(parents=True, exist_ok=True)
            if not link.exists():
                link.symlink_to(Path(program).resolve())
            paths.append(twice(str(link), case, iterations, env, here))
        found[name] = {"pad": pads, "cwd": dirs, "path": paths}
        print(f"{name}: done", file=sys.stderr, flush=True)
        (out / "environment.json").write_text(json.dumps(found, indent=1))
    shutil.rmtree(work, ignore_errors=True)
    for name, by in found.items():
        print(f"\n{name}")
        for what, values, steps in (
            ("environment padded by", by["pad"], PADS),
            ("working directory longer by", by["cwd"], LONGER),
            ("program path longer by", by["path"], LONGER),
        ):
            flat = [v if not isinstance(v, list) else None for v in values]
            known = [v for v in flat if v is not None]
            moved = max(known) - min(known) if known else None
            print(
                f"  {what}: {len({round(v, 1) for v in known})} values, "
                f"range {moved:.4g}"
                + (f", period {period(flat)} B" if what.startswith("env") else "")
                + (f", {sum(v is None for v in flat)} unsteady" if None in flat else "")
            )
            print(
                "   "
                + " ".join(
                    f"{n}:{round(v, 1):g}" if v is not None else f"{n}:?"
                    for n, v in zip(steps, flat, strict=True)
                )
            )


if __name__ == "__main__":
    main()
