#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""How a metric's numbers are written for a person: in a unit of the
number's size (KiB to GiB, ns to s, thousands to billions), one for all
the numbers shown side by side, so they compare at a glance.

    scale("KiB", values)    the scale of a column, a chart, a row
    quantity(x, "ns/op")    one number alone, with its unit

A unit is recorded with a metric: bytes (B, KiB.., or kB..), times (ns,
us, ms, s), with anything after a "/" or a space kept ("ns/op"); every
other unit, or none, counts things and grows by k, M, G, T. The scale
puts the median of the numbers between 1 and 1000 (1024 for KiB..) and
gives every number the decimals that show the median to `digits`
significant digits.

The page has the same rules (explorer/src/ui/format.ts), held to these by
python/tests/vectors.py."""

import math
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

# each family's steps, from the smallest, with their size in the first
FAMILIES = {
    "time": [("ns", 1.0), ("µs", 1e3), ("ms", 1e6), ("s", 1e9)],
    "binary": [
        ("B", 1.0),
        ("KiB", 2.0**10),
        ("MiB", 2.0**20),
        ("GiB", 2.0**30),
        ("TiB", 2.0**40),
    ],
    "decimal": [("B", 1.0), ("kB", 1e3), ("MB", 1e6), ("GB", 1e9), ("TB", 1e12)],
    "count": [("", 1.0), ("k", 1e3), ("M", 1e6), ("G", 1e9), ("T", 1e12)],
    "fixed": [("", 1.0)],
}
UNITS = {
    "ns": ("time", 0),
    "us": ("time", 1),
    "µs": ("time", 1),
    "ms": ("time", 2),
    "s": ("time", 3),
    "B": ("binary", 0),
    "KiB": ("binary", 1),
    "MiB": ("binary", 2),
    "GiB": ("binary", 3),
    "TiB": ("binary", 4),
    "kB": ("decimal", 1),
    "KB": ("decimal", 1),
    "MB": ("decimal", 2),
    "GB": ("decimal", 3),
    "TB": ("decimal", 4),
    # a count recorded in thousands, millions: "M guest instructions/s"
    "k": ("count", 1),
    "K": ("count", 1),
    "M": ("count", 2),
    "G": ("count", 3),
    "T": ("count", 4),
}
FIXED = {"%", "×", "x"}  # never scaled
SPLIT = re.compile(r"^([^/ ]*)(.*)$")
MAX_DECIMALS = 6


def family(unit: str) -> tuple[str, int, str]:
    """The family of a recorded unit, its step in it, and what follows
    (`/op`); a unit of no family counts, all of it following."""
    found = SPLIT.match(unit)
    head, rest = (found.group(1), found.group(2)) if found else (unit, "")
    if head in UNITS:
        name, step = UNITS[head]
        return name, step, rest
    return ("fixed" if unit in FIXED else "count"), 0, unit


def unit_of(name: str, step: int, rest: str) -> str:
    prefix = FAMILIES[name][step][0]
    if not prefix or not rest or rest.startswith(("/", " ")):
        return (prefix + rest).strip()
    return f"{prefix} {rest}"


def digits_of(v: float) -> int:
    """The digits of a number before its point (0 or less below 1)."""
    return math.floor(math.log10(v)) + 1


def grouped(text: str) -> str:
    sign = "-" if text.startswith("-") else ""
    whole, _, part = text.lstrip("-").partition(".")
    out = ""
    while len(whole) > 3:
        out = "," + whole[-3:] + out
        whole = whole[:-3]
    return sign + whole + out + ("." + part if part else "")


def fixed(y: float, decimals: int) -> str:
    """`decimals` decimals, a tie away from zero (as the page's toFixed)."""
    exact = Decimal(y).quantize(Decimal(1).scaleb(-decimals), ROUND_HALF_UP)
    return f"{exact:f}"


@dataclass(frozen=True)
class Scale:
    """How numbers of one kind are shown: in `unit`, each divided by
    `factor`, with `decimals` decimals."""

    unit: str
    factor: float
    decimals: int
    digits: int = 3

    def text(self, x: float | None) -> str:
        if x is None or not math.isfinite(x):
            return "–"
        if x == 0:
            return "0"
        y = x / self.factor
        # one digit more than asked at most: a number far above the
        # others drops its decimals
        out = fixed(y, min(self.decimals, max(0, self.digits + 1 - digits_of(abs(y)))))
        if float(out) == 0:
            # too small for the column's decimals: its two first digits
            out = fixed(y, min(MAX_DECIMALS * 2, 1 - digits_of(abs(y)) + 1))
        return grouped(out)

    def quantity(self, x: float | None) -> str:
        t = self.text(x)
        return f"{t} {self.unit}" if self.unit and t != "–" else t


def scale(unit: str, values, digits: int = 3) -> Scale:
    """The scale of numbers shown together, recorded in `unit`."""
    name, at, rest = family(unit)
    steps = FAMILIES[name]
    size = steps[at][1]
    present = sorted(
        abs(x) for x in values if x is not None and math.isfinite(x) and x != 0
    )
    if not present:
        return Scale(unit_of(name, at, rest), 1.0, 0, digits)
    middle = present[(len(present) - 1) // 2] * size
    step = 0
    for i, (_, s) in enumerate(steps):
        if s <= middle:
            step = i
    factor = steps[step][1] / size
    if all((x / factor).is_integer() for x in present):
        decimals = 0
    else:
        v = middle / steps[step][1]
        decimals = min(MAX_DECIMALS, max(0, digits - digits_of(v)))
    return Scale(unit_of(name, step, rest), factor, decimals, digits)


def quantity(x: float | None, unit: str, digits: int = 3) -> str:
    """One number alone, with its unit."""
    return scale(unit, [x], digits).quantity(x)
