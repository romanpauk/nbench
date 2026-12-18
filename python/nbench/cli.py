#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""nbench: runner and reports for comparing workloads.

    nbench run [-v NAME=VALUE ...]      every suite; a report directory
    nbench ab -v a=... -v b=... -c CASES   interleaved, pinned, one at a time
    nbench list [--json]                the cases each suite would run
    nbench report DIR                   report.md and report.html again
    nbench diff BASE NEW                what changed between two runs
    nbench explore                      explorer.html: every run on one page
    nbench import PATH...               runs of another machine or CI, merged
    nbench history add|prune ...        runs kept between builds (CI): a
                                        history of run files or an archive
    nbench export PATH -o FILE          the explorer's packed data (explorer/fixtures)
    nbench query WHAT [--json]          runs, changes, gaps, case, trend,
                                        compare, explain: the answers the
                                        agent interface gives
    nbench mcp [--allow-run]            those questions as tools for agents
                                        (Model Context Protocol, stdio);
                                        measuring too when allowed
    nbench jobs [ID]                    the measurements it started

The project's nbench_conf.py (or benchmarks/nbench_conf.py) defines what
runs; see docs/configuration.md and docs/running.md.
"""

import argparse
import dataclasses
import json
import os
import re
import sys
from pathlib import Path

from . import baselines, history, present, report, store
from .baselines import Baselines
from .config import load
from .errors import NbenchError
from .meta import relation
from .model import Run as Recorded
from .model import covers
from .query import Query, QueryError, of_documents
from .report import explorer
from .runner import Run, keys_of
from .scale import scale
from .settings import LIMITS, Settings
from .store import Store
from .suites import seconds


def variant_specs(items):
    specs = []
    for item in items or []:
        name, sep, value = item.partition("=")
        if not sep or not name:
            raise NbenchError(f"-v NAME=VALUE, not {item!r}")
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
            "millisecond agree on its time per iteration within this (2%%, "
            "0.1%%); nothing with --iterations",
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


def by_name(parser):
    """The options of cases asked for by name, of nbench run and list."""
    parser.add_argument(
        "--case",
        dest="names",
        action="append",
        metavar="NAME",
        help="the case of this name, or suite/name, exactly; repeatable; an "
        "unknown name is an error (not with -f)",
    )
    parser.add_argument(
        "--case-stdin",
        dest="names_stdin",
        action="store_true",
        help="the cases named on standard input, one a line, as --case",
    )


def tags(items):
    found = {}
    for item in items or []:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise NbenchError(f"--tag KEY=VALUE, not {item!r}")
        found[key] = value
    return found


def names_of(args):
    """The cases asked for by name: those of --case, then those of standard
    input with --case-stdin, one a line (a \\r before its end left out,
    empty lines too); None when none is asked for by name."""
    given, stdin = getattr(args, "names", None), getattr(args, "names_stdin", False)
    if given is None and not stdin:
        return None
    if getattr(args, "filter", None):
        raise NbenchError("-f, or --case and --case-stdin: not both")
    names = list(given or [])
    if stdin:
        names += [n.removesuffix("\r") for n in sys.stdin.read().split("\n")]
    names = [n for n in names if n]
    if not names:
        raise NbenchError("--case-stdin: no case named on standard input")
    return names


def run_of(args, config, repetitions=None, **fixed):
    """The run of nbench run, ab or list: the options they share (common)
    and their own, `fixed` in place of what the command decides itself."""
    given = vars(args)
    settings = Settings.of(
        config,
        quick=given.get("quick", False),
        repetitions=repetitions or args.repetitions,
        limits={k: given.get(k) for k in LIMITS},
        budget=seconds(args.budget) if args.budget else None,
        calibrate=given.get("calibrate", False),
    )
    options = {
        "specs": variant_specs(args.variant),
        "filter": given.get("filter"),
        "names": names_of(args),
        "suites": args.suite,
        "serial": given.get("serial", False),
        "cpus": args.cpus,
        "out": given.get("out"),
        "reference": args.reference,
        "threshold": given.get("threshold"),
        "machine": args.machine,
        "tags": tags(args.tag),
    }
    return Run(config, settings, **{**options, **fixed})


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


def baseline_line(before, after, root):
    """A run compared with: its id, quick or full, its commit and how that
    commit stands to the run's (meta.relation)."""
    meta, mine = before["meta"], after["meta"]
    kind = "quick" if meta.get("quick") else "full"
    commit = meta.get("commit", "")
    how = relation(root, commit, mine.get("commit", "")) if root else ""
    where = (
        f"of {commit}{'+' if meta.get('dirty') else ''}"
        + (f", {how} ({mine.get('commit', '')})" if how else "")
        if commit
        else "of no known commit"
    )
    return f"run {meta.get('id', '')}, a {kind} run {where}"


def baselines_lines(chosen, after, root):
    """What a run was compared with (baselines.Baselines): the run given,
    and whether it was asked for all that the run was (model.covers); or
    of each case its own: the one run, the runs and how many cases each,
    or that no earlier run holds any; then the runs of failed gates passed
    over, each on a line of its own."""
    ids = chosen.ids()
    cases: dict[str, set[tuple[str, str]]] = {}
    for (suite, case, _), (ident, _) in chosen.chosen.items():
        cases.setdefault(ident, set()).add((suite, case))
    if chosen.named:
        before = chosen.runs[0][1]
        said = covers(Recorded(0, None, before), Recorded(1, None, after))
        scope = (
            ""
            if said
            else ", asked for less than this run (its suites, cases or variants)"
            if said is False
            else ", recorded before runs kept what they were asked for"
        )
        lines = [f"the baseline: {baseline_line(before, after, root)}{scope}"]
    elif not ids:
        lines = ["the baselines: none, no earlier run holds a case of this run"]
    elif len(ids) == 1:
        lines = [f"the baseline: {baseline_line(chosen.document(ids[0]), after, root)}"]
    else:
        lines = [
            f"the baselines: of each case the latest run that holds it, "
            f"{len(ids)} runs:"
        ] + [
            f"  {baseline_line(chosen.document(i), after, root)}: "
            f"{len(cases[i])} {'case' if len(cases[i]) == 1 else 'cases'}"
            for i in ids
        ]
    return lines + [f"skipped {ident}: its gate failed" for ident in chosen.skipped]


def pairing_of(h, after, chosen, parents):
    """Of each case of run `after` in h, the entry of its baseline under
    each of its variants (analysis.Pairing); a sub-case (parents: {suite:
    {sub-case: case}}) is compared in its case's."""
    runs = {r.id: r.index for r in h.runs}

    def pairing(s, c):
        name = s.cases[c]
        case = parents.get(s.name, {}).get(name, name)
        found = []
        for a in h.by_run[after]:
            got = chosen.chosen.get((s.name, case, h.label(a)))
            b = None if got is None else h.entry_in(runs[got[0]], got[1])
            if b is not None:
                found.append((b, a))
        return found

    return pairing


def compared(ask, threshold, failing, judge, calibrated=(), limit=60):
    """What changed, as lines (ask: Query.changes of two runs, or
    Query.changes_by of a run and its baselines, given limit, threshold
    and metrics): the changes of the judged metrics first, every one, each
    with the noise it moved past; the cases and suites not compared (new,
    gone, of other iterations); then the `limit` largest changes of every
    metric (all of them when every metric is judged). Returns (lines, how
    many judged worse, how many gone)."""
    answer = ask(limit=limit, threshold=threshold)
    lines = []
    worse = answer["summary"]["worse"]
    if failing or judge:
        judged = ask(
            metrics=failing or None,
            limit=answer["total"] + 1,
            threshold=threshold,
        )
        worse = judged["summary"]["worse"]
        lines += present.judged(judged, failing)
    reasons = {(c["suite"], c["case"], c["variant"]): c["reason"] for c in calibrated}
    lines += present.uncompared(answer["uncompared"], reasons)
    if judge and not failing:
        return lines, worse, gone_of(answer)
    if failing:
        total = answer["total"]
        lines.append(
            f"every metric, all {total} changes:"
            if total <= limit
            else f"every metric, the {limit} largest of {total} changes:"
        )
    lines += [present.change_line(x) for x in answer["items"]]
    return lines, worse, gone_of(answer)


def gone_of(answer):
    return sum(1 for x in answer["uncompared"] if x["kind"] == "gone")


def has_errors(document):
    return bool(document["disagreements"]) or any(
        "error" in result
        for suite in document["suites"]
        for by_variant in suite["cases"].values()
        for result in by_variant.values()
    )


@dataclasses.dataclass
class Measured:
    """How nbench run or ab ended: its exit status, and the run."""

    status: int
    run: Run


def command_run(args):
    return measure_run(args).status


def measure_run(args):
    config = load(args.config)
    given = None
    if args.baseline == "latest":
        given = latest_of(config)
        if given is None:
            print("nbench: no latest report to compare with yet", file=sys.stderr)
    elif args.baseline == "previous":
        # of the reports, each case's latest run that holds it
        given = Path(config.root) / config.reports
    elif args.baseline:
        given = Path(args.baseline)
        if not given.exists():
            raise NbenchError(f"no baseline {given}")
    run = run_of(args, config)
    if args.baseline and given is None:
        # no latest run yet: each case is compared with nothing, and says so
        run.choose = lambda _plans: Baselines([], {}, False)
    if given is not None:
        where = given

        # chosen once the run planned its cases, before they run: they run
        # their baselines' iterations
        def choose(plans):
            if not where.exists():
                return Baselines([], {}, False)
            return baselines.choose(
                where, args.baseline_run, run.own_meta(), keys_of(plans)
            )

        run.choose = choose
    document = run.execute()
    document = run.write(document)
    failed = has_errors(document)
    worse = gone = 0
    lines = []
    ask = None
    chosen = run.baselines
    if chosen is not None:
        found = [*chosen.runs, (run.out, document)]
        q = of_documents(found)
        after = len(found) - 1
        whole = next(
            (r.index for r in q.h.runs if chosen.gone and r.id == chosen.gone), None
        )
        pairing = pairing_of(q.h, after, chosen, run.parents)

        def ask(**asked):
            return q.changes_by(after, pairing, whole, **asked)

        failing = fail_metrics(args, config)
        summary = present.summary(ask(limit=0, threshold=run.threshold))
        ids = chosen.ids()
        meta = chosen.document(ids[0])["meta"] if len(ids) == 1 else None
        about = (
            f" ({meta.get('date', '')} {meta.get('commit', '')} "
            f"{meta.get('branch', '')} {meta.get('machine', '')})"
            if meta
            else ""
        )
        lines.append(f"against {given}{about}: {summary}")
        lines += baselines_lines(chosen, document, config.root)
        found_lines, worse, gone = compared(
            ask,
            run.threshold,
            failing,
            args.fail_on == "regression",
            calibrated=document.get("calibrated", ()),
        )
        lines += found_lines
        if failing:
            lines.append(
                f"{worse} worse of "
                f"{', '.join(failing)}, which --fail-on regression "
                "judges"
            )
        if gone and args.fail_gone:
            lines.append(f"{gone} gone, which --fail-gone fails")
    status = 0
    if args.fail_on == "error" and failed:
        status = 1
    if args.fail_on == "regression" and (failed or worse or (gone and args.fail_gone)):
        status = 1
    if args.fail_on != "never":
        # what the gate decided: the run of a failed one is never the run
        # another is compared with, unless named (model.previous_of)
        document["meta"]["gate"] = {
            "fail_on": args.fail_on,
            "failed": bool(status),
            "against": chosen.ids() if chosen is not None else [],
        }
        document = store.save(run.out / "results.json", document)
    paths = report.write(run.out, document)
    # with --json, standard output holds the lines of each case alone
    text = sys.stderr if getattr(args, "json", False) else sys.stdout
    for path in paths:
        print(path, file=text)
    if run.in_reports():
        print(explorer.write_directory(run.out.parent, config.name), file=text)
    if lines:
        print("\n".join(lines), file=text)
    if status:
        print(
            f"nbench: the gate failed: run {document['meta'].get('id', '')} is "
            "not a baseline unless named (--baseline-run, or its directory)",
            file=text,
        )
    if getattr(args, "json", False):
        judged = []
        if ask is not None and args.fail_on == "regression":
            judged = judged_worse(ask, run.threshold, fail_metrics(args, config))
        found = list(outcomes(run, document, judged))
        ends = [x for x in found if "end" in x]
        for line in [*found, summary_line(run, document, ends, status, gone)]:
            print(json.dumps(line, ensure_ascii=False, separators=(",", ":")))
    named = args.filter or args.names or args.names_stdin
    if not (named or args.quick or args.suite or args.out or status):
        link = Path(config.root) / config.reports / "latest"
        if link.is_symlink() or not link.exists():
            if link.is_symlink():
                link.unlink()
            link.symlink_to(os.path.relpath(run.out, link.parent))
    return Measured(status, run)


def judged_worse(ask, threshold, failing):
    """The changes that fail a gate of regressions (ask, as compared asks):
    of the judged metrics (failing; none: every one), worse past their
    noise."""
    total = ask(limit=0, threshold=threshold)["total"]
    found = ask(
        verdict="worse",
        metrics=failing or None,
        limit=total + 1,
        threshold=threshold,
    )
    # a case that newly failed is the run's error, not a change
    return [x for x in found["items"] if x["metric"] != "error"]


def shown(value):
    """A value as a line says it: a whole float as an integer."""
    return str(int(value) if isinstance(value, float) and value.is_integer() else value)


def place_of(plan, case, variant):
    """Where a case is registered, as the variant of that name listed it:
    {"file": FILE, "line": N}, or {} when it gave none."""
    found = next((v for v in plan.variants if v.name == variant), None)
    own = plan.case_of(case, found) if found is not None else None
    if own is None or own.file is None:
        return {}
    return {"file": own.file, "line": own.line}


def outcomes(run, document, judged):
    """The lines of nbench run --json of each case the run planned, in
    order: a line of each failure of it (an error of a variant, variants
    that disagree, and of judged, the changes that fail a gate of
    regressions, each of a judged metric), at the case's place under that
    variant; then its end, passed or failed. A case's sub-cases are its
    own."""
    suites = {s["name"]: s for s in document["suites"]}
    for plan in run.plans:
        suite = plan.suite
        table = suites.get(suite.name, {}).get("cases", {})
        subs: dict[str, list[str]] = {}
        for sub, parent in run.parents.get(suite.name, {}).items():
            subs.setdefault(parent, []).append(sub)
        for case in plan.cases:
            name = f"{suite.name}/{case.name}"
            names = [case.name, *subs.get(case.name, ())]
            failures = []
            for each in names:
                for variant, result in table.get(each, {}).items():
                    if "error" in result:
                        failures.append(
                            {
                                "failure": name,
                                "variant": variant,
                                "text": f"{suite.name}/{each} [{variant}] "
                                f"error: {result['error']}",
                                **place_of(plan, case.name, variant),
                            }
                        )
            for d in document["disagreements"]:
                if d["suite"] == suite.name and d["case"] in names:
                    seen = "; ".join(
                        f"{v}: {', '.join(map(shown, xs))}"
                        for v, xs in d["values"].items()
                    )
                    failures.append(
                        {
                            "failure": name,
                            "text": f"{suite.name}/{d['case']} {d['key']}: "
                            f"the variants disagree ({seen})",
                            **place_of(plan, case.name, run.reference),
                        }
                    )
            for x in judged:
                if x["suite"] == suite.name and x["case"] in names:
                    # the line of the change, without its verdict
                    text = present.change_line(x, noise=True).split(None, 1)[1]
                    failures.append(
                        {
                            "failure": name,
                            "variant": x["variant"],
                            "text": text,
                            **{
                                k: x[k]
                                for k in ("metric", "was", "now", "change", "noise")
                            },
                            **place_of(plan, case.name, x["variant"]),
                        }
                    )
            yield from failures
            end = {
                "end": name,
                "suite": suite.name,
                "case": case.name,
                "outcome": "failed" if failures else "passed",
            }
            if run.baselines is not None:
                # the runs its variants were compared with; none: compared
                # with nothing, as a case new since
                against = {
                    run.baselines.chosen[k][0]
                    for k in [(suite.name, case.name, v.name) for v in plan.variants]
                    if k in run.baselines.chosen
                }
                ids = [i for i in run.baselines.ids() if i in against]
                end |= {"compared": bool(ids), "against": ids}
            yield end


def summary_line(run, document, ends, status, gone):
    """The last line of nbench run --json: the run and its directory, the
    run it was compared with, how many cases passed and failed (ends: the
    end lines), how many of the baseline are gone, the exit status."""
    line = {"run": document["meta"].get("id", ""), "out": str(run.out.resolve())}
    if run.baselines is not None:
        line["against"] = run.baselines.ids()
    failed = sum(1 for x in ends if x["outcome"] == "failed")
    return {
        **line,
        "cases": len(ends),
        "passed": len(ends) - failed,
        "failed": failed,
        "gone": gone,
        "status": status,
    }


def command_ab(args):
    return measure_ab(args).status


def measure_ab(args):
    config = load(args.config)
    cases = [c for c in args.cases.split(";") if c]
    pattern = "^(" + "|".join(re.escape(c) for c in cases) + ")$"
    run = run_of(
        args,
        config,
        repetitions=args.repetitions or 3,
        filter=pattern,
        serial=True,
        out=Path(config.root) / config.cache / "ab" / "last",
        # a case calibrates under each variant: ab compares times
        keep_iterations=False,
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
    return Measured(1 if has_errors(document) else 0, run)


# what a job (jobs.py) measures with, by its kind
MEASURES = {"run": measure_run, "ab": measure_ab}


def listing(run, plans):
    """The lines of nbench list --json: one of each case under each variant
    that lists it, in the order of the text: its suite, its name, the name
    --case takes, the variant, the program it runs and where it is
    registered, where the suite gives them; then one of each case, suite or
    variant skipped, and why."""
    for plan in plans:
        suite = plan.suite
        for case in plan.cases:
            for variant in plan.variants:
                own = plan.case_of(case.name, variant)
                if own is None:
                    continue
                line = {
                    "suite": suite.name,
                    "case": case.name,
                    "name": f"{suite.name}/{case.name}",
                    "variant": variant.name,
                }
                program = suite.program_of(run, variant)
                if program:
                    line["program"] = program
                if own.file is not None:
                    line["file"], line["line"] = own.file, own.line
                yield line
    for skipped in run.skipped:
        yield {"skipped": skipped}


def command_list(args):
    config = load(args.config)
    run = run_of(args, config, out=Path(config.root) / config.cache / "list")
    run.prepare()
    plans = run.plan()
    if args.json:
        for line in listing(run, plans):
            print(json.dumps(line, ensure_ascii=False, separators=(",", ":")))
        return 0
    for plan in plans:
        suite = plan.suite
        print(
            f"{suite.name} ({suite.kind}, {len(plan.cases)} cases, "
            f"primary {suite.primary}): "
            f"{', '.join(v.name for v in plan.variants)}"
        )
        for case in plan.cases:
            missing = [v.name for v in plan.variants if not plan.has(case.name, v)]
            note = f"  not in {', '.join(missing)}" if missing else ""
            passes = suite.passes() if suite.scheduled else 1
            placement = (
                f" [{suite.placement_of(case, run.host)}"
                f"{f', {passes} passes' if passes > 1 else ''}]"
                if suite.scheduled
                else ""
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
        raise NbenchError(f"no runs in {directory}")
    print(out)
    return 0


def command_history(args):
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
        raise NbenchError(f"no runs in {args.path}")
    args.out.write_text(packed)
    print(f"{args.out}: {len(packed)} bytes")
    return 0


def command_diff(args):
    before, after = report.load(args.base), report.load(args.new)
    mapping = []
    for item in args.pair or []:
        a, sep, b = item.partition("=")
        if not sep:
            raise NbenchError(f"--pair OLD=NEW, not {item!r}")
        mapping.append((a, b))
    q = of_documents([(args.base, before), (args.new, after)])
    answer = q.changes(
        1, 0, limit=args.limit, mapping=mapping, threshold=args.threshold
    )
    failing = fail_metrics(args)
    print(present.summary(answer))
    lines, worse, gone = compared(
        lambda **asked: q.changes(1, 0, mapping=mapping, **asked),
        args.threshold,
        failing,
        args.fail_on == "regression",
        calibrated=after.get("calibrated", ()),
        limit=args.limit,
    )
    print("\n".join(lines))
    if failing:
        print(f"{worse} worse of {', '.join(failing)}")
    if args.fail_on == "regression" and (worse or (gone and args.fail_gone)):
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
        if args.what == "changes":
            judging(q, answer, args)
    except QueryError as e:
        if args.json:
            print(json.dumps({"error": str(e)}))
            return 2
        raise
    if args.json:
        print(json.dumps(answer, indent=1, ensure_ascii=False))
    else:
        print("\n".join(present.TEXT[args.what](answer)))
    return 0


def judging(q, answer, args):
    """Adds to a changes answer what a gate judges of it, every change of
    the config's fail_metrics (when the answer is not of chosen metrics
    already), and how the earlier run's commit stands to the later's in
    the config's repository; with the config: --config, else the one
    found from here (with --dir too), else none."""
    try:
        config = load(args.config)
    except NbenchError:
        return
    runs = answer["runs"]
    found = relation(
        config.root, runs[answer["against"]]["commit"], runs[answer["run"]]["commit"]
    )
    if found:
        answer["relation"] = found
    if config.fail_metrics and not args.metrics:
        judged = q.changes(
            answer["run"],
            answer["against"],
            args.suite,
            metrics=config.fail_metrics,
            limit=answer["total"] + 1,
        )
        answer["judged"] = {
            "metrics": list(config.fail_metrics),
            "summary": judged["summary"],
            "total": judged["total"],
            "items": judged["items"],
        }


def command_mcp(args):
    from . import mcp
    from .jobs import Jobs

    if not args.allow_run:
        directory, _ = reports_of(args)
        return mcp.serve(directory)
    config = load(args.config)
    jobs = Jobs(config)
    if args.dir and args.dir.resolve() != jobs.reports.resolve():
        raise NbenchError(
            f"with --allow-run the reports directory is the config's, {jobs.reports}"
        )
    return mcp.serve(jobs.reports, jobs=jobs)


def command_jobs(args):
    from .jobs import Jobs

    jobs = Jobs(load(args.config))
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
    for job in jobs.jobs()["jobs"]:
        print(
            f"{job['id']}  {job['kind']:3}  {job['state']:9}  "
            f"{job['started']}  {job['run'] or ''}"
        )
    return 0


def need(args, name):
    value = getattr(args, name)
    if not value:
        raise NbenchError(f"query {args.what} needs --{name}")
    return value


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return args.handler(args)
    except NbenchError as error:
        return failed(error)


def failed(error):
    """An error as the command line says it; the exit status."""
    print(f"nbench: {error}", file=sys.stderr)
    return 1


def parser():
    """The command line: each command's arguments, and its handler."""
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
    by_name(run)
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
        metavar="previous|latest|PATH",
        help="compare with earlier runs: previous (of the reports, each "
        "case's latest run on this machine that holds it, not a failed "
        "gate's), latest, a run's directory or results.json, or the runs of a "
        "reports directory, history or archive, each case's latest as "
        "previous takes it (or one, --baseline-run)",
    )
    run.add_argument(
        "--baseline-run",
        metavar="RUN",
        help="the one run of a --baseline with many, as queries "
        "name runs: branch:main, a commit, an id; a failed gate's run "
        "too, which is a baseline only when named "
        "(default: each case's latest run of this machine that holds it "
        "and is no failed gate's)",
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
    run.add_argument(
        "--fail-gone",
        action="store_true",
        help="--fail-on regression fails also when a case or suite of the "
        "baseline is gone (this run asked for it and does not have it); "
        "by default they are listed, not failed",
    )
    run.add_argument(
        "--calibrate",
        action="store_true",
        help="every case calibrates its iterations anew, rather than running "
        "those of the run it is compared with: its counts per operation "
        "then do not compare with that run's",
    )
    run.add_argument(
        "--json",
        action="store_true",
        help="each case's outcome as JSON lines on stdout, and what fails it: "
        "an error, variants that disagree, with --fail-on regression a "
        "judged metric worse; then the run's summary (the text goes to stderr)",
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

    listed = sub.add_parser("list", help="the cases each suite would run")
    common(listed)
    listed.add_argument("-f", "--filter")
    by_name(listed)
    listed.add_argument("--quick", action="store_true")
    listed.add_argument(
        "--json",
        action="store_true",
        help="a JSON line of each case under each variant: suite, case, the "
        "name --case takes, variant, and the program and the file and line "
        "it is registered at, where the suite gives them",
    )
    listed.set_defaults(handler=command_list)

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
    compare.add_argument(
        "--fail-gone",
        action="store_true",
        help="--fail-on regression fails also when a case or suite of BASE is gone",
    )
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
    return parser


if __name__ == "__main__":
    sys.exit(main())
