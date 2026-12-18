#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""A run: variants prepared, every case of every suite run under each,
aggregated, derived and written to a report directory."""

import concurrent.futures
import csv
import hashlib
import inspect
import itertools
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

from . import baselines as compared
from . import derive as derived
from . import document as results
from .collectors import Time
from .errors import NbenchError
from .meta import describe, host_meta
from .model import Run as Recorded
from .model import previous_of
from .scheduler import Job, memory_limits, schedule
from .settings import Settings
from .store import Store, load, save
from .suites import flatten
from .topology import Host
from .variants import Context, Missing, PrepareError, Variant, expand, from_spec, plain

PREPARED = {"tree", "build", "commit", "value"}


def merged(passes, agree):
    """One run of its passes' metrics: every key of the first pass, and
    the keys each later one adds (the counts of its group of events). A
    key of agree that passes give differently fails the run: they did not
    run the same work."""
    for part, metrics in enumerate(passes, 1):
        if "error" in metrics:
            return {**metrics, "error": f"pass {part}: {metrics['error']}"}
    run = dict(passes[0])
    for part, metrics in enumerate(passes[1:], 2):
        for key, value in metrics.items():
            if key in ("context", "subcases"):
                continue
            if key not in run:
                run[key] = value
            elif key in agree and value != run[key]:
                a, b = (
                    int(x) if isinstance(x, float) and x.is_integer() else x
                    for x in (run[key], value)
                )
                return {"error": f"{key} is {a} in pass 1, {b} in pass {part}"}
    return run


def takes_two(fn):
    try:
        parameters = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    positional = [
        p
        for p in parameters
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)
    ]
    return len(positional) >= 2 or any(p.kind == p.VAR_POSITIONAL for p in positional)


def safe(text):
    """A file name of a name: its characters a file name may hold, and, when
    it held others or was cut, a hash of it, so that two names ("f<i> &",
    "f<i> *") never share a file."""
    plain = re.sub(r"[^\w.-]", "_", text)
    if plain == text and len(plain) <= 150:
        return plain
    digest = hashlib.sha256(text.encode()).hexdigest()[:8]
    return f"{plain[:140]}-{digest}"


def scheduled_runs(plans, settings):
    """How many runs of programs the plans make (what a budget divides)."""
    return sum(
        len(p.cases) * len(p.variants) * settings.repetitions_of(p.suite.repetitions)
        for p in plans
        if p.suite.scheduled
    )


def keys_of(plans):
    """Each case of plans under each variant that has it: (suite, case,
    variant), what a baseline is chosen for (baselines.Key)."""
    return [
        (p.suite.name, case.name, v.name)
        for p in plans
        for case in p.cases
        for v in p.variants
        if p.has(case.name, v)
    ]


class Plan:
    """One suite's part of a run: its cases, the variants it runs under, and
    which variant has which case ({variant: {name: Case}}, as it listed
    it)."""

    def __init__(self, suite, cases, variants, listed):
        self.suite, self.cases, self.variants = suite, cases, variants
        self.listed = listed

    def has(self, case, variant):
        return case in self.listed.get(variant.name, ())

    def case_of(self, case, variant):
        """The case as a variant listed it (where it is registered there);
        None when it has none of that name."""
        return self.listed.get(variant.name, {}).get(case)


class Run:
    """A run of the config under its settings (how cases run: the command
    line's over the suites' over the config's)."""

    def __init__(
        self,
        config,
        settings=None,
        *,
        specs=(),
        filter=None,
        names=None,
        suites=None,
        serial=False,
        cpus=None,
        out=None,
        reference=None,
        threshold=None,
        machine=None,
        tags=None,
        verbose=True,
        keep_iterations=True,
    ):
        self.config, self.root = config, Path(config.root)
        self.settings = settings or Settings.of(config)
        self.serial, self.verbose = serial, verbose
        # how jobs' memory is limited (limit_memory), and whether
        # systemd-run takes --expand-environment
        self.memory_limit: str | None = None
        self.expand_environment = True
        # the cases asked for by name, each a case's name or suite/name
        # matched exactly; recorded as the filter of them all, which the
        # selection holds as it holds a filter given
        self.names = None if names is None else frozenset(names)
        if self.names is not None:
            if filter:
                raise NbenchError("cases by name, or by a filter: not both")
            filter = "^(" + "|".join(re.escape(n) for n in sorted(self.names)) + ")$"
        self.filter = re.compile(filter) if filter else None
        # the plans of the run, once it planned
        self.plans: list[Plan] = []
        self.suite_filter = re.compile(suites) if suites else None
        self.host = Host(cpus)
        self.cache = self.root / config.cache
        self.threshold = config.threshold if threshold is None else threshold
        self.host_meta = host_meta(
            self.root, self.host, machine or config.machine, tags, config.commit_url
        )
        # the run's directory: the one given, else one of the reports,
        # which execute makes the run's own (claim)
        self.given_out = bool(out)
        self.out = (
            Path(out)
            if out
            else (
                self.root
                / config.reports
                / f"{self.host_meta['stamp']}-{self.host_meta['commit'] or 'nogit'}"
                f"{'-quick' if self.quick else ''}"
            )
        )
        self.skipped, self.skip_seen = [], set()
        self.variants = self.resolve(specs)
        # the variants asked for, before any is skipped (its selection)
        self.asked = [v.name for v in self.variants]
        self.reference_name = reference
        # what it is compared with (--baseline): of its planned cases, the
        # baselines that `choose` gives (baselines.choose), whose iterations
        # its calibrated cases run; without one, those of the run compared
        # with by default, of the reports (keep_iterations)
        self.choose: Any = None
        self.baselines: compared.Baselines | None = None
        self.keep_iterations = keep_iterations
        # {(suite, case, variant): the iterations it runs, of that run}
        self.sized: dict[tuple[str, str, str], int] = {}
        # the cases that run had and that calibrate anew, with why
        self.calibrated: list[dict[str, str]] = []
        # where the iterations came from: the ids of those runs
        self.sized_from: list[str] = []
        # what the meta records of it (execute)
        self.sizing: dict[str, Any] | None = None
        self.runs, self.rows, self.parents = {}, [], {}
        # what programs warned of: {suite: {warning: the cases it was of}}
        self.warned: dict[str, dict[str, set[str]]] = {}
        # each suite's derive, parsed as the run starts
        self.expressions: dict[str, dict[str, derived.Expression]] = {}
        # what a run makes once and keeps: programs of binary(variant)
        self.kept: dict[Any, Any] = {}
        self.keeping = threading.Lock()

    @property
    def quick(self):
        """Whether the run is of the suites' quick cases (what
        default_variants(run) may read)."""
        return self.settings.quick

    @property
    def work(self):
        return self.out / "fixtures"

    def selection(self):
        """What the run was asked to run, which its meta records: the
        suites (-s) and cases (-f) it was given, whether quick, the
        variants; a run whose selection covers another's has every case of
        it (model.covers)."""
        return {
            "suites": self.suite_filter.pattern if self.suite_filter else "",
            "filter": self.filter.pattern if self.filter else "",
            "quick": self.quick,
            "variants": list(self.asked),
        }

    def own_meta(self):
        """Its meta as far as it is known before it runs: enough to find the
        run it is compared with (model.previous_of)."""
        return {**self.host_meta, "quick": self.quick, "selection": self.selection()}

    def claim(self):
        """Makes the run's directory. One of the reports is the run's own:
        where a run of the same second and commit has it already, the
        name takes the first free suffix, -2, -3..., which sorts after
        it."""
        if self.given_out:
            self.out.mkdir(parents=True, exist_ok=True)
            return
        self.out.parent.mkdir(parents=True, exist_ok=True)
        name, n = self.out.name, 2
        while True:
            try:
                self.out.mkdir()
                return
            except FileExistsError:
                self.out = self.out.with_name(f"{name}-{n}")
                n += 1

    # ---- variants ----

    def resolve(self, specs):
        config = self.config
        factory = config.variant or plain
        if specs:
            variants = [from_spec(n, v, factory, config.build) for n, v in specs]
        elif config.default_variants:
            variants = [
                item
                if isinstance(item, Variant)
                else from_spec(item[0], item[1], factory, config.build)
                for item in config.default_variants(self)
            ]
        else:
            raise NbenchError("no variants: give -v NAME=VALUE")
        names = [v.name for v in variants]
        if len(set(names)) != len(names):
            raise NbenchError(f"variant names repeat: {' '.join(names)}")
        if config.matrix:
            keys = list(config.matrix)
            cells = [
                dict(zip(keys, values, strict=True))
                for values in itertools.product(*(config.matrix[k] for k in keys))
            ]
            variants = [v.in_cell(cell) for v in variants for cell in cells]
        return variants

    @property
    def known(self):
        names = {
            "root",
            "out",
            "python",
            "variant",
            *PREPARED,
            *self.config.subst,
            *self.config.fixtures,
        }
        for variant in self.variants:
            names |= set(variant.subst)
        return names

    def values(self, variant, made=None):
        """Every substitution a variant's commands get; `made` what its
        prepare steps made, while they run."""
        values = {
            "root": str(self.root),
            "out": str(self.out),
            "python": sys.executable,
        }
        values.update({n: str(self.work / n) for n in self.config.fixtures})
        values.update(self.config.subst)
        values.update(variant.subst)
        values.update(made or {})
        values["variant"] = variant.name
        return values

    def expand(self, template, variant, extra=None):
        values = self.values(variant)
        values.update(extra or {})
        return expand(template, values, self.known)

    def env(self, variant, suite=None):
        env = dict(os.environ)
        for other in self.variants:
            for key in other.env:
                env.pop(key, None)
        for key, value in {**(suite.env if suite else {}), **variant.env}.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = self.expand(value, variant)
        return env

    def once(self, key, make):
        """make() the first time key is asked for in this run; what it made
        after."""
        with self.keeping:
            if key not in self.kept:
                self.kept[key] = make()
            return self.kept[key]

    def say(self, text):
        if self.verbose:
            print(text, file=sys.stderr)

    def skip(self, suite, case, variant, reason):
        key = (suite, case, variant.name if variant else "")
        if key not in self.skip_seen:
            self.skip_seen.add(key)
            self.skipped.append(
                {"suite": suite, "case": case, "variant": key[2], "reason": reason}
            )

    def satisfied(self, requires, variant, suite=None):
        """None when requires holds, else why not."""
        if requires is None:
            return None
        if callable(requires):
            return None if requires() else "requirement not met"
        try:
            command = self.expand(requires, variant)
            env = self.env(variant, suite)
        except Missing as missing:
            return str(missing)
        try:
            done = subprocess.run(
                command,
                shell=True,
                env=env,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except subprocess.TimeoutExpired:
            return f"{command}: timed out"
        if done.returncode != 0:
            return f"{command}: exit {done.returncode}"
        return None

    def made(self):
        """What each variant's prepare steps made: {variant name:
        substitutions}, each step given those of the steps before."""
        steps = [v for v in self.variants if v.prepare]
        made: dict[str, dict[str, str]] = {}
        if not steps:
            return made
        self.out.mkdir(parents=True, exist_ok=True)
        with open(self.out / "prepare.log", "a") as log:
            ctx = Context(self.root, self.cache, log)
            for variant in steps:
                self.say(f"preparing {variant.name}")
                own = made.setdefault(variant.name, {})
                for step in variant.prepare:
                    try:
                        found = step(ctx, self.values(variant, own))
                    except PrepareError as error:
                        raise NbenchError(f"{variant.name}: {error}") from error
                    own.update({k: str(v) for k, v in (found or {}).items()})
        return made

    def prepare(self):
        """The run's own copy of each variant, prepared; those whose
        requirement holds."""
        made = self.made()
        self.variants = [
            v.prepared(made.get(v.name, {}), self.values(v, made.get(v.name)))
            for v in self.variants
        ]
        usable = []
        for variant in self.variants:
            why = self.satisfied(variant.requires, variant)
            if why:
                self.say(f"skipping {variant.name}: {why}")
                self.skip("*", "*", variant, why)
            else:
                usable.append(variant)
        if not usable:
            raise NbenchError("no variant is usable")
        self.variants = usable
        names = [v.name for v in self.variants]
        bases = [v.base for v in self.variants]
        wanted = self.reference_name or self.config.reference
        self.reference = wanted if wanted in names or wanted in bases else bases[0]

    # ---- the plan ----

    def selected(self, suite, name):
        if self.quick and not suite.in_quick(name):
            return False
        if self.names is not None:
            return name in self.names or f"{suite.name}/{name}" in self.names
        return (
            self.filter is None
            or self.filter.search(name) is not None
            or self.filter.search(f"{suite.name}/{name}") is not None
        )

    def plan(self):
        """Each suite's plan: the cases its variants list that the run
        selects. A name asked for that no case listed has, nor any skipped,
        is an error."""
        plans = []
        known: set[str] = set()
        for suite in self.config.suites:
            if self.suite_filter and not self.suite_filter.search(suite.name):
                continue
            if self.quick and suite.quick is False:
                continue
            variants = [v for v in self.variants if suite.applies(v)]
            for variant in self.variants:
                if variant not in variants:
                    self.skip(suite.name, "*", variant, "not for this variant")
            if not variants:
                continue
            why = self.satisfied(suite.requires, variants[0], suite)
            if why:
                self.say(f"skipping suite {suite.name}: {why}")
                self.skip(suite.name, "*", None, why)
                continue
            if any(isinstance(c, Time) and not c.available() for c in suite.collectors):
                raise NbenchError(f"suite {suite.name} needs /usr/bin/time")
            listed: dict[str, Any] = {}
            cases: dict[str, Any] = {}
            for variant in variants:
                try:
                    found = suite.list_cases(self, variant)
                except Missing as missing:
                    self.skip(suite.name, "*", variant, str(missing))
                    continue
                except (RuntimeError, OSError) as error:
                    self.say(f"skipping {suite.name} under {variant.name}: {error}")
                    self.skip(suite.name, "*", variant, str(error))
                    continue
                if suite.include:
                    found = [c for c in found if suite.include.search(c.name)]
                listed[variant.name] = {c.name: c for c in found}
                for case in found:
                    cases.setdefault(case.name, case)
            known |= {n for c in cases for n in (c, f"{suite.name}/{c}")}
            chosen = [c for c in cases.values() if self.selected(suite, c.name)]
            variants = [v for v in variants if v.name in listed]
            if chosen and variants:
                plans.append(Plan(suite, chosen, variants, listed))
        if self.names is not None:
            known |= {
                n
                for s in self.skipped
                for n in (s["case"], f"{s['suite']}/{s['case']}")
            }
            unknown = sorted(self.names - known)
            if unknown:
                raise NbenchError(f"no such case: {', '.join(unknown)}")
        return plans

    def budgeted(self, plans):
        """The settings with the budget's share of each run of the plans
        (one at a time when serial)."""
        settings = self.settings
        runs = scheduled_runs(plans, settings)
        if not settings.budget or not runs:
            return settings
        slots = 1 if self.serial else max(1, len(self.host.cores))
        settings = settings.shared(runs, slots)
        self.say(
            f"budget {settings.budget:g}s: {runs} runs on {slots} cores, "
            f"{settings.forced['min_time'] * 1000:.1f} ms each"
        )
        return settings

    def jobs(self, plans):
        buckets: dict[str, list[Any]] = {"core": [], "group": [], "alone": []}
        for plan in plans:
            suite = plan.suite
            if not suite.scheduled:
                continue
            repetitions = self.settings.repetitions_of(suite.repetitions)
            parts = suite.passes()
            # Repetitions in one process: one job runs them all.
            together = suite.together(self.settings)
            for index, case in enumerate(plan.cases):
                for repetition in range(1 if together > 1 else repetitions):
                    shift = (repetition + index) % len(plan.variants)
                    for variant in plan.variants[shift:] + plan.variants[:shift]:
                        if not plan.has(case.name, variant):
                            self.skip(
                                suite.name, case.name, variant, "not in this variant"
                            )
                            continue
                        try:
                            argvs = [
                                suite.argv(case, variant, self, part, together)
                                for part in range(parts)
                            ]
                            env = self.env(variant, suite)
                            pin = suite.pin(variant, self)
                        except Missing as missing:
                            self.skip(suite.name, case.name, variant, str(missing))
                            continue
                        placement = suite.placement_of(case, self.host)
                        timeout, memory = suite.guard_of(case, self.settings, together)
                        # a repetition is every pass of the command
                        for part, argv in enumerate(argvs):
                            raw = (
                                self.out
                                / "raw"
                                / suite.name
                                / f"{safe(variant.name)}-{repetition}"
                                f"{f'.{part + 1}' if parts > 1 else ''}"
                                f"-{safe(case.name)}.txt"
                            )
                            buckets[placement].append(
                                Job(
                                    suite,
                                    case,
                                    variant,
                                    repetition,
                                    argv,
                                    env,
                                    suite.parser(variant),
                                    raw,
                                    case.threads,
                                    placement,
                                    variant.resources,
                                    part,
                                    parts,
                                    timeout,
                                    memory,
                                    pin,
                                )
                            )
        return [buckets["core"], buckets["group"], buckets["alone"]]

    # ---- iterations ----

    def compared_with(self, plans):
        """The baselines whose iterations its calibrated cases run: its own
        (--baseline), else of the run `nbench query changes` compares it
        with, of the reports (the latest of the machine that covers its
        selection, model.previous_of); None with --calibrate, or when there
        is none."""
        if self.settings.calibrate or not self.keep_iterations:
            return None
        if self.baselines is not None:
            return self.baselines
        reports = self.root / self.config.reports
        if not reports.is_dir():
            return None
        found = Store(reports).metas()
        runs = [
            Recorded(i, path, {"meta": meta})
            for i, (path, _, meta) in enumerate(found)
            if meta.get("id") != self.host_meta["id"]
        ]
        names = {p.suite.name for p in plans}
        documents = {}

        def shares(q):
            if q.index not in documents:
                path = found[q.index][0]
                documents[q.index] = load(path) if path is not None else None
            document = documents[q.index]
            return document is not None and bool(
                names & {s["name"] for s in document["suites"]}
            )

        q = previous_of(
            runs, Recorded(len(found), None, {"meta": self.own_meta()}), shares
        )
        if q is None:
            return None
        path = found[q.index][0]
        directory = (
            path.parent if path is not None and path.name == "results.json" else None
        )
        document = documents[q.index]
        if document is None:
            return None
        return compared.one(directory, document, keys_of(plans))

    def size(self, plans, given):
        """The iterations of each calibrated case under each variant: those it
        ran in its baseline (compared_with), so that its counts per
        operation, which hold what it does once over its iterations,
        compare. A case calibrates anew where its baseline has none of it (a
        case new since, or one that failed there), where its suite's limits
        changed since (given.sizing), or where its baseline's took less than
        a tenth of its minimum time now or more than its wall time (its
        code, or the host, sped up or slowed down that much); a case of
        fixed iterations runs those."""
        source = self.compared_with(plans)
        if source is None:
            return
        self.sized_from = source.ids()
        for plan in plans:
            suite = plan.suite
            if not suite.calibrates:
                continue
            for case in plan.cases:
                limits = suite.limits_of(case, self.settings)
                if limits["iterations"]:
                    continue
                for variant in plan.variants:
                    found = source.of((suite.name, case.name, variant.name))
                    if not plan.has(case.name, variant) or found is None:
                        continue
                    document, name = found
                    other = {s["name"]: s for s in document["suites"]}[suite.name]
                    result = other["cases"].get(case.name, {}).get(name)
                    then = (document["meta"].get("sizing") or {}).get("limits")
                    changed = then is not None and then.get(suite.name) not in (
                        None,
                        given.sizing(suite),
                    )
                    why = None
                    count = result.get("iterations")
                    if changed:
                        why = "the limits of its suite changed since"
                    elif not count:
                        why = "that run has no iterations of it"
                    else:
                        took = (
                            (result.get("ns_per_op") or 0)
                            * (result.get("operations") or 0)
                            / 1e9
                        )
                        if took > limits["max_wall"]:
                            why = (
                                f"its {int(count)} iterations took {took * 1e3:.3g} ms "
                                f"there, past its wall time of "
                                f"{limits['max_wall'] * 1e3:.3g} ms"
                            )
                        elif 0 < took < limits["min_time"] / 10:
                            why = (
                                f"its {int(count)} iterations took {took * 1e3:.3g} ms "
                                f"there, under a tenth of its minimum time of "
                                f"{limits['min_time'] * 1e3:.3g} ms"
                            )
                    if why:
                        self.calibrated.append(
                            {
                                "suite": suite.name,
                                "case": case.name,
                                "variant": variant.name,
                                "reason": why,
                            }
                        )
                    else:
                        self.sized[(suite.name, case.name, variant.name)] = int(count)

    def limit_memory(self, phases):
        """The memory limits of jobs hold, or nothing runs: a limit asked
        for is part of the run, so where systemd-run cannot start a scope
        with it, or the scope cannot hold the program (a Windows program),
        the run stops before it starts."""
        limited = [job for jobs in phases for job in jobs if job.memory]
        if not limited:
            return
        for job in limited:
            why = job.suite.foreign(job.variant, self)
            if why:
                raise NbenchError(
                    f"a memory limit is set for suite {job.suite.name}, but "
                    f"cannot bind its program: {why}, out of reach of the "
                    "cgroup that would limit it; --memory 0 runs without"
                )
        works, how = memory_limits()
        if not works:
            raise NbenchError(
                f"a memory limit is set, but cannot be enforced here "
                f"({how}): it needs systemd's user manager and cgroup v2; "
                "--memory 0 runs without"
            )
        self.expand_environment, self.memory_limit = how, "systemd-run"

    def fixtures(self, phases):
        commands = "\n".join(" ".join(job.argv) for jobs in phases for job in jobs)
        for name, write in self.config.fixtures.items():
            path = self.work / name
            if str(path) in commands and not path.exists():
                self.say(f"writing fixture {name}")
                self.work.mkdir(parents=True, exist_ok=True)
                write(path)

    # ---- running ----

    def finish(self, suite, variant, metrics):
        """A run's metrics checked by the variant and derived by the suite."""
        context = metrics.pop("context", None) or {}
        if "error" not in metrics and variant.verify and context:
            verdict = (
                variant.verify(context, variant)
                if takes_two(variant.verify)
                else variant.verify(context)
            )
            if verdict not in (None, True):
                metrics = {
                    "error": verdict if isinstance(verdict, str) else "verify failed"
                }
        if "error" not in metrics and suite.derive:
            derived.apply(self.expressions[suite.name], metrics)
        return metrics

    def record(self, suite, case, variant, repetition, metrics):
        """A run's metrics, and those of the cases it reported besides its
        own (sub-cases), each a case of its own. A run that reported only
        sub-cases is not a case."""
        subcases = metrics.pop("subcases", {})
        for name, sub in subcases.items():
            if "error" not in sub and suite.derive:
                derived.apply(self.expressions[suite.name], sub)
            self.parents.setdefault(suite.name, {})[name] = case
            self.store(suite, name, variant, repetition, sub)
        own = [
            k
            for k, v in metrics.items()
            if isinstance(v, (int, float))
            and not isinstance(v, bool)
            and k not in ("iterations", "operations", "threads")
        ]
        if "error" in metrics or own or not subcases:
            self.store(suite, case, variant, repetition, metrics)

    def store(self, suite, case, variant, repetition, metrics):
        self.runs.setdefault(suite.name, {}).setdefault(case, {}).setdefault(
            variant.name, []
        ).append(metrics)
        self.rows.append(
            {
                "suite": suite.name,
                "case": case,
                "variant": variant.name,
                "repetition": repetition,
                **metrics,
            }
        )

    def note(self, job, metrics):
        """Keeps what a run's program warned of (its parser's "warnings":
        counters it lacked), of each repetition it ran, by case."""
        if not isinstance(metrics, dict):
            return
        for run in [metrics, *metrics.get("repeated", ())]:
            for warning in run.pop("warnings", ()):
                self.warned.setdefault(job.suite.name, {}).setdefault(
                    warning, set()
                ).add(job.case.name)

    def measure(self, suite, case, variant, repetition):
        raw = (
            self.out
            / "raw"
            / suite.name
            / f"{safe(variant.name)}-{repetition}-{safe(case.name)}.json"
        )
        raw.parent.mkdir(parents=True, exist_ok=True)
        try:
            found = suite.measure(case.name, variant)
            raw.write_text(json.dumps(found, indent=1, default=str))
            if isinstance(found, dict) and "error" in found:
                return {"error": str(found["error"])}
            found = dict(found or {})
            cases = found.pop("cases", {})
            metrics = dict(flatten(found))
            if cases:
                metrics["subcases"] = {
                    name: (
                        {"error": str(m["error"])} if "error" in m else dict(flatten(m))
                    )
                    for name, m in cases.items()
                }
            return metrics
        except Exception as error:  # a measure function's failure is data
            raw.write_text(traceback.format_exc())
            return {"error": f"{type(error).__name__}: {error}"}

    def execute(self):
        self.claim()
        self.prepare()
        self.expressions = {
            s.name: {k: derived.Expression(v) for k, v in s.derive.items()}
            for s in self.config.suites
        }
        plans = self.plan()
        if not plans:
            raise NbenchError("nothing to run")
        self.plans = plans
        given = self.settings
        self.settings = self.budgeted(plans)
        if self.choose is not None:
            self.baselines = self.choose(plans)
        self.size(plans, given)
        self.sizing = {
            "from": self.sized_from,
            "calibrate": given.calibrate,
            "limits": {
                p.suite.name: given.sizing(p.suite) for p in plans if p.suite.calibrates
            },
        }
        if self.sized_from:
            runs = "run" if len(self.sized_from) == 1 else "runs"
            self.say(
                f"{len(self.sized)} cases run the iterations of {runs} "
                f"{', '.join(self.sized_from)}"
                + (
                    f", {len(self.calibrated)} calibrate anew"
                    if self.calibrated
                    else ""
                )
            )
        phases = self.jobs(plans)
        self.limit_memory(phases)
        self.fixtures(phases)
        python = [
            (p, case, v, r)
            for p in plans
            if not p.suite.scheduled
            for r in range(p.suite.repetitions or 1)
            for case in p.cases
            for v in p.variants
            if p.has(case.name, v)
        ]
        total = sum(map(len, phases)) + len(python)
        self.say(
            f"{sum(len(p.cases) for p in plans)} cases in {len(plans)} "
            f"suites, {len(self.variants)} variants: {total} runs "
            f"{'one at a time' if self.serial else 'side by side'} "
            f"-> {self.out}"
        )
        start, done = time.monotonic(), [0]

        def progress(name):
            done[0] += 1
            if self.verbose:
                print(
                    f"\r{done[0]}/{total} {time.monotonic() - start:5.0f}s "
                    f"{name[:56]:<56}",
                    end="",
                    file=sys.stderr,
                    flush=True,
                )

        passes: dict[tuple[str, str, str, int], dict[int, Any]] = {}

        def finished(job, metrics):
            progress(f"{job.suite.name}/{job.case.name}")
            self.note(job, metrics)
            repeated = (
                metrics.pop("repeated", None) if isinstance(metrics, dict) else None
            )
            if repeated:
                # the repetitions one process ran: a record each
                for repetition, each in enumerate([metrics, *repeated]):
                    each = self.finish(job.suite, job.variant, each)
                    self.record(job.suite, job.case.name, job.variant, repetition, each)
                return
            if job.parts > 1:
                key = (job.suite.name, job.case.name, job.variant.name, job.repetition)
                done = passes.setdefault(key, {})
                done[job.part] = metrics
                if len(done) < job.parts:
                    return
                metrics = merged([done[p] for p in range(job.parts)], job.suite.agree)
                del passes[key]
            metrics = self.finish(job.suite, job.variant, metrics)
            self.record(job.suite, job.case.name, job.variant, job.repetition, metrics)

        schedule(phases, self.host, self.serial, finished, self.expand_environment)
        for plan in plans:
            if plan.suite.scheduled:
                continue
            suite = plan.suite
            work = [w for w in python if w[0] is plan]
            workers = suite.jobs or max(1, (os.cpu_count() or 2) // 2)
            with concurrent.futures.ThreadPoolExecutor(workers) as pool:
                futures = {
                    pool.submit(self.measure, suite, case, v, r): (case, v, r)
                    for _, case, v, r in work
                }
                for future in concurrent.futures.as_completed(futures):
                    case, variant, repetition = futures[future]
                    metrics = self.finish(suite, variant, future.result())
                    self.record(suite, case.name, variant, repetition, metrics)
                    progress(f"{suite.name}/{case.name}")
        if self.verbose:
            print(file=sys.stderr)
        return self.document(plans)

    # ---- results ----

    def meta(self):
        """What the results say of the run: the host's, the settings, the
        variants'."""
        meta = dict(self.host_meta)
        meta.update(
            {
                "project": self.config.name,
                "reference": self.reference,
                **self.settings.meta(),
                "memory_limit": self.memory_limit,
                "serial": self.serial,
                "filter": self.filter.pattern if self.filter else "",
                "selection": self.selection(),
                "sizing": self.sizing,
                "threshold": self.threshold,
                "variant_order": [v.name for v in self.variants],
                "explorer": self.in_reports(),
                "variants": {
                    v.name: {
                        "base": v.base,
                        "cell": v.cell,
                        "dims": v.dims,
                        "artifact": self.artifact(v),
                        **describe(self.artifact(v)),
                        "values": v.subst,
                        "env": {
                            k: (None if val is None else self.expand(val, v))
                            for k, val in v.env.items()
                        },
                    }
                    for v in self.variants
                },
            }
        )
        return meta

    def document(self, plans):
        """The results of what the run recorded (document.py)."""
        made = results.document(
            results.Recorded(
                config=self.config,
                plans=plans,
                variants=self.variants,
                runs=self.runs,
                parents=self.parents,
                expressions=self.expressions,
                warned=self.warned,
                skipped=self.skipped,
                calibrated=self.calibrated,
                meta=self.meta(),
            )
        )
        for warning in made["warnings"]:
            self.say(f"warning: {warning}")
        return made

    def in_reports(self):
        """Whether the report is one of the reports directory's, which
        explorer.html covers."""
        reports = (self.root / self.config.reports).resolve()
        return self.out.resolve().parent == reports

    def artifact(self, variant):
        if not variant.artifact:
            return ""
        try:
            return self.expand(variant.artifact, variant)
        except Missing:
            return ""

    def write(self, document):
        """Writes the results; returns them as every reader reads them."""
        stored = save(self.out / "results.json", document)
        keys = sorted(
            {k for r in self.rows for k in r}
            - {"suite", "case", "variant", "repetition"}
        )
        with open(self.out / "results.csv", "w", newline="") as file:
            writer = csv.DictWriter(
                file, ["suite", "case", "variant", "repetition", *keys]
            )
            writer.writeheader()
            writer.writerows(self.rows)
        return stored
