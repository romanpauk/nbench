#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""The project's configuration: a Python file that defines `config`."""

import importlib.util
import subprocess
import sys
from pathlib import Path

from .counters import DEFAULT
from .errors import NbenchError
from .metrics import Metrics

NAMES = [
    "nbench_conf.py",
    "benchmarks/nbench_conf.py",
    "benchmark/nbench_conf.py",
    "bench/nbench_conf.py",
]


class Config:
    """What a project benchmarks and how.

    name              the report's title
    suites            Native, GoogleBenchmark, Command, Programs, Python
    metrics           Metric definitions, before the defaults
    counters          Counters: the hardware counters of every suite that
                      gives none of its own (default: each suite's
                      source's own); None counts none
    variant           variant(name, value) -> Variant for -v NAME=VALUE
    default_variants  default_variants(run) -> [Variant or (name, value)]
                      when no -v is given
    reference         the variant the others are compared with; the first
                      by default
    matrix            {key: [values]}: every variant in each combination,
                      named base[value,...], with {key} substituted;
                      each is compared with the reference of its own cell
    build             the steps that build a git:REF or cmake:OPTS variant,
                      such as [cmake(targets=["bench"])]
    subst             substitutions every command gets; {root} is the
                      project root
    fixtures          {name: write(path)}: inputs written once per run when a
                      command names {name}
    derive            Derive: values computed from the aggregated results
    reports, cache    directories, relative to the root
    repetitions, min_time, quick_repetitions, threshold
                      run defaults (threshold: a gap is the reference worse
                      by more than this fraction and its own noise)
    max_wall, min_iterations, stable
                      how long a case runs by default (see Suite); a
                      suite's replace them, the command line's both
    timeout, memory   what a run of a program may take before it is killed
                      (see Suite), likewise
    ab_metrics        the metrics `nbench ab` prints beside the primary one
    machine           the machine's name in results (default: NBENCH_MACHINE,
                      else the host's short name); --machine overrides it
    commit_url        where a commit is shown, {commit} for it
                      ("https://git.example/p/commit/{commit}"; default:
                      the origin remote's web page, "" for none)
    fail_metrics      the metrics (keys or patterns) whose regression fails
                      --fail-on regression (default: every one);
                      --fail-metrics overrides it
    renamed           {old key: new key}: a metric renamed; every run is
                      read by the new name (runs record it, so readers
                      without the config read so too)
    """

    def __init__(
        self,
        *,
        name=None,
        suites=(),
        metrics=(),
        variant=None,
        default_variants=None,
        reference=None,
        matrix=None,
        build=None,
        subst=None,
        fixtures=None,
        derive=(),
        counters=DEFAULT,
        reports="build/nbench/reports",
        cache="build/nbench/cache",
        repetitions=2,
        min_time="0.1s",
        quick_repetitions=3,
        max_wall=None,
        min_iterations=None,
        stable=None,
        timeout=None,
        memory=None,
        threshold=0.03,
        ab_metrics=("cycles", "instructions"),
        machine=None,
        root=None,
        renamed=None,
        fail_metrics=None,
        commit_url=None,
    ):
        self.name, self.suites = name, list(suites)
        self.metrics = Metrics(list(metrics) + [m for d in derive for m in d.metrics])
        self.variant, self.default_variants = variant, default_variants
        self.reference, self.matrix = reference, dict(matrix or {})
        self.build = (
            build if isinstance(build, (list, tuple)) else [build] if build else []
        )
        self.subst, self.fixtures = dict(subst or {}), dict(fixtures or {})
        self.derive = list(derive)
        self.reports, self.cache = reports, cache
        self.repetitions, self.min_time = repetitions, min_time
        self.quick_repetitions, self.threshold = quick_repetitions, threshold
        self.max_wall, self.min_iterations = max_wall, min_iterations
        self.stable = stable
        self.timeout, self.memory = timeout, memory
        self.ab_metrics = list(ab_metrics)
        self.machine = machine
        self.path: Path | None = None  # the config file, once loaded
        self.renamed = dict(renamed or {})
        self.fail_metrics = list(fail_metrics or [])
        self.commit_url = commit_url
        self.root = Path(root) if root else None
        self.counters = counters
        for suite in self.suites:
            suite.bind(counters, self.metrics.configured)
        names = [s.name for s in self.suites] + [d.name for d in self.derive]
        duplicate = {n for n in names if names.count(n) > 1}
        if duplicate:
            raise ValueError(f"suite names repeat: {', '.join(duplicate)}")


def find(start=None):
    """The config file in start or a directory above it, up to the
    repository's root."""
    directory = Path(start or Path.cwd()).resolve()
    for candidate in [directory, *directory.parents]:
        for name in NAMES:
            if (candidate / name).is_file():
                return candidate / name
        if (candidate / ".git").exists():
            break
    return None


def load(path=None):
    path = Path(path) if path else find()
    if path is None:
        raise NbenchError(
            "no config: write nbench_conf.py (or "
            "benchmarks/nbench_conf.py) defining `config`, or pass "
            "--config"
        )
    path = path.resolve()
    sys.path.insert(0, str(path.parent))
    # the repository's root too, so the config can import the project's
    # Python modules
    top = subprocess.run(
        ["git", "-C", str(path.parent), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
    )
    if top.returncode == 0 and top.stdout.strip() not in sys.path:
        sys.path.insert(1, top.stdout.strip())
    # no __pycache__ beside the config or the project modules it imports
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("nbench_conf", path)
    if spec is None or spec.loader is None:
        raise NbenchError(f"{path} is not a Python file")
    module = importlib.util.module_from_spec(spec)
    sys.modules["nbench_conf"] = module
    spec.loader.exec_module(module)
    config = getattr(module, "config", None)
    if not isinstance(config, Config):
        raise NbenchError(f"{path} defines no `config = Config(...)`")
    if config.root is None:
        config.root = Path(top.stdout.strip()) if top.returncode == 0 else path.parent
    elif not config.root.is_absolute():
        config.root = (path.parent / config.root).resolve()
    if str(config.root) not in sys.path:
        sys.path.insert(1, str(config.root))
    config.path = path
    config.name = config.name or config.root.name
    return config
