"""nbench: runner and reports for comparing workloads.

    nbench run [-v NAME=VALUE ...]      every suite; a report directory
    nbench ab -v a=... -v b=... -c CASES   interleaved, pinned, one at a time
    nbench list                         the cases each suite would run
    nbench report DIR                   report.md and report.html again
    nbench diff BASE NEW                what changed between two runs
    nbench explore                      explorer.html: every run on one page
    nbench import PATH...               runs of another machine or CI, merged
    nbench export PATH -o FILE          the explorer's packed data (web/fixtures)

The project's nbench_conf.py (or benchmarks/nbench_conf.py) defines what
runs; see the README.
"""

import argparse
import os
import re
import sys
from pathlib import Path

from . import diff, report
from .config import load
from .report import explorer
from .runner import Run


def variant_specs(items):
    specs = []
    for item in items or []:
        name, sep, value = item.partition("=")
        if not sep or not name:
            sys.exit(f"nbench: -v NAME=VALUE, not {item!r}")
        specs.append((name, value))
    return specs


def common(parser, variants=True):
    parser.add_argument("-C", "--config", type=Path,
                        help="the config file (default: nbench_conf.py or "
                             "benchmarks/nbench_conf.py here or above)")
    if variants:
        parser.add_argument(
            "-v", "--variant", action="append", metavar="NAME=VALUE",
            help="a variant: VALUE goes to the config's variant factory; "
                 "git:REF builds a commit, cmake:OPTIONS the tree with "
                 "these options (default: the config's default variants)")
        parser.add_argument("--reference",
                            help="the variant others are compared with")
        parser.add_argument("-s", "--suite",
                            help="regular expression of suites to run")
        parser.add_argument("--cpus", help="CPUs to use, as for taskset")
        parser.add_argument("--min-time",
                            help="minimum time per case (0.1s, 500ms)")
        parser.add_argument("-r", "--repetitions", type=int)
        parser.add_argument("--machine",
                            help="the machine's name in results (default: "
                                 "the config's, NBENCH_MACHINE, the host's)")
        parser.add_argument("--tag", action="append", metavar="KEY=VALUE",
                            help="a dimension of the run, to compare and "
                                 "trend by (governor=performance)")


def tags(items):
    found = {}
    for item in items or []:
        key, sep, value = item.partition("=")
        if not sep or not key:
            sys.exit(f"nbench: --tag KEY=VALUE, not {item!r}")
        found[key] = value
    return found


def latest_of(config):
    link = Path(config.root) / config.reports / "latest"
    return link.resolve() if link.exists() else None


def has_errors(document):
    return bool(document["disagreements"]) or any(
        "error" in result for suite in document["suites"]
        for by_variant in suite["cases"].values()
        for result in by_variant.values())


def command_run(args):
    config = load(args.config)
    baseline = None
    if args.baseline:
        baseline = (latest_of(config) if args.baseline == "latest"
                    else Path(args.baseline))
        if baseline is None:
            print("nbench: no latest report to compare with yet",
                  file=sys.stderr)
    run = Run(config, specs=variant_specs(args.variant), quick=args.quick,
              filter=args.filter, suites=args.suite,
              repetitions=args.repetitions, min_time=args.min_time,
              serial=args.serial, cpus=args.cpus, out=args.out,
              reference=args.reference, threshold=args.threshold,
              machine=args.machine, tags=tags(args.tag))
    document = run.execute()
    run.write(document)
    paths = report.write(run.out, document)
    for path in paths:
        print(path)
    if run.in_reports():
        print(explorer.write_directory(run.out.parent, config.name))
    failed = has_errors(document)
    worse = False
    if baseline is not None:
        found = diff.sort(diff.changes(report.load(baseline), document,
                                       threshold=run.threshold))
        print(f"against {baseline}: {diff.summary_line(found)}")
        print("\n".join(diff.render(found, 60)))
        worse = any(e[7] == "worse" for e in found)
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
    run = Run(config, specs=variant_specs(args.variant), filter=pattern,
              suites=args.suite, repetitions=args.repetitions or 3,
              min_time=args.min_time, serial=True, cpus=args.cpus,
              reference=args.reference, machine=args.machine,
              tags=tags(args.tag),
              out=Path(config.root) / config.cache / "ab" / "last")
    document = run.execute()
    run.write(document)
    metrics = document["metrics"]
    names = document["meta"]["variant_order"]
    for suite in document["suites"]:
        primary = suite["primary"]
        columns = [k for k in [primary] + config.ab_metrics if k]
        for case, by_variant in suite["cases"].items():
            print(f"{suite['name']}/{case}")
            base = by_variant.get(names[0], {}).get(primary)
            for name in names:
                result = by_variant.get(name, {})
                if "error" in result:
                    print(f"  {name:14} error: {result['error']}")
                    continue
                cells = [f"{metrics.get(k, {}).get('label', k)} "
                         f"{diff.fmt(result[k]):>10}"
                         for k in columns if k in result]
                ratio = (f"  x{result[primary] / base:.3f}"
                         if base and primary in result and name != names[0]
                         else "")
                spread = result.get(f"{primary}_spread")
                noise = f"  spread {spread:.1%}" if spread else ""
                print(f"  {name:14} " + "  ".join(cells) + ratio + noise)
    print(f"raw output: {run.out}", file=sys.stderr)
    return 1 if has_errors(document) else 0


def command_list(args):
    config = load(args.config)
    run = Run(config, specs=variant_specs(args.variant), quick=args.quick,
              filter=args.filter, suites=args.suite, cpus=args.cpus,
              reference=args.reference,
              out=Path(config.root) / config.cache / "list")
    run.prepare()
    for plan in run.plan():
        suite = plan.suite
        print(f"{suite.name} ({suite.kind}, {len(plan.cases)} cases, "
              f"primary {suite.primary}): "
              f"{', '.join(v.name for v in plan.variants)}")
        for case in plan.cases:
            missing = [v.name for v in plan.variants
                       if not plan.has(case.name, v)]
            note = f"  not in {', '.join(missing)}" if missing else ""
            placement = ("" if suite.kind == "python" else
                         f" [{suite.placement_of(case, run.host)}]")
            print(f"  {case.name}{placement}{note}")
    for skipped in run.skipped:
        print(f"skipped {skipped['suite']}/{skipped['case']} "
              f"{skipped['variant']}: {skipped['reason']}")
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
    out = explorer.write_directory(directory, project, args.runs)
    if out is None:
        sys.exit(f"nbench: no reports in {directory}")
    print(out)
    return 0


def command_import(args):
    directory, project = reports_of(args)
    made = explorer.import_runs(args.paths, directory)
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
    mapping = diff.parse_mapping(args.pair)
    if not diff.pairs(before, after, mapping):
        sys.exit("nbench: the runs share no variant name; give --pair "
                 "OLD=NEW")
    threshold = (args.threshold if args.threshold is not None else
                 after["meta"].get("threshold", 0.03))
    found = diff.sort(diff.changes(before, after, mapping, threshold))
    print(diff.summary_line(found))
    print("\n".join(diff.render(found, args.limit)))
    if args.fail_on == "regression" and any(e[7] == "worse" for e in found):
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="nbench", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run every suite and write a report")
    common(run)
    run.add_argument("-f", "--filter",
                     help="regular expression of cases (name or suite/name)")
    run.add_argument("--quick", action="store_true",
                     help="the suites' quick cases, the config's quick "
                          "repetitions")
    run.add_argument("--serial", action="store_true",
                     help="one run at a time instead of side by side")
    run.add_argument("--threshold", type=float,
                     help="a gap or a change is worse by more than this "
                          "fraction (default: the config's)")
    run.add_argument("--out", type=Path, help="the report directory")
    run.add_argument("--baseline", metavar="latest|PATH",
                     help="compare with a previous report: latest, or its "
                          "directory or results.json")
    run.add_argument("--fail-on", choices=["never", "error", "regression"],
                     default="never",
                     help="exit 1 when a case fails or variants disagree "
                          "(error), or also when the baseline was better "
                          "(regression)")
    run.set_defaults(handler=command_run)

    ab = sub.add_parser("ab", help="interleaved A/B of chosen cases, one "
                                   "run at a time, printed")
    common(ab)
    ab.add_argument("-c", "--cases", required=True,
                    help="case names (or suite/name), ';' apart")
    ab.set_defaults(handler=command_ab)

    listing = sub.add_parser("list", help="the cases each suite would run")
    common(listing)
    listing.add_argument("-f", "--filter")
    listing.add_argument("--quick", action="store_true")
    listing.set_defaults(handler=command_list)

    again = sub.add_parser("report", help="write report.md and report.html "
                                          "from results.json")
    again.add_argument("dir", type=Path)
    again.add_argument("--threshold", type=float)
    again.set_defaults(handler=command_report)

    explore = sub.add_parser("explore", help="explorer.html: every run of "
                                             "the reports directory")
    common(explore, variants=False)
    explore.add_argument("--dir", type=Path,
                         help="the reports directory (default: the config's)")
    explore.add_argument("--runs", type=int,
                         help="only the last this many runs")
    explore.set_defaults(handler=command_explore)

    merge = sub.add_parser("import", help="copy runs into the reports "
                                          "directory: run directories, "
                                          "results.json files or reports "
                                          "directories")
    common(merge, variants=False)
    merge.add_argument("paths", nargs="+", type=Path)
    merge.add_argument("--dir", type=Path,
                       help="the reports directory (default: the config's)")
    merge.set_defaults(handler=command_import)

    packed = sub.add_parser("export", help="the explorer's packed data of a "
                                           "run or a reports directory")
    packed.add_argument("path", type=Path)
    packed.add_argument("-o", "--out", type=Path, required=True)
    packed.add_argument("--runs", type=int, help="only the last this many")
    packed.set_defaults(handler=command_export)

    compare = sub.add_parser("diff", help="what changed between two runs")
    compare.add_argument("base", type=Path)
    compare.add_argument("new", type=Path)
    compare.add_argument("--pair", action="append", metavar="OLD=NEW",
                         help="compare variant OLD of base with NEW of new")
    compare.add_argument("--threshold", type=float)
    compare.add_argument("--limit", type=int, default=200)
    compare.add_argument("--fail-on", choices=["never", "regression"],
                         default="never")
    compare.set_defaults(handler=command_diff)

    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
