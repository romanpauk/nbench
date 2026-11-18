"""Suites: where cases come from, how one runs, and how its output reads."""

import itertools
import re
import shutil
import subprocess
import threading
from collections.abc import Callable
from typing import Any

from . import parsers
from .collectors import perf_stat, time
from .variants import Missing, expand


class Case:
    def __init__(self, name, threads=1, template=None, params=None):
        self.name, self.threads = name, threads
        self.template, self.params = template, dict(params or {})


def threads_of(name):
    found = re.search(r"threads:(\d+)", name)
    return int(found.group(1)) if found else 1


def seconds(spec):
    """0.1, "0.1s", "100ms", "2s", "10m", "1h" as seconds."""
    if isinstance(spec, (int, float)):
        return float(spec)
    found = re.fullmatch(r"\s*([\d.]+)\s*(ns|us|µs|ms|min|m|h|s)?\s*", str(spec))
    if not found:
        raise ValueError(f"not a time: {spec!r}")
    scale = {
        "ns": 1e-9,
        "us": 1e-6,
        "µs": 1e-6,
        "ms": 1e-3,
        "s": 1,
        "m": 60,
        "min": 60,
        "h": 3600,
        None: 1,
    }
    return float(found.group(1)) * scale[found.group(2)]


def size(spec):
    """4096, "512M", "4G", "1.5GiB" as bytes: K, M, G and T are powers of
    1024, as systemd's MemoryMax takes them."""
    if isinstance(spec, (int, float)):
        return int(spec)
    found = re.fullmatch(r"\s*([\d.]+)\s*([KMGT]?)(?:i?B)?\s*", str(spec), re.I)
    if not found:
        raise ValueError(f"not a size: {spec!r}")
    power = " KMGT".index(found.group(2).upper() or " ")
    return int(float(found.group(1)) * 1024**power)


def per_case(spec, name):
    """A suite's setting of one case: the value, or of {regex: value} the
    first whose regex the name matches (None when none does)."""
    if isinstance(spec, dict):
        return next((v for k, v in spec.items() if re.search(k, name)), None)
    return spec


def fraction(spec):
    """0.02 or "2%" as a fraction."""
    if isinstance(spec, (int, float)):
        return float(spec)
    text = str(spec).strip()
    if text.endswith("%"):
        return float(text[:-1]) / 100
    return float(text)


def names(listing):
    """Case names, one per line: Google Benchmark's may hold spaces."""
    return [line.strip() for line in listing.splitlines() if line.strip()]


def default_group(name):
    """The first part of a name without template arguments:
    fill<set<int>>/1024 is fill."""
    while True:
        stripped = re.sub(r"<[^<>]*>", "", name)
        if stripped == name:
            return name.split("/")[0]
        name = stripped


def posix_escape(text):
    """text matched literally by a POSIX extended regular expression, which
    Google Benchmark's filter is: only the special characters escaped."""
    return re.sub(r"([.\[\]()*+?{}|^$\\])", r"\\\1", text)


class Suite:
    """What every suite takes.

    title, description  shown in the reports
    group        group(case name) -> the group the reports put it in
    alone        a regular expression of cases that run alone on the machine
    placement    "core", "group" or "alone" for every case; by default from
                 the case's threads
    min_time     a time ("0.5s") or {regex: time or (full, quick)}: a
                 longer run for the cases that need one
    max_wall     the wall time a case runs at most, as a case that pauses
                 for work it does not measure runs longer than it measures
                 (default: ten times min_time)
    min_iterations  the iterations after which a case has run enough
                 whatever its time: for counts, which a short run gives
    stable       a fraction (0.02, "2%"): a case has run enough once two
                 spans in a row of a millisecond agree on its time per
                 iteration within it
    iterations   iterations every case runs, in place of calibrating
    in_process   the repetitions of a case in one process of a native
                 program, one after the other, not each in a process of
                 its own interleaved with the other variants'
                 The command line's --min-time, --max-wall,
                 --min-iterations, --stable, --iterations and --budget
                 replace the suite's; the suite's replace the config's.
    timeout      a time ("10m") or {regex: time}: a run of the program
                 still running after it is killed, and fails as timed out;
                 0 for none (default: none, but a native program's run
                 gets twenty times its wall time, at least five minutes)
    memory       a size ("4G") or {regex: size}: the memory a run of the
                 program may use, swap included, in a cgroup of its own
                 (systemd-run --user); one that uses more is killed, and
                 fails as over the memory limit. The command line's
                 --timeout and --memory replace these, as the limits above.
    quick        the cases of --quick: None every case, False none, a list of
                 names or a regular expression
    repetitions  replaces the run's repetitions for this suite
    agree        metric keys every run of a case must agree on, across
                 variants (an output hash, a count of guest instructions)
    derive       {key: expression} computed from each run's metrics
                 ("cycles / guest_instructions")
    variants     the variants it applies to: names, or a predicate
    requires     a command that must succeed, or a callable returning true
    collectors   wrap each run (time(), perf_stat()); one with more perf
                 events than the core counts at once runs the command
                 once per group (passes), merged into one run
    parse        replaces the suite's parser (a variant's parser of this
                 suite replaces it in turn)
    primary      the metric that ranks variants and repetitions
    aggregate    "best-run": every metric from the run best by primary;
                 "best-each": each metric's best over the runs (the
                 config's derivations read the run best by primary)
    env          variables every run of the suite gets
    exit_codes   the exit statuses of a successful run; None takes any
                 (a runner that passes on its guest's status)
    include      a regular expression of the cases the suite takes of what
                 its program lists (several suites over one program)
    params       a case's parameters from its name: a regular expression
                 with named groups, or params(name) -> {name: value}; the
                 name's NAME:VALUE parts (threads:4) are parameters too
    metrics      Metric definitions of this suite's keys, before the
                 config's and the defaults: what a key is here (instructions
                 per operation, or per run)
    operation    what an operation is ("guest instruction", "element"): the
                 units per operation say it (ns per guest instruction)

    A case is one measured thing, named by its parameters; a metric is a
    quantity of it. What tells cases apart (an operation, a phase, a
    percentile's call) belongs in the case, not in a metric's name.
    """

    kind: str = "suite"
    default_primary: str | None = "ns_per_op"

    def __init__(
        self,
        name,
        *,
        title=None,
        description="",
        group=None,
        alone=None,
        placement=None,
        min_time=None,
        max_wall=None,
        min_iterations=None,
        stable=None,
        iterations=None,
        in_process=False,
        timeout=None,
        memory=None,
        quick=None,
        repetitions=None,
        agree=(),
        derive=None,
        variants=None,
        requires=None,
        collectors=(),
        parse=None,
        primary=None,
        aggregate="best-run",
        env=None,
        exit_codes=(0,),
        include=None,
        params=None,
        metrics=(),
        operation=None,
    ):
        if "/" in name:
            raise ValueError(f"suite {name}: no / in a suite name")
        if aggregate not in ("best-run", "best-each"):
            raise ValueError(f"suite {name}: aggregate is best-run or best-each")
        self.name, self.title = name, title or name
        self.description = description
        self.group = group or default_group
        self.alone = re.compile(alone) if alone else None
        self.placement, self.min_time, self.quick = placement, min_time, quick
        self.max_wall, self.min_iterations = max_wall, min_iterations
        self.stable, self.iterations = stable, iterations
        self.in_process = in_process
        self.timeout, self.memory = timeout, memory
        self.repetitions, self.agree = repetitions, list(agree)
        self.derive = dict(derive or {})
        self.variants, self.requires = variants, requires
        self.collectors = list(collectors)
        self.parse = parse
        self.primary = primary or self.default_primary
        self.aggregate = aggregate
        self.env = dict(env or {})
        self.exit_codes = None if exit_codes is None else frozenset(exit_codes)
        self.include = re.compile(include) if include else None
        self.params = re.compile(params) if isinstance(params, str) else params
        self.metrics = list(metrics)
        self.operation = operation
        for collector in self.collectors:
            self.metrics += collector.metrics()

    def params_of(self, name, given=None):
        """A case's parameters: its NAME:VALUE parts, then the suite's
        pattern or function, then those the case was made with."""
        found = {}
        for part in name.split("/"):
            key, sep, value = part.partition(":")
            if sep and re.fullmatch(r"[A-Za-z_]\w*", key):
                found[key] = value
        if callable(self.params):
            found.update(self.params(name) or {})
        elif self.params is not None:
            match = self.params.search(name)
            if match:
                found.update(
                    {k: v for k, v in match.groupdict().items() if v is not None}
                )
        found.update(given or {})
        return {k: str(v) for k, v in found.items()}

    def applies(self, variant):
        if self.variants is None:
            return True
        if callable(self.variants):
            return bool(self.variants(variant))
        return variant.name in self.variants or variant.base in self.variants

    def placement_of(self, case, host):
        if self.placement:
            return self.placement
        if self.alone and self.alone.search(case.name):
            return "alone"
        return host.placement(case.threads)

    def limits_of(self, case, run):
        """How long a case runs: its minimum time and wall time in seconds,
        the iterations after which it ran enough, the stability that ends it
        (a fraction) and fixed iterations, each 0 or None when not set; of
        the command line (run.forced), else the suite, else the config."""
        forced = getattr(run, "forced", {}) or {}
        config = getattr(run, "config", None)

        def pick(key, own):
            if forced.get(key) is not None:
                return forced[key]
            if own is not None:
                return own
            return getattr(config, key, None) if config is not None else None

        if forced.get("min_time") is not None:
            min_time = seconds(forced["min_time"])
        else:
            min_time = self.min_time_of(case, run.quick, run.min_time)
        max_wall = pick("max_wall", self.max_wall)
        stable = pick("stable", self.stable)
        return {
            "min_time": min_time,
            "max_wall": seconds(max_wall) if max_wall is not None else None,
            "min_iterations": pick("min_iterations", self.min_iterations),
            "stable": fraction(stable) if stable is not None else None,
            "iterations": pick("iterations", self.iterations),
        }

    def guard_of(self, case, run, repetitions=1):
        """What a run of a case may take before it is killed: its time in
        seconds and its memory in bytes, None for no limit; of the command
        line, else the suite, else the config, else the suite's default
        time. `repetitions` is how many repetitions the process runs."""
        forced = getattr(run, "forced", {}) or {}
        config = getattr(run, "config", None)

        def pick(key):
            for spec in (
                forced.get(key),
                per_case(getattr(self, key), case.name),
                per_case(getattr(config, key, None), case.name),
            ):
                if spec is not None:
                    return spec
            return None

        timeout = pick("timeout")
        if timeout is None:
            timeout = self.default_timeout(case, run, repetitions)
        memory = pick("memory")
        return (
            (seconds(timeout) or None) if timeout is not None else None,
            (size(memory) or None) if memory is not None else None,
        )

    def default_timeout(self, case, run, repetitions):
        """The time a run of a case gets when nothing sets one: none, as
        the suite does not say how long its program runs."""
        return None

    def in_process_of(self, run):
        """Whether the repetitions of a case run in one process."""
        forced = getattr(run, "forced", {}) or {}
        return bool(forced.get("in_process") or self.in_process)

    def min_time_of(self, case, quick, default):
        spec = self.min_time
        if isinstance(spec, dict):
            spec = next((v for k, v in spec.items() if re.search(k, case.name)), None)
        if spec is None:
            return seconds(default)
        if isinstance(spec, tuple):
            spec = spec[1] if quick else spec[0]
        return seconds(spec)

    def in_quick(self, name):
        if self.quick is None:
            return True
        if self.quick is False:
            return False
        if isinstance(self.quick, str):
            return re.search(self.quick, name) is not None
        return name in self.quick

    def parser(self, variant):
        """The variant's parser of this suite, else the suite's own (its
        parse, or the protocol its programs print), else the variant's
        parser of every suite, else one that checks the exit status."""
        own = self.parse or (self.default_parse if self.protocol else None)
        chosen = (
            variant.parse.get(self.name)
            or own
            or variant.parse.get("*")
            or self.default_parse
        )
        combined = parsers.combine([chosen] + [c.parse for c in self.collectors])
        codes = self.exit_codes
        if codes == frozenset({0}):
            return combined

        def parse(stdout, stderr, returncode):
            ok = codes is None or returncode in codes
            return combined(stdout, stderr, 0 if ok else returncode or 1)

        return parse

    def passes(self):
        """How many times each run's command runs: once for each group of
        events its collectors count (perf_stat with more than fit the
        core's counters)."""
        return max([c.passes() for c in self.collectors] + [1])

    def wrap(self, argv, part=0):
        """argv under the collectors, for pass `part` of a run."""
        wrapped = []
        for collector in self.collectors:
            wrapped += collector.argv(part)
        return wrapped + argv

    default_parse: Callable[..., dict[str, Any]] | None = None
    # whether default_parse reads a protocol of the suite's programs (the
    # harness', Google Benchmark's), which a variant's parser of every
    # suite does not replace
    protocol = False

    def list_cases(self, run, variant):
        raise NotImplementedError

    def argv(self, case, variant, run, part=0):
        raise NotImplementedError


class Native(Suite):
    """A program built with nbench/bench.hpp: --list names its cases,
    --run CASE runs one and prints the nbench protocol.

    binary   the program: a path with {name} substitutions, or
             binary(variant) -> path, called once for each variant before
             its cases are listed, which may build the program (of sources
             a project generates for each variant)"""

    kind = "native"
    protocol = True
    default_parse = staticmethod(parsers.native)

    def __init__(self, name, binary, *, args=(), **options):
        super().__init__(name, **options)
        self.binary, self.args = binary, list(args)
        self.programs, self.programs_lock = {}, threading.Lock()

    def program(self, run, variant):
        """The program of a variant: binary(variant) once, when binary is
        a function; else binary with the variant's substitutions."""
        if not callable(self.binary):
            return run.expand(self.binary, variant)
        with self.programs_lock:
            if variant.name not in self.programs:
                self.programs[variant.name] = str(self.binary(variant))
            return self.programs[variant.name]

    def list_cases(self, run, variant):
        binary = self.program(run, variant)
        listed = subprocess.run(
            [binary, "--list"],
            env=run.env(variant, self),
            capture_output=True,
            text=True,
        )
        if listed.returncode != 0:
            raise RuntimeError(
                f"{binary} --list: " + parsers.failure(listed.stderr, listed.returncode)
            )
        return [Case(n, threads_of(n)) for n in names(listed.stdout)]

    def default_timeout(self, case, run, repetitions):
        """Twenty times the wall time the harness stops a case at, at least
        five minutes (for what a case does around its loop); none when
        the iterations are fixed, as they take what they take."""
        limits = self.limits_of(case, run)
        if limits["iterations"]:
            return None
        wall = limits["max_wall"] or 10 * limits["min_time"]
        return max(300.0, 20 * wall * repetitions)

    def argv(self, case, variant, run, part=0, repetitions=1):
        limits = self.limits_of(case, run)
        argv = [
            self.program(run, variant),
            "--run",
            case.name,
            "--min-time-ns",
            str(int(limits["min_time"] * 1e9)),
        ]
        if limits["max_wall"]:
            argv += ["--max-wall-ns", str(int(limits["max_wall"] * 1e9))]
        if limits["min_iterations"]:
            argv += ["--min-iterations", str(int(limits["min_iterations"]))]
        if limits["stable"]:
            argv += ["--stable-pct", str(max(1, round(limits["stable"] * 100)))]
        if limits["iterations"]:
            argv += ["--iterations", str(int(limits["iterations"]))]
        if repetitions > 1:
            argv += ["--repetitions", str(repetitions)]
        return self.wrap(argv + [run.expand(a, variant) for a in self.args], part)


class GoogleBenchmark(Suite):
    """A Google Benchmark program, one case per process."""

    kind = "gbench"
    protocol = True
    default_parse = staticmethod(parsers.gbench)

    def __init__(self, name, binary, *, args=(), **options):
        super().__init__(name, **options)
        self.binary, self.args = binary, list(args)

    def list_cases(self, run, variant):
        binary = run.expand(self.binary, variant)
        listed = subprocess.run(
            [binary, "--benchmark_list_tests"],
            env=run.env(variant, self),
            capture_output=True,
            text=True,
        )
        if listed.returncode != 0:
            raise RuntimeError(
                f"{binary} --benchmark_list_tests: "
                + parsers.failure(listed.stderr, listed.returncode)
            )
        return [Case(n, threads_of(n)) for n in names(listed.stdout)]

    def argv(self, case, variant, run, part=0, repetitions=1):
        limits = self.limits_of(case, run)
        # Google Benchmark takes a time or a number of iterations ("100x").
        count = limits["iterations"] or limits["min_iterations"]
        least = f"{int(count)}x" if count else f"{limits['min_time']:g}s"
        return self.wrap(
            [
                run.expand(self.binary, variant),
                f"--benchmark_filter=^{posix_escape(case.name)}$",
                "--benchmark_format=json",
                f"--benchmark_min_time={least}",
            ]
            + [run.expand(a, variant) for a in self.args],
            part,
        )


class Command(Suite):
    """Shell commands.

    run           a template, or {case name: template or (template, tool,
                  ...)}: a case whose tools are not installed is skipped
    values        {name: [values]}: one case for each combination, its
                  values substituted into run, case and threads, and its
                  parameters; or a list of {name: value}, one case each
    quick_values  values for --quick
    case          the case name, a template of the values; by default the
                  values joined by /
    threads       the threads of a case: a number or a template ("{t}")
    discard_output  send stdout to /dev/null (output parsed from stderr or
                  collectors only)

    By default a case's metrics come from its collectors and from parse."""

    kind = "command"
    default_primary = "wall_s"

    def __init__(
        self,
        name,
        run,
        *,
        values=None,
        quick_values=None,
        case=None,
        threads=1,
        discard_output=False,
        **options,
    ):
        super().__init__(name, **options)
        self.run = run
        self.grid = values if isinstance(values, list) else dict(values or {})
        self.quick_grid = quick_values
        self.case, self.threads = case, threads
        self.discard_output = discard_output

    def default_parse(self, stdout, stderr, returncode):
        if returncode != 0:
            return {"error": parsers.failure(stderr, returncode)}
        return {}

    def list_cases(self, run, variant):
        if isinstance(self.run, dict):
            cases = []
            for title, spec in self.run.items():
                template, *needs = spec if isinstance(spec, tuple) else (spec,)
                missing = [t for t in needs if not shutil.which(t)]
                if missing:
                    run.skip(
                        self.name, title, variant, f"{missing[0]} is not installed"
                    )
                    continue
                cases.append(Case(title, self.threads_value({}), template=template))
            return cases
        params = self.quick_grid if run.quick and self.quick_grid else self.grid
        if isinstance(params, list):
            bindings = [{n: str(v) for n, v in b.items()} for b in params]
        else:
            names = list(params)
            bindings = [
                {n: str(v) for n, v in zip(names, values, strict=True)}
                for values in itertools.product(*(params[n] for n in names))
            ]
        cases = []
        for bound in bindings:
            name = (
                expand(self.case, bound)
                if self.case
                else "/".join(bound.values()) or self.name
            )
            cases.append(
                Case(name, self.threads_value(bound), template=self.run, params=bound)
            )
        return cases

    def threads_value(self, bound):
        return int(expand(str(self.threads), bound))

    def argv(self, case, variant, run, part=0):
        command = run.expand(case.template, variant, case.params)
        if self.discard_output:
            command += " > /dev/null"
        return self.wrap(["sh", "-c", command], part)


def Programs(name, programs, *, collectors=None, **options):
    """Real programs, each a case run alone on the machine under time and
    perf stat, its output discarded; wall time ranks them."""
    options.setdefault("placement", "alone")
    options.setdefault("discard_output", True)
    return Command(
        name,
        dict(programs),
        collectors=collectors if collectors is not None else [time(), perf_stat()],
        **options,
    )


class Python(Suite):
    """Cases measured by a Python function in the nbench process.

    cases    names, {name: parameters}, or cases(variant) -> either
    measure  measure(case, variant) -> {key: number or nested dict}; nested
             keys are joined with / (object/sections/code); "error" fails
             the case; {"cases": {name: metrics}} reports cases of the one
             measure (the operations one program counts)
             variant.values holds the substitutions ({tree}).
    jobs     how many measure at once (they run in threads)

    Python suites run after the scheduled ones; repetitions default to 1."""

    kind = "python"
    default_primary = None

    def __init__(self, name, cases, measure, *, jobs=None, **options):
        options.setdefault("repetitions", 1)
        super().__init__(name, **options)
        self.cases_of, self.measure, self.jobs = cases, measure, jobs

    def list_cases(self, run, variant):
        names = self.cases_of(variant) if callable(self.cases_of) else self.cases_of
        if isinstance(names, dict):
            return [Case(str(n), params=p) for n, p in names.items()]
        return [Case(str(n)) for n in names]


def flatten(value, path=()):
    """Numbers of a nested dict by keys joined with /."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from flatten(inner, (*path, str(key)))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield "/".join(path), value


__all__ = [
    "Case",
    "Command",
    "GoogleBenchmark",
    "Missing",
    "Native",
    "Programs",
    "Python",
    "Suite",
    "flatten",
    "seconds",
]
