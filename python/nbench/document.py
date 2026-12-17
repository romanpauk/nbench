#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""A run's results, of what it recorded: each suite's table of cases under
variants, the warnings of what the run saw, the config's derivations over
those tables, and the run's meta (which the run gives).

    suite_table      a suite's cases under its variants, each aggregated
    suite_warnings   what a suite's keys, counters, collectors and derive
                     lack
    read_by_derive   what the config's derivations read of a suite
    derivation       a derivation's cases, joined to a suite or one of
                     their own"""

import dataclasses
import re
from collections.abc import Callable, Iterable
from typing import Any

from .aggregate import STATISTIC, aggregate, disagreements, metric_keys
from .metrics import FALLBACK, Metrics
from .store import SCHEMA, Document

Result = dict[str, Any]
# {case: {variant: [metrics of each repetition]}}
Runs = dict[str, dict[str, list[Result]]]
# {variant: {suite: {case: result}}}: what the config's derivations read
View = dict[str, dict[str, dict[str, Result]]]


@dataclasses.dataclass
class Recorded:
    """What a run recorded, which its results are made of.

    config       the config it ran
    plans        each suite's part of it (runner.Plan)
    variants     the variants it ran, prepared, in order
    runs         {suite: Runs}
    parents      {suite: {sub-case: the case whose run reported it}}
    expressions  {suite: {key: derive.Expression}}: each suite's derive
    warned       {suite: {warning: cases}}: what its programs warned of
    skipped      what did not run, and why
    calibrated   the cases that calibrated anew though the run they took
                 iterations from had them, and why
    meta         the run's meta"""

    config: Any
    plans: list[Any]
    variants: list[Any]
    runs: dict[str, Runs]
    parents: dict[str, dict[str, str]]
    expressions: dict[str, dict[str, Any]]
    warned: dict[str, dict[str, set[str]]]
    skipped: list[dict[str, str]]
    meta: dict[str, Any]
    calibrated: list[dict[str, str]] = dataclasses.field(default_factory=list)


def document(recorded: Recorded) -> Document:
    """The results of a run: a table of each suite, then of each
    derivation, with what the run warns of."""
    config = recorded.config
    suites: list[dict[str, Any]] = []
    disagreed: list[dict[str, Any]] = []
    warnings: list[str] = []
    view: View = {}
    # the suites with no best repetition: their primary, if they have one
    mixed: dict[str, str | None] = {}
    for plan in recorded.plans:
        name = plan.suite.name
        metrics = Metrics(list(plan.suite.metrics) + config.metrics.configured)
        runs = recorded.runs.get(name, {})
        entry, found = suite_table(plan, runs, recorded.parents.get(name, {}), metrics)
        suites.append(entry)
        disagreed += found
        warnings += suite_warnings(
            plan.suite,
            entry["cases"],
            runs,
            metrics,
            recorded.expressions[name],
            recorded.warned.get(name, {}),
        )
        read_by_derive(plan.suite, entry["cases"], runs, metrics, view, mixed)
    for d in config.derive:
        warnings += derivation(
            d, suites, view, mixed, recorded.variants, config.metrics.configured
        )
    keys = metric_keys(
        result
        for s in suites
        for by_variant in s["cases"].values()
        for result in by_variant.values()
    )
    return {
        "schema": SCHEMA,
        "meta": recorded.meta,
        "metrics": config.metrics.describe(keys),
        "suites": suites,
        "disagreements": disagreed,
        "skipped": recorded.skipped,
        "calibrated": recorded.calibrated,
        "warnings": warnings,
        "renamed": config.renamed,
    }


# ---- a suite's table ----


def suite_table(
    plan: Any, runs: Runs, parents: dict[str, str], metrics: Metrics
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A suite's results: each case (and the sub-cases its runs reported)
    under each variant it ran under, its repetitions aggregated; and where
    variants disagree on a key of agree."""
    suite = plan.suite
    primary = suite.primary
    better = metrics.get(primary).better if primary else None

    def keep(key: str) -> bool:
        """Repetitions kept: the primary metric's and those the suite, the
        config or the defaults define, not a family."""
        m = metrics.get(key)
        return bool(
            key == primary
            or (m is not FALLBACK and "*" not in m.key and m.section != "run")
        )

    children: dict[str, list[str]] = {}
    for sub, parent in parents.items():
        children.setdefault(parent, []).append(sub)
    table: dict[str, dict[str, Result]] = {}
    params, groups, threads = {}, {}, {}
    disagreed = []
    for case in plan.cases:
        names = [case.name] if case.name in runs or case.name not in children else []
        names += children.get(case.name, [])
        for name in names:
            by_variant = runs.get(name, {})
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
                    {"suite": suite.name, "case": name, "key": key, "values": seen}
                )
    keys = metric_keys(r for by_variant in table.values() for r in by_variant.values())
    entry = {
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
    return entry, disagreed


def per_operation(
    described: dict[str, dict[str, Any]], operation: str | None
) -> dict[str, dict[str, Any]]:
    """Units per operation named by what an operation is."""
    if operation:
        for m in described.values():
            m["unit"] = re.sub(r"/op$", f" per {operation}", m["unit"]).strip()
    return described


# ---- warnings ----


def suite_warnings(
    suite: Any,
    table: dict[str, dict[str, Result]],
    runs: Runs,
    metrics: Metrics,
    expressions: dict[str, Any],
    warned: dict[str, set[str]],
) -> list[str]:
    """What a suite's counters, collectors and programs warn of (each with the cases
    it was of), keys that look like cases, and the keys of its derive that
    a variant's runs lack (an expression whose keys they lack yields
    nothing)."""
    warnings = (
        [f"suite {suite.name}: {w}" for w in suite.warnings()]
        if suite.scheduled
        else []
    )
    for said, cases in warned.items():
        named = sorted(cases)
        more = f" and {len(named) - 3} more" if len(named) > 3 else ""
        warnings.append(f"suite {suite.name}: {said} (in {', '.join(named[:3])}{more})")
    warning = case_like_keys(suite.name, table, metrics)
    if warning:
        warnings.append(warning)
    have: dict[str, set[str]] = {}
    for by_variant in runs.values():
        for variant, repetitions in by_variant.items():
            for r in repetitions:
                if "error" not in r:
                    have.setdefault(variant, set()).update(r)
    prefix = f"suite {suite.name}"
    warnings += lacking(
        {k: e.names for k, e in expressions.items()},
        have,
        lambda key, missing, under: f"{prefix}: no {key}{under}: no run has {missing}",
    )
    return warnings


def case_like_keys(
    name: str, table: dict[str, dict[str, Result]], metrics: Metrics
) -> str | None:
    """A warning when a suite's metric keys look like cases: many keys,
    most of them in few of the cases (an operation's or a phase's name in
    the key, where it should name a case)."""
    seen: dict[str, int] = {}
    for by_variant in table.values():
        keys = {
            k
            for k in metric_keys(by_variant.values())
            if metrics.get(k).section != "run" and not STATISTIC.search(k)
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


def lacking(
    wanted: dict[str, Iterable[str]],
    have: dict[str, set[str]],
    say: Callable[[str, str, str], str],
) -> list[str]:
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


# ---- derivations ----


def read_by_derive(
    suite: Any,
    table: dict[str, dict[str, Result]],
    runs: Runs,
    metrics: Metrics,
    view: View,
    mixed: dict[str, str | None],
) -> None:
    """Adds to view what derivations read of a suite: each result as the
    table has it, but of one repetition (the best) where the suite takes
    each metric's best; to mixed the suite, when no repetition is best."""
    primary = suite.primary
    better = metrics.get(primary).better if primary else None
    for case, by_variant in table.items():
        for variant, result in by_variant.items():
            if "error" in result:
                continue
            good = [r for r in runs.get(case, {}).get(variant, []) if "error" not in r]
            if len(good) > 1 and not (primary and all(primary in r for r in good)):
                # no repetition is best: each metric is its own
                mixed.setdefault(suite.name, primary)
            elif suite.aggregate == "best-each":
                # derivations read one repetition's metrics, so that a
                # difference of two is of the same run
                result = aggregate(good, primary, better, "best-run", metrics)
            view.setdefault(variant, {}).setdefault(suite.name, {})[case] = result


def derivation(
    d: Any,
    suites: list[dict[str, Any]],
    view: View,
    mixed: dict[str, str | None],
    variants: list[Any],
    configured: list[Any],
) -> list[str]:
    """Adds a derivation's cases: more metrics of the cases of the suite
    it goes into, else a suite of its own. Returns what it warns of: the
    suites it reads whose repetitions are mixed, keys they lack."""
    warnings = []
    for source in [s for s in mixed if s in {*d.reads, d.into}]:
        warnings.append(
            f"derive {d.name}: "
            + (
                f"not every run of {source} has its primary {mixed[source]}"
                if mixed[source]
                else f"{source} has no primary"
            )
            + ", so a case's metrics come from different repetitions"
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
            lambda source, missing, under: (
                f"derive {d.name}: no case of {source} has {missing}{under}"
            ),
        )
    table: dict[str, dict[str, Result]] = {}
    for variant in variants:
        made = d.fn(view.get(variant.name, {}), variant) or {}
        for case, row in made.items():
            table.setdefault(case, {})[variant.name] = row
    if not table:
        return warnings
    # the config's definitions name what a derivation made
    metrics = Metrics(configured + d.metrics)
    keys = {
        k for by_variant in table.values() for row in by_variant.values() for k in row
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
        return warnings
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
    return warnings
