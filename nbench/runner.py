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
import time
import traceback
from pathlib import Path
from typing import Any

from . import derive as derived
from .aggregate import aggregate, disagreements
from .collectors import Time
from .meta import describe, host_meta
from .metrics import FALLBACK, Metrics
from .scheduler import Job, memory_limits, schedule
from .store import SCHEMA, save
from .suites import Native, Python, flatten, seconds
from .topology import Host
from .variants import Context, Missing, PrepareError, Variant, expand, from_spec, plain

PREPARED = {"tree", "build", "commit", "value"}


def per_operation(described, operation):
    """Units per operation named by what an operation is."""
    if operation:
        for m in described.values():
            m["unit"] = re.sub(r"/op$", f" per {operation}", m["unit"]).strip()
    return described


def case_like_keys(name, table, metrics):
    """A warning when a suite's metric keys look like cases: many keys,
    most of them in few of the cases (an operation's or a phase's name in
    the key, where it should name a case)."""
    seen: dict[str, int] = {}
    for by_variant in table.values():
        keys = {
            k
            for result in by_variant.values()
            for k in result
            if k not in ("error", "reps")
            and metrics.get(k).section != "run"
            and not re.search(r"_(median|worst|spread|noise)$", k)
        }
        for key in keys:
            seen[key] = seen.get(key, 0) + 1
    if len(seen) < 24 or len(table) < 2:
        return None
    share = sorted(n / len(table) for n in seen.values())
    if share[len(share) // 2] >= 0.5:
        return None
    return (
        f"suite {name}: {len(seen)} metric keys, most of them in few "
        "cases; if a key names what was measured (an operation, a "
        "phase), make it a case"
    )


def lacking(wanted, have, say):
    """Warnings of keys no result of a variant has: wanted {name: keys},
    have {variant: keys its results have}; say(name, missing, under)
    words one."""
    found: dict[tuple[str, tuple[str, ...]], list[str]] = {}
    for variant, keys in have.items():
        for name, needs in wanted.items():
            missing = sorted(set(needs) - keys)
            if missing:
                found.setdefault((name, tuple(missing)), []).append(variant)
    return [
        say(
            name,
            ", ".join(missing),
            "" if len(variants) == len(have) else f" under {', '.join(variants)}",
        )
        for (name, missing), variants in found.items()
    ]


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


class Plan:
    """One suite's part of a run: its cases, the variants it runs under, and
    which variant has which case."""

    def __init__(self, suite, cases, variants, listed):
        self.suite, self.cases, self.variants = suite, cases, variants
        self.listed = listed

    def has(self, case, variant):
        return case in self.listed.get(variant.name, ())


class Run:
    def __init__(
        self,
        config,
        *,
        specs=(),
        quick=False,
        filter=None,
        suites=None,
        repetitions=None,
        min_time=None,
        limits=None,
        budget=None,
        serial=False,
        cpus=None,
        out=None,
        reference=None,
        threshold=None,
        machine=None,
        tags=None,
        verbose=True,
    ):
        self.config, self.root = config, Path(config.root)
        self.quick, self.serial, self.verbose = quick, serial, verbose
        self.repetitions = repetitions or (
            config.quick_repetitions if quick else config.repetitions
        )
        # The command line's repetitions replace a suite's.
        self.forced_repetitions = repetitions
        self.min_time = min_time or config.min_time
        # What the command line sets of how long a case runs, which replaces
        # what a suite and the config set: min_time, max_wall,
        # min_iterations, stable, iterations and in_process.
        self.forced = {k: v for k, v in (limits or {}).items() if v is not None}
        if min_time is not None:
            self.forced["min_time"] = min_time
        self.budget = seconds(budget) if budget else None
        # how jobs' memory is limited (limit_memory), and whether
        # systemd-run takes --expand-environment
        self.memory_limit: str | None = None
        self.expand_environment = True
        self.filter = re.compile(filter) if filter else None
        self.suite_filter = re.compile(suites) if suites else None
        self.host = Host(cpus)
        self.cache = self.root / config.cache
        self.threshold = config.threshold if threshold is None else threshold
        self.meta = host_meta(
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
                / f"{self.meta['stamp']}-{self.meta['commit'] or 'nogit'}"
                f"{'-quick' if quick else ''}"
            )
        )
        self.skipped, self.skip_seen = [], set()
        self.variants = self.resolve(specs)
        self.reference_name = reference
        self.runs, self.rows, self.parents = {}, [], {}

    @property
    def work(self):
        return self.out / "fixtures"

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
            sys.exit("nbench: no variants: give -v NAME=VALUE")
        names = [v.name for v in variants]
        if len(set(names)) != len(names):
            sys.exit(f"nbench: variant names repeat: {' '.join(names)}")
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

    def values(self, variant):
        values = {
            "root": str(self.root),
            "out": str(self.out),
            "python": sys.executable,
        }
        values.update({n: str(self.work / n) for n in self.config.fixtures})
        values.update(self.config.subst)
        values.update(variant.subst)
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

    def prepare(self):
        steps = [v for v in self.variants if v.prepare]
        if steps:
            self.out.mkdir(parents=True, exist_ok=True)
            with open(self.out / "prepare.log", "a") as log:
                ctx = Context(self.root, self.cache, log)
                for variant in steps:
                    self.say(f"preparing {variant.name}")
                    for step in variant.prepare:
                        try:
                            made = step(ctx, self.values(variant))
                        except PrepareError as error:
                            sys.exit(f"nbench: {variant.name}: {error}")
                        variant.subst.update(
                            {k: str(v) for k, v in (made or {}).items()}
                        )
        usable = []
        for variant in self.variants:
            why = self.satisfied(variant.requires, variant)
            if why:
                self.say(f"skipping {variant.name}: {why}")
                self.skip("*", "*", variant, why)
            else:
                usable.append(variant)
        if not usable:
            sys.exit("nbench: no variant is usable")
        self.variants = usable
        for variant in self.variants:
            variant.values = self.values(variant)
        names = [v.name for v in self.variants]
        bases = [v.base for v in self.variants]
        wanted = self.reference_name or self.config.reference
        self.reference = wanted if wanted in names or wanted in bases else bases[0]

    # ---- the plan ----

    def selected(self, suite, name):
        if self.quick and not suite.in_quick(name):
            return False
        return (
            self.filter is None
            or self.filter.search(name) is not None
            or self.filter.search(f"{suite.name}/{name}") is not None
        )

    def plan(self):
        plans = []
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
                sys.exit(f"nbench: suite {suite.name} needs /usr/bin/time")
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
                listed[variant.name] = {c.name for c in found}
                for case in found:
                    cases.setdefault(case.name, case)
            chosen = [c for c in cases.values() if self.selected(suite, c.name)]
            variants = [v for v in variants if v.name in listed]
            if chosen and variants:
                plans.append(Plan(suite, chosen, variants, listed))
        return plans

    def repetitions_of(self, suite):
        """The repetitions of a suite of programs: the command line's, else
        the suite's, else the config's. A Python suite repeats as it says."""
        return self.forced_repetitions or suite.repetitions or self.repetitions

    def apply_budget(self, plans):
        """With a budget, the time of each run: the budget over the runs the
        cores take side by side (one at a time when serial), half of it the
        minimum time and most of it the wall time, at least a millisecond.
        The command line's own --min-time and --max-wall stay."""
        if not self.budget:
            return
        runs = sum(
            len(p.cases) * len(p.variants) * self.repetitions_of(p.suite)
            for p in plans
            if not isinstance(p.suite, Python)
        )
        if not runs:
            return
        slots = 1 if self.serial else max(1, len(self.host.cores))
        share = self.budget * slots / runs
        self.forced.setdefault("min_time", max(0.001, share / 2))
        self.forced.setdefault("max_wall", max(0.002, share * 0.8))
        self.say(
            f"budget {self.budget:g}s: {runs} runs on {slots} cores, "
            f"{self.forced['min_time'] * 1000:.1f} ms each"
        )

    def jobs(self, plans):
        buckets: dict[str, list[Any]] = {"core": [], "group": [], "alone": []}
        self.apply_budget(plans)
        for plan in plans:
            suite = plan.suite
            if isinstance(suite, Python):
                continue
            repetitions = self.repetitions_of(suite)
            parts = suite.passes()
            # Repetitions in one process: one job runs them all.
            together = (
                repetitions
                if parts == 1
                and suite.protocol
                and isinstance(suite, Native)
                and suite.in_process_of(self)
                else 1
            )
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
                                if together > 1
                                else suite.argv(case, variant, self, part)
                                for part in range(parts)
                            ]
                            env = self.env(variant, suite)
                        except Missing as missing:
                            self.skip(suite.name, case.name, variant, str(missing))
                            continue
                        placement = suite.placement_of(case, self.host)
                        timeout, memory = suite.guard_of(case, self, together)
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
                                )
                            )
        return [buckets["core"], buckets["group"], buckets["alone"]]

    def limit_memory(self, phases):
        """The memory limits of jobs hold, or nothing runs: a limit asked
        for is part of the run, so where systemd-run cannot start a scope
        with it the run stops before it starts."""
        if not any(job.memory for jobs in phases for job in jobs):
            return
        works, how = memory_limits()
        if not works:
            sys.exit(
                f"nbench: a memory limit is set, but cannot be enforced here "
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
            derived.apply(suite.expressions, metrics)
        return metrics

    def record(self, suite, case, variant, repetition, metrics):
        """A run's metrics, and those of the cases it reported besides its
        own (sub-cases), each a case of its own. A run that reported only
        sub-cases is not a case."""
        subcases = metrics.pop("subcases", {})
        for name, sub in subcases.items():
            if "error" not in sub and suite.derive:
                derived.apply(suite.expressions, sub)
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
        for suite in self.config.suites:
            suite.expressions = {
                k: derived.Expression(v) for k, v in suite.derive.items()
            }
        plans = self.plan()
        if not plans:
            sys.exit("nbench: nothing to run")
        phases = self.jobs(plans)
        self.limit_memory(phases)
        self.fixtures(phases)
        python = [
            (p, case, v, r)
            for p in plans
            if isinstance(p.suite, Python)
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
            if not isinstance(plan.suite, Python):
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

    def suite_metrics(self, suite_metrics):
        return Metrics(list(suite_metrics) + self.config.metrics.configured)

    def document(self, plans):
        suites, disagreed, warnings = [], [], []
        view: dict[str, Any] = {}
        mixed: dict[str, Any] = {}
        for plan in plans:
            suite = plan.suite
            if not isinstance(suite, Python):
                warnings += [
                    f"suite {suite.name}: {w}"
                    for c in suite.collectors
                    for w in c.warnings()
                ]
            metrics = self.suite_metrics(suite.metrics)
            primary = suite.primary
            better = metrics.get(primary).better if primary else None
            recorded = self.runs.get(suite.name, {})

            def keep(key, metrics=metrics, primary=primary):
                """Repetitions kept: the primary metric's and those the
                suite, the config or the defaults define, not a family."""
                m = metrics.get(key)
                return key == primary or (
                    m is not FALLBACK and "*" not in m.key and m.section != "run"
                )

            children: dict[str, Any] = {}
            for sub, parent in self.parents.get(suite.name, {}).items():
                children.setdefault(parent, []).append(sub)
            table, params, groups, threads = {}, {}, {}, {}
            for case in plan.cases:
                names = (
                    [case.name]
                    if case.name in recorded or case.name not in children
                    else []
                )
                names += children.get(case.name, [])
                for name in names:
                    by_variant = recorded.get(name, {})
                    variants = (
                        plan.variants
                        if name == case.name
                        else [v for v in plan.variants if v.name in by_variant]
                    )
                    table[name] = {
                        v.name: aggregate(
                            by_variant.get(v.name, []),
                            primary,
                            better,
                            suite.aggregate,
                            metrics,
                            keep,
                        )
                        for v in variants
                        if name != case.name or plan.has(case.name, v)
                    }
                    params[name] = suite.params_of(name, case.params)
                    groups[name] = suite.group(name)
                    threads[name] = case.threads
                    for key, seen in disagreements(suite.agree, by_variant):
                        disagreed.append(
                            {
                                "suite": suite.name,
                                "case": name,
                                "key": key,
                                "values": seen,
                            }
                        )
            keys = {
                k
                for by_variant in table.values()
                for result in by_variant.values()
                for k in result
                if k not in ("error", "reps")
            }
            suites.append(
                {
                    "name": suite.name,
                    "title": suite.title,
                    "description": suite.description,
                    "kind": suite.kind,
                    "primary": primary,
                    "groups": groups,
                    "threads": threads,
                    "params": params,
                    "metrics": per_operation(metrics.describe(keys), suite.operation),
                    "cases": table,
                }
            )
            warning = case_like_keys(suite.name, table, metrics)
            if warning:
                warnings.append(warning)
            # an expression whose keys a variant's runs lack yields nothing
            have: dict[str, set[str]] = {}
            for by_variant in recorded.values():
                for name, runs in by_variant.items():
                    for r in runs:
                        if "error" not in r:
                            have.setdefault(name, set()).update(r)
            prefix = f"suite {suite.name}"
            warnings += lacking(
                {k: e.names for k, e in suite.expressions.items()},
                have,
                lambda key, missing, under, prefix=prefix: (
                    f"{prefix}: no {key}{under}: no run has {missing}"
                ),
            )
            for case, by_variant in table.items():
                for variant, result in by_variant.items():
                    if "error" in result:
                        continue
                    runs = [
                        r
                        for r in recorded.get(case, {}).get(variant, [])
                        if "error" not in r
                    ]
                    if len(runs) > 1 and not (
                        primary and all(primary in r for r in runs)
                    ):
                        # no repetition is best: each metric is its own
                        mixed.setdefault(suite.name, primary)
                    elif suite.aggregate == "best-each":
                        # derivations read one repetition's metrics, so that
                        # a difference of two is of the same run
                        result = aggregate(runs, primary, better, "best-run", metrics)
                    view.setdefault(variant, {}).setdefault(suite.name, {})[case] = (
                        result
                    )
        for d in self.config.derive:
            for source in {*d.reads, d.into} & set(mixed):
                warnings.append(
                    f"derive {d.name}: "
                    + (
                        f"not every run of {source} has its primary {mixed[source]}"
                        if mixed[source]
                        else f"{source} has no primary"
                    )
                    + ", so a case's metrics come from different "
                    "repetitions"
                )
            for source, needs in d.reads.items():
                have = {
                    v: {k for result in cases.values() for k in result}
                    for v, by_suite in view.items()
                    for cases in [by_suite.get(source)]
                    if cases
                }
                warnings += lacking(
                    {source: needs},
                    have,
                    lambda source,
                    missing,
                    under,
                    d=d: f"derive {d.name}: no case of {source} has {missing}{under}",
                )
            table = {}
            for variant in self.variants:
                made = d.fn(view.get(variant.name, {}), variant) or {}
                for case, row in made.items():
                    table.setdefault(case, {})[variant.name] = row
            if not table:
                continue
            # the config's definitions name what a derivation made
            metrics = Metrics(self.config.metrics.configured + d.metrics)
            keys = {
                k
                for by_variant in table.values()
                for row in by_variant.values()
                for k in row
            }
            into = next((s for s in suites if s["name"] == d.into), None)
            if into is not None:
                # more metrics of cases the suite has
                for case, by_variant in table.items():
                    for variant, row in by_variant.items():
                        result = into["cases"].get(case, {}).get(variant)
                        if result is not None and "error" not in result:
                            result.update(row)
                        # and of what later derivations read
                        read = view.get(variant, {}).get(d.into, {}).get(case)
                        if read is not None and read is not result:
                            read.update(row)
                into["metrics"].update(metrics.describe(keys))
                continue
            suites.append(
                {
                    "name": d.name,
                    "title": d.title,
                    "description": d.description,
                    "kind": "derived",
                    "primary": d.primary,
                    "groups": dict.fromkeys(table, d.name),
                    "threads": dict.fromkeys(table, 1),
                    "params": {c: (d.params(c) if d.params else {}) for c in table},
                    "metrics": metrics.describe(keys),
                    "cases": table,
                }
            )
        for warning in warnings:
            self.say(f"warning: {warning}")
        keys = {
            k
            for s in suites
            for by_variant in s["cases"].values()
            for result in by_variant.values()
            for k in result
            if k not in ("error", "reps")
        }
        metrics = self.config.metrics
        meta = dict(self.meta)
        meta.update(
            {
                "project": self.config.name,
                "reference": self.reference,
                "repetitions": self.repetitions,
                "min_time": str(self.forced.get("min_time", self.min_time)),
                "limits": dict(self.forced),
                "budget": self.budget,
                "memory_limit": self.memory_limit,
                "quick": self.quick,
                "serial": self.serial,
                "filter": self.filter.pattern if self.filter else "",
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
        return {
            "schema": SCHEMA,
            "meta": meta,
            "metrics": metrics.describe(keys),
            "suites": suites,
            "disagreements": disagreed,
            "skipped": self.skipped,
            "warnings": warnings,
            "renamed": self.config.renamed,
        }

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
