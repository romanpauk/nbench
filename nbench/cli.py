"""nbench: runner and reports for comparing workloads.

    nbench run [-v NAME=VALUE ...]      every suite; a report directory
    nbench ab -v a=... -v b=... -c CASES   interleaved, pinned, one at a time
    nbench list                         the cases each suite would run
    nbench report DIR                   report.md and report.html again
    nbench diff BASE NEW                what changed between two runs
    nbench explore                      explorer.html: every run on one page
    nbench import PATH...               runs of another machine or CI, merged
    nbench history add|prune ...        runs kept between builds (CI): a
                                        history of run files or an archive
    nbench export PATH -o FILE          the explorer's packed data (web/fixtures)
    nbench query WHAT [--json]          runs, changes, gaps, case, trend,
                                        compare, explain: the answers the
                                        agent interface gives
    nbench mcp [--allow-run]            those questions as tools for agents
                                        (Model Context Protocol, stdio);
                                        measuring too when allowed
    nbench jobs [ID]                    the measurements it started

The project's nbench_conf.py (or benchmarks/nbench_conf.py) defines what
runs; see the README.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

from . import history, present, report, store
from .config import load
from .query import Query, QueryError, of_documents
from .report import explorer
from .runner import Run
from .scale import scale
from .store import Store


def variant_specs(items):
    specs = []
    for item in items or []:
        name, sep, value = item.partition("=")
        if not sep or not name:
            sys.exit(f"nbench: -v NAME=VALUE, not {item!r}")
        specs.append((name, value))
    return specs


def common(parser, variants=True):
    parser.add_argument(
        "-C",
        "--config",
        type=Path,
        help="the config file (default: nbench_conf.py or "
        "benchmarks/nbench_conf.py here or above)",
    )
    if variants:
        parser.add_argument(
            "-v",
            "--variant",
            action="append",
            metavar="NAME=VALUE",
            help="a variant: VALUE goes to the config's variant factory; "
            "git:REF builds a commit, cmake:OPTIONS the tree with "
            "these options (default: the config's default variants)",
        )
        parser.add_argument("--reference", help="the variant others are compared with")
        parser.add_argument("-s", "--suite", help="regular expression of suites to run")
        parser.add_argument("--cpus", help="CPUs to use, as for taskset")
        parser.add_argument(
            "--min-time",
            help="minimum time per case (0.1s, 500ms), in place of every suite's",
        )
        parser.add_argument(
            "--max-wall",
            help="the wall time a case runs at most (default: ten times its "
            "minimum time)",
        )
        parser.add_argument(
            "--min-iterations",
            type=int,
            help="a case has run enough after these iterations, whatever its "
            "time: for counts (instructions), which a short run gives",
        )
        parser.add_argument(
            "--stable",
            help="a case has run enough once two spans in a row of a "
            "millisecond agree on its time per iteration within this (2%%)",
        )
        parser.add_argument(
            "--iterations",
            type=int,
            help="the iterations of every case, not calibrated",
        )
        parser.add_argument(
            "--budget",
            help="the wall time of the programs' runs in all (30s), divided "
            "among them: each case's minimum time and wall time; not of "
            "Python suites",
        )
        parser.add_argument(
            "--in-process",
            action="store_true",
            help="the repetitions of a case of a native program in one process",
        )
        parser.add_argument(
            "--timeout",
            help="a run of a program still running after this (10m) is "
            "killed and fails; 0 for none (default: none, a native "
            "program's twenty times its wall time, at least 5m)",
        )
        parser.add_argument(
            "--memory",
            help="the memory a run of a program may use (4G), in a cgroup "
            "of its own (systemd-run --user); one that uses more is killed "
            "and fails",
        )
        parser.add_argument("-r", "--repetitions", type=int)
        parser.add_argument(
            "--machine",
            help="the machine's name in results (default: "
            "the config's, NBENCH_MACHINE, the host's)",
        )
        parser.add_argument(
            "--tag",
            action="append",
            metavar="KEY=VALUE",
            help="a dimension of the run, to compare and "
            "trend by (governor=performance)",
        )


def tags(items):
    found = {}
    for item in items or []:
        key, sep, value = item.partition("=")
        if not sep or not key:
            sys.exit(f"nbench: --tag KEY=VALUE, not {item!r}")
        found[key] = value
    return found


def limits(args):
    """How long a case runs, of the command line: what replaces a suite's."""
    return {
        "max_wall": getattr(args, "max_wall", None),
        "min_iterations": getattr(args, "min_iterations", None),
        "stable": getattr(args, "stable", None),
        "iterations": getattr(args, "iterations", None),
        "in_process": getattr(args, "in_process", None) or None,
        "timeout": getattr(args, "timeout", None),
        "memory": getattr(args, "memory", None),
    }


def latest_of(config):
    link = Path(config.root) / config.reports / "latest"
    return link.resolve() if link.exists() else None


def fail_metrics(args, config=None):
    """The metrics --fail-on regression judges: --fail-metrics, else the
    config's fail_metrics; none: every one."""
    given = getattr(args, "fail_metrics", None)
    if given is not None:
        return [k.strip() for k in given.split(",") if k.strip()]
    return list(getattr(config, "fail_metrics", None) or [])


def baseline_of(path, name, document):
    """(directory, document) of the run a new run is compared with: the run
    of a run directory or file; of a reports directory, history or archive,
    the run named (as queries name runs: branch:main, a commit...), else the
    latest of the new run's machine, else the latest."""
    path = Path(path)
    if (path / "results.json").exists() or (
        path.is_file() and not store.is_archive(path)
    ):
        before = store.load(path)
        if before is None:
            raise QueryError(f"{path} holds no results nbench reads")
        return path, before
    ours = document["meta"].get("id")
    runs = [
        (d, doc) for d, doc in history.runs_of(path) if doc["meta"].get("id") != ours
    ]
    q = of_documents(runs)
    if name:
        index = q.run(name)
    else:
        try:
            index = q.run(f"machine:{document['meta'].get('machine', '')}")
        except QueryError:
            index = q.run("latest")
    return runs[index]


def has_errors(document):
    return bool(document["disagreements"]) or any(
        "error" in result
        for suite in document["suites"]
        for by_variant in suite["cases"].values()
        for result in by_variant.values()
    )


def command_run(args):
    config = load(args.config)
    baseline = None
    if args.baseline == "latest":
        baseline = latest_of(config)
        if baseline is None:
            print("nbench: no latest report to compare with yet", file=sys.stderr)
    elif args.baseline:
        baseline = Path(args.baseline)
        if not baseline.exists():
            sys.exit(f"nbench: no baseline {baseline}")
    run = Run(
        config,
        specs=variant_specs(args.variant),
        quick=args.quick,
        filter=args.filter,
        suites=args.suite,
        repetitions=args.repetitions,
        min_time=args.min_time,
        limits=limits(args),
        budget=getattr(args, "budget", None),
        serial=args.serial,
        cpus=args.cpus,
        out=args.out,
        reference=args.reference,
        threshold=args.threshold,
        machine=args.machine,
        tags=tags(args.tag),
    )
    document = run.execute()
    document = run.write(document)
    paths = report.write(run.out, document)
    for path in paths:
        print(path)
    if run.in_reports():
        print(explorer.write_directory(run.out.parent, config.name))
    failed = has_errors(document)
    worse = False
    if baseline is not None:
        try:
            where, before = baseline_of(baseline, args.baseline_run, document)
            q = of_documents([(where, before), (run.out, document)])
            answer = q.changes(1, 0, limit=60, threshold=run.threshold)
            failing = fail_metrics(args, config)
            judged = (
                q.changes(1, 0, metrics=failing, limit=20, threshold=run.threshold)
                if failing
                else answer
            )
        except QueryError as e:
            sys.exit(f"nbench: {e}")
        meta = before["meta"]
        print(
            f"against {baseline} ({meta.get('date', '')} "
            f"{meta.get('commit', '')} {meta.get('branch', '')} "
            f"{meta.get('machine', '')}): {present.summary(answer)}"
        )
        print("\n".join(present.change_line(x) for x in answer["items"]))
        worse = judged["summary"]["worse"] > 0
        if failing:
            print(
                f"{judged['summary']['worse']} worse of "
                f"{', '.join(failing)}, which --fail-on regression "
                "judges"
            )
    if not (args.filter or args.quick or args.suite or args.out):
        link = Path(config.root) / config.reports / "latest"
        if link.is_symlink() or not link.exists():
            if link.is_symlink():
                link.unlink()
            link.symlink_to(os.path.relpath(run.out, link.parent))
    if args.fail_on == "error" and failed:
        return 1
    if args.fail_on == "regression" and (failed or worse):
        return 1
    return 0


def command_ab(args):
    config = load(args.config)
    cases = [c for c in args.cases.split(";") if c]
    pattern = "^(" + "|".join(re.escape(c) for c in cases) + ")$"
    run = Run(
        config,
        specs=variant_specs(args.variant),
        filter=pattern,
        suites=args.suite,
        repetitions=args.repetitions or 3,
        min_time=args.min_time,
        limits=limits(args),
        budget=getattr(args, "budget", None),
        serial=True,
        cpus=args.cpus,
        reference=args.reference,
        machine=args.machine,
        tags=tags(args.tag),
        out=Path(config.root) / config.cache / "ab" / "last",
    )
    document = run.execute()
    document = run.write(document)
    metrics = document["metrics"]
    names = document["meta"]["variant_order"]
    for suite in document["suites"]:
        primary = suite["primary"]
        columns = [k for k in [primary, *config.ab_metrics] if k]
        for case, by_variant in suite["cases"].items():
            print(f"{suite['name']}/{case}")
            base = by_variant.get(names[0], {}).get(primary)
            scales = {
                k: scale(
                    metrics.get(k, {}).get("unit", ""),
                    [by_variant.get(n, {}).get(k) for n in names],
                )
                for k in columns
            }
            for name in names:
                result = by_variant.get(name, {})
                if "error" in result:
                    print(f"  {name:14} error: {result['error']}")
                    continue
                cells = [
                    f"{metrics.get(k, {}).get('label', k)}"
                    f" {scales[k].quantity(result[k]):>14}"
                    for k in columns
                    if k in result
                ]
                ratio = (
                    f"  x{result[primary] / base:.3f}"
                    if base and primary in result and name != names[0]
                    else ""
                )
                spread = result.get(f"{primary}_spread")
                noise = f"  spread {spread:.1%}" if spread else ""
                print(f"  {name:14} " + "  ".join(cells) + ratio + noise)
    print(f"raw output: {run.out}", file=sys.stderr)
    return 1 if has_errors(document) else 0


def command_list(args):
    config = load(args.config)
    run = Run(
        config,
        specs=variant_specs(args.variant),
        quick=args.quick,
        filter=args.filter,
        suites=args.suite,
        cpus=args.cpus,
        reference=args.reference,
        out=Path(config.root) / config.cache / "list",
    )
    run.prepare()
    for plan in run.plan():
        suite = plan.suite
        print(
            f"{suite.name} ({suite.kind}, {len(plan.cases)} cases, "
            f"primary {suite.primary}): "
            f"{', '.join(v.name for v in plan.variants)}"
        )
        for case in plan.cases:
            missing = [v.name for v in plan.variants if not plan.has(case.name, v)]
            note = f"  not in {', '.join(missing)}" if missing else ""
            passes = suite.passes() if suite.kind != "python" else 1
            placement = (
                ""
                if suite.kind == "python"
                else f" [{suite.placement_of(case, run.host)}"
                f"{f', {passes} passes' if passes > 1 else ''}]"
            )
            print(f"  {case.name}{placement}{note}")
    for skipped in run.skipped:
        print(
            f"skipped {skipped['suite']}/{skipped['case']} "
            f"{skipped['variant']}: {skipped['reason']}"
        )
    return 0


def command_report(args):
    document = report.load(args.dir)
    directory = args.dir if args.dir.is_dir() else args.dir.parent
    for path in report.write(directory, document, args.threshold):
        print(path)
    return 0


def reports_of(args):
    if args.dir:
        return args.dir, ""
    config = load(args.config)
    return Path(config.root) / config.reports, config.name


def command_explore(args):
    directory, project = reports_of(args)
    out = explorer.write_directory(directory, project, args.runs or None, out=args.out)
    if out is None:
        sys.exit(f"nbench: no runs in {directory}")
    print(out)
    return 0


def command_history(args):
    try:
        if args.action == "add":
            added = history.add(args.paths, args.to)
            for document in added:
                print(f"added {history.name_of(document)}")
            print(f"{len(added)} runs added to {args.to}")
        else:
            dropped = history.prune(
                args.to, days=args.days, keep=args.keep or (), runs=args.runs
            )
            for document in dropped:
                print(f"left out {history.name_of(document)}")
            print(f"{len(dropped)} runs left out of {args.to}")
    except history.HistoryError as e:
        sys.exit(f"nbench: {e}")
    return 0


def command_import(args):
    directory, project = reports_of(args)
    made = Store(directory).import_runs(args.paths)
    for path in made:
        print(f"imported {path}")
    print(f"{len(made)} runs imported")
    out = explorer.write_directory(directory, project)
    if out:
        print(out)
    return 0


def command_export(args):
    packed = explorer.export(args.path, args.runs)
    if packed is None:
        sys.exit(f"nbench: no runs in {args.path}")
    args.out.write_text(packed)
    print(f"{args.out}: {len(packed)} bytes")
    return 0


def command_diff(args):
    before, after = report.load(args.base), report.load(args.new)
    mapping = []
    for item in args.pair or []:
        a, sep, b = item.partition("=")
        if not sep:
            sys.exit(f"nbench: --pair OLD=NEW, not {item!r}")
        mapping.append((a, b))
    q = of_documents([(args.base, before), (args.new, after)])
    try:
        answer = q.changes(
            1, 0, limit=args.limit, mapping=mapping, threshold=args.threshold
        )
        failing = fail_metrics(args)
        judged = (
            q.changes(
                1,
                0,
                metrics=failing,
                limit=1,
                mapping=mapping,
                threshold=args.threshold,
            )
            if failing
            else answer
        )
    except QueryError as e:
        sys.exit(f"nbench: {e}")
    print(present.summary(answer))
    print("\n".join(present.change_line(x) for x in answer["items"]))
    if failing:
        print(f"{judged['summary']['worse']} worse of {', '.join(failing)}")
    if args.fail_on == "regression" and judged["summary"]["worse"]:
        return 1
    return 0


QUESTIONS = ["runs", "changes", "gaps", "case", "trend", "compare", "explain"]


def command_query(args):
    directory, _ = reports_of(args)
    q = Query.open(directory)
    a = args
    asked = {
        "runs": lambda: q.runs(a.machine, a.branch, a.last or a.limit, not a.no_quick),
        "changes": lambda: q.changes(
            a.run or "latest",
            a.against or "previous",
            a.suite,
            a.verdict,
            metrics=a.metrics,
            limit=a.limit,
            offset=a.offset,
        ),
        "gaps": lambda: q.gaps(
            a.run or "latest", a.suite, a.min_ratio, a.limit, a.offset
        ),
        "case": lambda: q.case(need(a, "suite"), need(a, "case"), a.run),
        "trend": lambda: q.trend(
            need(a, "suite"),
            need(a, "case"),
            a.metric,
            a.variant,
            a.last,
            a.machine,
            a.branch,
            a.quick,
        ),
        "compare": lambda: q.compare(
            need(a, "suite"),
            a.metric,
            a.dim,
            a.base,
            None if a.held is None else [x for x in a.held.split(",") if x],
            a.mode,
            a.machine,
            a.branch,
            a.last,
            a.limit,
            a.offset,
            a.quick,
        ),
        "explain": lambda: q.explain(
            need(a, "suite"),
            need(a, "case"),
            a.run,
            a.against or "previous",
            a.variant,
            a.metric,
        ),
    }
    try:
        answer = asked[args.what]()
    except QueryError as e:
        if args.json:
            print(json.dumps({"error": str(e)}))
            return 2
        sys.exit(f"nbench: {e}")
    if args.json:
        print(json.dumps(answer, indent=1, ensure_ascii=False))
    else:
        print("\n".join(present.TEXT[args.what](answer)))
    return 0


def command_mcp(args):
    from . import mcp
    from .jobs import Jobs

    if not args.allow_run:
        directory, _ = reports_of(args)
        return mcp.serve(directory)
    config = load(args.config)
    jobs = Jobs(config)
    if args.dir and args.dir.resolve() != jobs.reports.resolve():
        sys.exit(
            f"nbench: with --allow-run the reports directory is the "
            f"config's, {jobs.reports}"
        )
    return mcp.serve(jobs.reports, jobs=jobs)


def command_jobs(args):
    from .jobs import JobError, Jobs

    jobs = Jobs(load(args.config))
    try:
        if args.cancel:
            jobs.cancel(args.cancel)
        if args.id or args.cancel:
            answer = jobs.answer(args.id or args.cancel)
            print(
                json.dumps(answer, indent=1)
                if args.json
                else "\n".join(
                    [
                        f"{answer['id']} {answer['kind']} "
                        f"{answer['state']}"
                        + (f" run {answer['run']}" if answer["run"] else "")
                    ]
                    + answer["log"]
                )
            )
            return 0
    except JobError as e:
        sys.exit(f"nbench: {e}")
    for job in jobs.jobs()["jobs"]:
        print(
            f"{job['id']}  {job['kind']:3}  {job['state']:9}  "
            f"{job['started']}  {job['run'] or ''}"
        )
    return 0


def need(args, name):
    value = getattr(args, name)
    if not value:
        sys.exit(f"nbench: query {args.what} needs --{name}")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="nbench",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run every suite and write a report")
    common(run)
    run.add_argument(
        "-f", "--filter", help="regular expression of cases (name or suite/name)"
    )
    run.add_argument(
        "--quick",
        action="store_true",
        help="the suites' quick cases, the config's quick repetitions",
    )
    run.add_argument(
        "--serial",
        action="store_true",
        help="one run at a time instead of side by side",
    )
    run.add_argument(
        "--threshold",
        type=float,
        help="a gap or a change is worse by more than this "
        "fraction (default: the config's)",
    )
    run.add_argument("--out", type=Path, help="the report directory")
    run.add_argument(
        "--baseline",
        metavar="latest|PATH",
        help="compare with a previous run: latest, a run's "
        "directory or results.json, or a run of a "
        "reports directory, history or archive (see "
        "--baseline-run)",
    )
    run.add_argument(
        "--baseline-run",
        metavar="RUN",
        help="the run of a --baseline with many, as queries "
        "name runs: branch:main, a commit, an id "
        "(default: the latest of this machine, else the "
        "latest)",
    )
    run.add_argument(
        "--fail-metrics",
        metavar="KEY,...",
        help="the metrics (keys or patterns, phase/*) whose "
        "regression fails --fail-on regression (default: "
        "the config's fail_metrics, else every one)",
    )
    run.add_argument(
        "--fail-on",
        choices=["never", "error", "regression"],
        default="never",
        help="exit 1 when a case fails or variants disagree "
        "(error), or also when the baseline was better "
        "(regression)",
    )
    run.set_defaults(handler=command_run)

    ab = sub.add_parser(
        "ab", help="interleaved A/B of chosen cases, one run at a time, printed"
    )
    common(ab)
    ab.add_argument(
        "-c", "--cases", required=True, help="case names (or suite/name), ';' apart"
    )
    ab.set_defaults(handler=command_ab)

    listing = sub.add_parser("list", help="the cases each suite would run")
    common(listing)
    listing.add_argument("-f", "--filter")
    listing.add_argument("--quick", action="store_true")
    listing.set_defaults(handler=command_list)

    again = sub.add_parser(
        "report", help="write report.md and report.html from results.json"
    )
    again.add_argument("dir", type=Path)
    again.add_argument("--threshold", type=float)
    again.set_defaults(handler=command_report)

    explore = sub.add_parser(
        "explore", help="explorer.html: every run of the reports directory"
    )
    common(explore, variants=False)
    explore.add_argument(
        "--dir",
        type=Path,
        help="the reports directory, a history or an "
        "archive (default: the config's reports)",
    )
    explore.add_argument(
        "--runs",
        type=int,
        default=explorer.WINDOW,
        help=f"only the last this many runs (default: {explorer.WINDOW}; 0: every one)",
    )
    explore.add_argument(
        "-o",
        "--out",
        type=Path,
        help="the page (default: explorer.html in the reports directory or history)",
    )
    explore.set_defaults(handler=command_explore)

    merge = sub.add_parser(
        "import",
        help="copy runs into the reports "
        "directory: run directories, "
        "results.json files or reports "
        "directories",
    )
    common(merge, variants=False)
    merge.add_argument("paths", nargs="+", type=Path)
    merge.add_argument(
        "--dir", type=Path, help="the reports directory (default: the config's)"
    )
    merge.set_defaults(handler=command_import)

    kept = sub.add_parser(
        "history",
        help="runs kept between builds (CI): a history "
        "directory of run files, or an archive "
        "(.tar.zst)",
        description="add: the runs of run directories, results.json or run "
        "files, reports directories, histories or archives, "
        "into a history or archive (made when there is none); "
        "a run there already (by its id) is kept once. prune: "
        "leaves out runs older than --days (but those of --keep "
        "branches), then the oldest beyond --runs.",
    )
    actions = kept.add_subparsers(dest="action", required=True)
    adding = actions.add_parser("add", help="add runs")
    adding.add_argument("paths", nargs="+", type=Path)
    adding.add_argument(
        "--to", type=Path, required=True, help="the history (a directory) or archive"
    )
    pruning = actions.add_parser("prune", help="leave old runs out")
    pruning.add_argument("to", type=Path, help="the history or archive")
    pruning.add_argument("--days", type=float)
    pruning.add_argument(
        "--keep",
        action="append",
        metavar="BRANCH",
        help="a branch whose runs --days keeps",
    )
    pruning.add_argument("--runs", type=int, help="at most this many runs")
    kept.set_defaults(handler=command_history)

    packed = sub.add_parser(
        "export", help="the explorer's packed data of a run or a reports directory"
    )
    packed.add_argument("path", type=Path)
    packed.add_argument("-o", "--out", type=Path, required=True)
    packed.add_argument("--runs", type=int, help="only the last this many")
    packed.set_defaults(handler=command_export)

    compare = sub.add_parser("diff", help="what changed between two runs")
    compare.add_argument("base", type=Path)
    compare.add_argument("new", type=Path)
    compare.add_argument(
        "--pair",
        action="append",
        metavar="OLD=NEW",
        help="compare variant OLD of base with NEW of new",
    )
    compare.add_argument("--threshold", type=float)
    compare.add_argument("--limit", type=int, default=200)
    compare.add_argument(
        "--fail-metrics",
        metavar="KEY,...",
        help="the metrics whose regression fails (default: every one)",
    )
    compare.add_argument("--fail-on", choices=["never", "regression"], default="never")
    compare.set_defaults(handler=command_diff)

    query = sub.add_parser(
        "query",
        help="answers from the reports directory: " + ", ".join(QUESTIONS),
        description="Answers from the runs of the reports directory, as "
        "text or --json (the records the agent interface "
        "gives). A run is latest, latest-full, previous, -N, "
        "an id or commit prefix, or branch:NAME / machine:NAME.",
    )
    common(query, variants=False)
    query.add_argument("what", choices=QUESTIONS)
    query.add_argument(
        "--dir", type=Path, help="the reports directory (default: the config's)"
    )
    query.add_argument("--json", action="store_true")
    query.add_argument("-r", "--run", help="the run (default: latest)")
    query.add_argument(
        "-a", "--against", help="the run compared with (default: previous)"
    )
    query.add_argument("-s", "--suite")
    query.add_argument("-c", "--case")
    query.add_argument("-m", "--metric", help="(default: the suite's primary)")
    query.add_argument("--variant", help="(default: the reference)")
    query.add_argument("--verdict", choices=["worse", "better", "changed"])
    query.add_argument(
        "--metrics",
        metavar="KEY,...",
        help="changes: only these metrics (keys or patterns, phase/*)",
    )
    query.add_argument("--min-ratio", type=float)
    query.add_argument("--dim", help="compare: the dimension")
    query.add_argument("--base", help="compare: its baseline value")
    query.add_argument(
        "--held", help="compare: dimensions held equal, ',' apart ('' for none)"
    )
    query.add_argument("--mode", choices=["base", "norm"], default="base")
    query.add_argument("--machine")
    query.add_argument("--branch")
    query.add_argument("--last", type=int, help="only the last N runs")
    query.add_argument(
        "--quick", action="store_true", help="trend, compare: quick runs too"
    )
    query.add_argument("--no-quick", action="store_true", help="runs: full runs only")
    query.add_argument("--limit", type=int, default=50)
    query.add_argument("--offset", type=int, default=0)
    query.set_defaults(handler=command_query)

    agents = sub.add_parser(
        "mcp",
        help="the questions of nbench query as tools for agents: a "
        "Model Context Protocol server on stdin and stdout",
        description="A Model Context Protocol server (stdio) answering from "
        "the reports directory: claude mcp add nbench -- nbench "
        "mcp. Read-only.",
    )
    common(agents, variants=False)
    agents.add_argument(
        "--dir", type=Path, help="the reports directory (default: the config's)"
    )
    agents.add_argument(
        "--allow-run",
        action="store_true",
        help="tools that measure too: start_run, start_ab "
        "(they build and run the project's code)",
    )
    agents.set_defaults(handler=command_mcp)

    started = sub.add_parser(
        "jobs", help="the measurements nbench mcp --allow-run started"
    )
    common(started, variants=False)
    started.add_argument("id", nargs="?", help="a job: its state and log")
    started.add_argument("--cancel", metavar="ID", help="stop a job")
    started.add_argument("--json", action="store_true")
    started.set_defaults(handler=command_jobs)

    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
