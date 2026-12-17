#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""How a run's cases run: what the command line sets, which replaces a
suite's, and the config's defaults, which a suite's replace."""

import dataclasses
import json
import re
from collections.abc import Mapping
from typing import Any, Protocol, Self

# What the command line, a suite and the config each may set of how a case
# runs (min_time ... in_process) and what a run may take before it is
# killed (timeout, memory). The command line's options are named so.
LIMITS = (
    "min_time",
    "max_wall",
    "min_iterations",
    "stable",
    "iterations",
    "in_process",
    "timeout",
    "memory",
)
# What calibrates a case's iterations: a run takes the iterations of a run
# whose suite had the same (Settings.sizing)
SIZING = ("min_time", "max_wall", "min_iterations", "stable")


class Defaults(Protocol):
    """What a run reads of the config (config.Config)."""

    repetitions: int
    quick_repetitions: int


def per_case(spec: Any, name: str) -> Any:
    """A setting of one case: the value, or of {regex: value} the first
    whose regex the name matches (None when none does)."""
    if isinstance(spec, dict):
        return next((v for k, v in spec.items() if re.search(k, name)), None)
    return spec


@dataclasses.dataclass(frozen=True)
class Settings:
    """forced       the command line's limits, and the budget's share of
                    each run: they replace a suite's
    defaults     the config's limits, which a suite's replace
    quick        the suites' quick cases, the config's quick repetitions
    repetitions  the run's: the command line's, else the config's
    forced_repetitions  the command line's, which replace a suite's
    budget       the seconds the programs' runs take in all, or None
    calibrate    every case calibrates its iterations anew, rather than
                 running those of the run it is compared with"""

    forced: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    defaults: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    quick: bool = False
    repetitions: int = 1
    forced_repetitions: int | None = None
    budget: float | None = None
    calibrate: bool = False

    @classmethod
    def of(
        cls,
        config: Defaults,
        *,
        quick: bool = False,
        repetitions: int | None = None,
        limits: Mapping[str, Any] | None = None,
        budget: float | None = None,
        calibrate: bool = False,
    ) -> Self:
        """The settings of a run of the config; limits {LIMITS key: value},
        None (or False) for what the command line does not set."""
        return cls(
            forced={
                k: v
                for k, v in (limits or {}).items()
                if v is not None and v is not False
            },
            defaults={k: getattr(config, k, None) for k in LIMITS},
            quick=quick,
            repetitions=repetitions
            or (config.quick_repetitions if quick else config.repetitions),
            forced_repetitions=repetitions,
            budget=budget,
            calibrate=calibrate,
        )

    def pick(self, key: str, own: Any, name: str) -> Any:
        """A setting of the case `name`: the command line's, else the
        suite's (own), else the config's; a suite's or the config's may be
        {regex: value}. None when none sets it."""
        for spec in (
            self.forced.get(key),
            per_case(own, name),
            per_case(self.defaults.get(key), name),
        ):
            if spec is not None:
                return spec
        return None

    def sizing(self, suite: Any) -> str:
        """What calibrates a suite's cases, as text: the command line's, the
        suite's and the config's minimum time, wall time, minimum
        iterations and stability, each as given (a minimum time of (full,
        quick) as both, so that quick and full runs share it). A case runs
        the iterations of an earlier run only where its suite had the
        same."""
        return json.dumps(
            {
                k: [self.forced.get(k), getattr(suite, k, None), self.defaults.get(k)]
                for k in SIZING
            },
            default=str,
            separators=(",", ":"),
        )

    def repetitions_of(self, own: int | None) -> int:
        """The repetitions of a suite: the command line's, else the
        suite's (own), else the run's."""
        return self.forced_repetitions or own or self.repetitions

    def shared(self, runs: int, slots: int) -> Self:
        """With a budget, the time of each of `runs` runs on `slots` cores
        side by side: the budget over the runs the cores take, half of it
        the minimum time and most of it the wall time, at least a
        millisecond. The command line's own minimum time and wall time
        stay."""
        if not self.budget or not runs:
            return self
        share = self.budget * slots / runs
        return dataclasses.replace(
            self,
            forced={
                "min_time": max(0.001, share / 2),
                "max_wall": max(0.002, share * 0.8),
                **self.forced,
            },
        )

    def meta(self) -> dict[str, Any]:
        """What a run's results record of them."""
        return {
            "repetitions": self.repetitions,
            "min_time": str(self.forced.get("min_time", self.defaults["min_time"])),
            "limits": dict(self.forced),
            "budget": self.budget,
            "quick": self.quick,
        }
