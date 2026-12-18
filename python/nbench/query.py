#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Questions asked of results, answered as plain records (JSON-ready, raw
numbers with their units): the API that nbench query, nbench diff, the
agent interface (nbench mcp) and any script use.

    runs      what has been measured
    changes   what moved past its noise between two runs
    gaps      where a reference is behind another variant
    case      a case: every metric under every variant, against the reference
    trend     a metric of a case over the runs, with its noise band
    compare   a metric along a dimension (compiler, machine, branch...)
    explain   why a metric of a case moved, and how to confirm it

A run is named the same way everywhere (the explorer's address, --run,
--against):

    latest          the latest run
    latest-full     the latest run that was not --quick
    previous        the run the other one is compared with by default: the
                    latest earlier one on its machine (and branch) that
                    covers its selection, not a failed gate's
    -1, -2, ...     counted from the latest
    ID or a prefix  a run's id
    COMMIT prefix   the latest run of a commit
    branch:NAME, machine:NAME, both with a comma: the latest such run

Every answer has `view`: the explorer page showing it (a path with the
page's address), and lists are limited (limit, offset) with their total.
An answer names runs by id; its `runs` gives each one's date, commit,
branch, machine once. A reference's (a baseline's) own value says so
("reference": true, "base": true) instead of a ratio; a ratio of null is
one that cannot be (against 0)."""

import fnmatch
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Self, cast
from urllib.parse import urlencode

from . import analysis
from .errors import NbenchError
from .model import History, Suite, failed_after
from .store import Document, Store

LIMIT = 50


class QueryError(NbenchError):
    """A question that cannot be answered as asked: a run, suite, case or
    metric that is not there. The message says what is."""


def rounded(x: Any, digits: int = 6) -> Any:
    """A number as an answer gives it: integers exact, the rest to
    `digits` significant digits; None for none or an infinity."""
    if x is None or isinstance(x, bool) or not isinstance(x, (int, float)):
        return x
    if x != x or x in (float("inf"), float("-inf")):
        return None
    if float(x).is_integer() and abs(x) < 2**53:
        return int(x)
    return float(f"{x:.{digits}g}")


class Query:
    """The questions of one history; `page` is the explorer page of it,
    for the `view` of each answer."""

    def __init__(self, history: History, page: str | Path | None = None) -> None:
        self.h = history
        self.page = page

    @classmethod
    def open(cls, directory: str | Path, limit: int | None = None) -> Self:
        """The runs of a reports directory."""
        directory = Path(directory)
        return cls(Store(directory).history(limit), directory / "explorer.html")

    # naming things ---------------------------------------------------------

    def run(
        self, ref: int | str | None = "latest", relative_to: int | None = None
    ) -> int:
        """The index of a named run (see the module's description)."""
        h = self.h
        if not h.runs:
            raise QueryError("no runs")
        if isinstance(ref, int):
            if not -len(h.runs) <= ref < len(h.runs):
                raise QueryError(f"no run {ref}: there are {len(h.runs)}")
            return ref % len(h.runs)
        ref = str(ref or "latest").strip()
        # there are runs: the latest is one
        if ref == "latest":
            return cast(int, h.latest())
        if ref == "latest-full":
            return cast(int, h.latest(quick=False))
        if ref == "previous":
            found = h.previous(
                cast(int, h.latest()) if relative_to is None else relative_to
            )
            if found is None:
                raise QueryError(
                    "no earlier run on the same machine (and "
                    "branch) to compare with; name one"
                )
            return found
        if ref.lstrip("-").isdigit() and ref.startswith("-"):
            return self.run(int(ref))
        if ":" in ref:
            want = dict(part.split(":", 1) for part in ref.split(","))
            unknown = set(want) - {"branch", "machine"}
            if unknown:
                raise QueryError(
                    f"a run is named by branch: or machine:, "
                    f"not {', '.join(sorted(unknown))}"
                )
            for run in reversed(h.runs):
                if all(getattr(run, k) == v for k, v in want.items()):
                    return run.index
            raise QueryError(f"no run with {ref}")
        by_id = [r for r in h.runs if r.id == ref] or [
            r for r in h.runs if r.id.startswith(ref)
        ]
        if len(by_id) == 1:
            return by_id[0].index
        if len(by_id) > 1:
            raise QueryError(
                f"{ref!r} names {len(by_id)} runs: "
                + ", ".join(r.id for r in by_id[:5])
            )
        # a commit by any prefix, or by its whole hash (CI names it so)
        by_commit = [
            r
            for r in h.runs
            if r.commit
            and (
                r.commit.startswith(ref)
                or (len(ref) == 40 and ref.startswith(r.commit))
            )
        ]
        if by_commit:
            return by_commit[-1].index
        raise QueryError(
            f"no run {ref!r}; the latest are "
            + ", ".join(r.id for r in reversed(h.runs[-5:]))
        )

    def suite(self, name: str) -> Suite:
        s = self.h.suite(name)
        if s is None:
            raise QueryError(
                f"no suite {name!r}; there are "
                + ", ".join(x.name for x in self.h.suites)
            )
        return s

    def case_index(self, s: Suite, name: str) -> int:
        c = s.index(name)
        if c < 0:
            near = [x for x in s.cases if name.lower() in x.lower()][:10]
            raise QueryError(
                f"no case {name!r} in {s.name}"
                + (
                    f"; like it: {', '.join(near)}"
                    if near
                    else f"; it has {len(s.cases)} cases"
                )
            )
        return c

    def metric(self, s: Suite, key: str | None) -> str:
        key = key or s.primary or (s.shown[0] if s.shown else None)
        if key not in s.shown:
            raise QueryError(
                f"no metric {key!r} in {s.name}; there are " + ", ".join(s.shown)
            )
        return key

    def entry(self, s: Suite, run: int, name: str | None = None) -> int:
        """A variant's entry in a run (the reference's by default)."""
        h = self.h
        entries = h.entries_of(s, run)
        if not entries:
            raise QueryError(f"{s.name} did not run in {h.runs[run].id}")
        if name is None:
            refs = [e for e in entries if h.reference(e) == e]
            return (refs or entries)[0]
        found = next((e for e in entries if h.label(e) == name), None)
        if found is None:
            raise QueryError(
                f"no variant {name!r} of {s.name} in "
                f"{h.runs[run].id}; there are " + ", ".join(h.label(e) for e in entries)
            )
        return found

    def latest_with(self, s: Suite, c: int = -1) -> int:
        """The latest full run that has the suite (and case), else the
        latest that has it."""
        h = self.h

        def has(r: int) -> bool:
            es = h.entries_of(s, r)
            return s.ran(c, es) if c >= 0 else bool(es)

        order = list(range(len(h.runs) - 1, -1, -1))
        found = next((r for r in order if not h.runs[r].quick and has(r)), None)
        if found is None:
            found = next((r for r in order if has(r)), None)
        if found is None:
            raise QueryError(
                f"no run has {s.name}" + (f"/{s.cases[c]}" if c >= 0 else "")
            )
        return found

    def view(self, **route: Any) -> str:
        """The explorer page showing this, its address as explorer/src/state
        holds it (defaults left out)."""
        defaults = {"vs": "auto", "cmode": "base"}
        params = {
            k: v
            for k, v in route.items()
            if v not in (None, "") and defaults.get(k) != v
        }
        address = "#" + urlencode(params) if params else ""
        return f"{self.page or 'explorer.html'}{address}"

    def describe(self, run: int) -> dict[str, Any]:
        r = self.h.runs[run]
        link = self.h.commit_url(run)
        return {
            "id": r.id,
            "date": r.date,
            "commit": r.commit,
            **({"commit_url": link} if link else {}),
            "dirty": r.dirty,
            "branch": r.branch,
            "machine": r.machine,
            "quick": r.quick,
            # what it was asked to run; None: recorded before runs kept it
            "selection": r.selection,
        }

    def table(self, *runs: int) -> dict[str, dict[str, Any]]:
        """The runs an answer names (by id elsewhere in it), each once."""
        return {
            self.h.runs[r].id: {k: v for k, v in self.describe(r).items() if k != "id"}
            for r in dict.fromkeys(runs)
        }

    # questions -----------------------------------------------------------

    def runs(
        self,
        machine: str | None = None,
        branch: str | None = None,
        last: int | None = None,
        quick: bool = True,
    ) -> dict[str, Any]:
        """What has been measured, latest first: each run's id, date,
        commit, branch, machine, tags, variants and suites."""
        h = self.h
        found = [
            r
            for r in h.runs
            if (not machine or r.machine == machine)
            and (not branch or r.branch == branch)
            and (quick or not r.quick)
        ]
        found = found[::-1][:last] if last else found[::-1]
        return {
            "total": len(found),
            "runs": [
                {
                    **self.describe(r.index),
                    "tags": r.tags,
                    "reference": r.reference,
                    "variants": [h.label(e) for e in h.by_run[r.index]],
                    "suites": [s.name for s in h.suites if h.entries_of(s, r.index)],
                    "view": self.view(run=r.id),
                }
                for r in found
            ],
        }

    def changes(
        self,
        run: int | str | None = "latest",
        against: int | str | None = "previous",
        suite: str | None = None,
        verdict: str | None = None,
        metrics: str | Iterable[str] | None = None,
        limit: int = LIMIT,
        offset: int = 0,
        threshold: float | None = None,
        mapping: Iterable[tuple[str, str]] | None = None,
    ) -> dict[str, Any]:
        """What moved past its noise from run `against` to `run`: each
        metric of each case and variant (worse, better, or changed when it
        has no better way), and cases that newly failed. Worse first, the
        largest first. With `metrics` (keys or patterns, phase/*), only
        theirs, and no failures."""
        h = self.h
        after = self.run(run)
        before = self.run(against, relative_to=after)
        # the runs of failed gates the default choice left out
        skipped = (
            [r.id for r in failed_after(h.runs[:after], h.runs[before], h.runs[after])]
            if against in (None, "previous")
            else []
        )
        if not analysis.pairs(h, before, after, mapping):
            raise QueryError(
                "the runs share no variant name; pair them (mapping OLD=NEW)"
            )
        answer = self.changes_by(
            after,
            analysis.whole(h, before, after, mapping),
            before,
            suite,
            verdict,
            metrics,
            limit,
            offset,
            threshold,
        )
        # one run's: by name, and its unpaired variants told of by none
        answer["uncompared"] = [
            self.uncompared(x)
            for x in analysis.uncompared(
                h, after, before, [suite] if suite else None, mapping
            )
        ]
        b = h.runs[before]
        answer["against"] = b.id
        answer["runs"] = self.table(after, before)
        answer["counts_kept"] = h.runs[after].sizing is not None or b.sizing is not None
        answer["skipped"] = skipped
        answer["view"] = self.view(run=h.runs[after].id, vs=b.id)
        return answer

    def changes_by(
        self,
        after: int,
        pairing: analysis.Pairing,
        gone: int | None = None,
        suite: str | None = None,
        verdict: str | None = None,
        metrics: str | Iterable[str] | None = None,
        limit: int = LIMIT,
        offset: int = 0,
        threshold: float | None = None,
    ) -> dict[str, Any]:
        """changes, of each case of run `after` against the entries that
        `pairing` gives it (analysis.changes_by): of one run, or of each
        case's own baseline (nbench run --baseline). `against` names the
        runs compared with, oldest first; `gone` is the run of which a case
        this one lacks is gone (analysis.uncompared_by)."""
        h = self.h
        if suite:
            self.suite(suite)
        suites = [suite] if suite else None
        found = analysis.changes_by(h, after, pairing, suites, threshold)
        befores = sorted(
            {
                h.entries[b].run
                for s in h.suites
                for c in range(len(s.cases))
                for b, a in pairing(s, c)
                if s.holds(c, a) and s.has(b)
            }
        )
        if metrics:
            keys = self.metric_keys(metrics, after, *befores)
            found = [x for x in found if x.key in keys]
        summary = {
            v: sum(1 for x in found if x.verdict == v)
            for v in ("worse", "better", "changed")
        }
        if verdict:
            found = [x for x in found if x.verdict == verdict]
        a = h.runs[after]
        items = []
        for x in found[offset : offset + limit]:
            d = x.suite.metric(x.key) if x.key != "error" else {}
            vs = h.runs[h.entries[x.before].run].id
            item = {
                "suite": x.suite.name,
                "case": x.suite.cases[x.case],
                "variant": h.label(x.entry),
                "metric": x.key,
                "label": d.get("label", "error"),
                "unit": d.get("unit", ""),
                "better": d.get("better"),
                "was": rounded(x.was),
                "now": rounded(x.now),
                "change": rounded(x.change),
                "noise": rounded(x.noise),
                "verdict": x.verdict,
                "against": vs,
                "view": self.view(
                    tab="cases",
                    run=a.id,
                    vs=vs,
                    suite=x.suite.name,
                    case=x.suite.cases[x.case],
                    metric=x.key if d else None,
                    line=h.label(x.entry),
                ),
            }
            if h.label(x.before) != h.label(x.entry):
                item["was_variant"] = h.label(x.before)
            items.append(item)
        ids = [h.runs[b].id for b in befores]
        return {
            "run": a.id,
            "against": ids[0] if len(ids) == 1 else ids,
            "runs": self.table(after, *befores),
            "summary": summary,
            "total": len(found),
            "offset": offset,
            "items": items,
            "uncompared": [
                self.uncompared(x)
                for x in analysis.uncompared_by(h, after, pairing, gone, suites)
            ],
            # whether either run kept iterations between runs, so that a case
            # of other iterations is told (resized) and not compared
            "counts_kept": a.sizing is not None
            or any(h.runs[b].sizing is not None for b in befores),
            "skipped": [],
            "view": self.view(run=a.id, vs=ids[0] if len(ids) == 1 else None),
        }

    def uncompared(self, x: analysis.Uncompared) -> dict[str, Any]:
        """A case, or a whole suite, that changes did not compare: new, gone,
        or resized (with its iterations before and after)."""
        h, s = self.h, x.suite
        entry = x.entry if x.entry is not None else x.before
        item: dict[str, Any] = {
            "kind": x.kind,
            "suite": s.name,
            "case": s.cases[x.case] if x.case is not None else None,
            "variant": h.label(entry) if entry is not None else None,
        }
        if x.case is None and entry is not None:
            item["cases"] = sum(1 for c in range(len(s.cases)) if s.holds(c, entry))
        if x.kind == "resized":
            item["was"], item["now"] = rounded(x.was), rounded(x.now)
        return item

    def metric_keys(self, patterns: str | Iterable[str], *runs: int) -> set[str]:
        """The metric keys of runs' suites that patterns name; a pattern
        naming none is an error (a filter that never matches is a typo)."""
        if isinstance(patterns, str):
            patterns = [p for p in patterns.split(",") if p.strip()]
        keys = {
            k
            for s in self.h.suites
            if any(self.h.entries_of(s, r) for r in runs)
            for k in s.shown
        }
        found: set[str] = set()
        for pattern in patterns:
            named = {k for k in keys if fnmatch.fnmatchcase(k, pattern.strip())}
            if not named:
                raise QueryError(
                    f"no metric {pattern!r}; there are " + ", ".join(sorted(keys)[:30])
                )
            found |= named
        return found

    def gaps(
        self,
        run: int | str | None = "latest",
        suite: str | None = None,
        min_ratio: float | None = None,
        limit: int = LIMIT,
        offset: int = 0,
        threshold: float | None = None,
    ) -> dict[str, Any]:
        """Where a reference's best is behind the best variant compared
        with it, past the threshold and its noise, with the counters where
        it spends more. The largest first; ratio None is behind a 0."""
        h = self.h
        r = self.run(run)
        if suite:
            self.suite(suite)
        found = analysis.gaps(h, r, [suite] if suite else None, threshold)
        if min_ratio:
            found = [g for g in found if g.ratio >= min_ratio]
        items = []
        for g in found[offset : offset + limit]:
            # a gap is of a suite's primary metric
            s, d = g.suite, g.suite.metric(cast(str, g.suite.primary))
            items.append(
                {
                    "suite": s.name,
                    "case": s.cases[g.case],
                    "metric": s.primary,
                    "unit": d.get("unit", ""),
                    "better": d.get("better"),
                    "reference": h.label(g.ref),
                    "value": rounded(g.ours),
                    "best_other": h.label(g.who),
                    "other_value": rounded(g.theirs),
                    "ratio": rounded(g.ratio, 4),
                    "counters": [
                        {
                            "metric": k,
                            "unit": s.metric(k)["unit"],
                            "reference": rounded(a),
                            "other": rounded(b),
                        }
                        for k, a, b in g.counters
                    ],
                    "view": self.view(
                        tab="cases",
                        run=h.runs[r].id,
                        suite=s.name,
                        case=s.cases[g.case],
                    ),
                }
            )
        return {
            "run": h.runs[r].id,
            "runs": self.table(r),
            "total": len(found),
            "offset": offset,
            "items": items,
            "view": self.view(run=h.runs[r].id, gapSuite=suite),
        }

    def case(
        self, suite: str, case: str, run: int | str | None = None
    ) -> dict[str, Any]:
        """A case in a run (by default the latest that has it): every metric
        under every variant, each against its reference, with repetitions,
        spread, errors and what stands out (flags)."""
        h = self.h
        s = self.suite(suite)
        c = self.case_index(s, case)
        r = self.latest_with(s, c) if run is None else self.run(run)
        entries = h.entries_of(s, r)
        if not s.ran(c, entries):
            raise QueryError(f"{suite}/{case} did not run in {h.runs[r].id}")
        vs = h.previous(r)
        gapped = {
            (g.suite.name, g.suite.cases[g.case]) for g in analysis.gaps(h, r, [s.name])
        }
        metrics = []
        for key in s.shown:
            values: dict[str, dict[str, Any]] = {}
            d = s.metric(key)
            for e in entries:
                v = s.value(c, key, e)
                if v is None:
                    continue
                ref = h.reference(e)
                reps = s.reps(c, key, e)
                # the reference says so; any other has its ratio to it
                # (null only when there is none: against 0)
                values[h.label(e)] = {
                    "value": rounded(v),
                    **(
                        {"reference": True}
                        if ref is None or ref == e
                        else {
                            "ratio": rounded(analysis.ratio(v, s.value(c, key, ref)), 4)
                        }
                    ),
                    "spread": rounded(s.value(c, key + "_spread", e), 4),
                    **({"reps": [rounded(x) for x in reps]} if reps else {}),
                }
            if values:
                metrics.append(
                    {
                        "metric": key,
                        "label": d["label"],
                        "unit": d.get("unit", ""),
                        "better": d.get("better"),
                        "section": d.get("section"),
                        "noise": rounded(analysis.noise(h, s, key, r), 4),
                        "values": values,
                    }
                )
        variants = [
            {
                "name": h.label(e),
                "reference": (
                    h.label(cast(int, h.reference(e)))
                    if h.reference(e) is not None
                    else None
                ),
                **({"error": s.error(c, e)} if s.error(c, e) else {}),
            }
            for e in entries
        ]
        return {
            "suite": s.name,
            "case": s.cases[c],
            "params": s.params[c],
            "run": h.runs[r].id,
            "runs": self.table(r),
            "flags": sorted(analysis.flags(h, s, c, r, vs, gapped)),
            "variants": variants,
            "metrics": metrics,
            "view": self.view(
                tab="cases", run=h.runs[r].id, suite=s.name, case=s.cases[c]
            ),
        }

    def trend(
        self,
        suite: str,
        case: str,
        metric: str | None = None,
        variant: str | None = None,
        last: int | None = None,
        machine: str | None = None,
        branch: str | None = None,
        quick: bool = False,
    ) -> dict[str, Any]:
        """A metric of a case under a variant (the reference by default)
        over the runs that have it, oldest first: each run's value, the
        range of its repetitions, and the noise band of the runs before
        it, with the steps out of it."""
        h = self.h
        s = self.suite(suite)
        c = self.case_index(s, case)
        key = self.metric(s, metric)
        latest = self.latest_with(s, c)
        if variant is None:
            variant = h.label(self.entry(s, latest))
        runs = [
            r.index
            for r in h.runs
            if (quick or not r.quick or r.index == latest)
            and (not machine or r.machine == machine)
            and (not branch or r.branch == branch)
            and s.ran(c, h.entries_of(s, r.index))
            and h.entry_in(r.index, variant) is not None
        ]
        if last:
            runs = runs[-last:]
        if not runs:
            raise QueryError(f"no run of {suite}/{case} has {variant!r}")
        t = analysis.trend(h, s, c, key, variant, runs)
        d = s.metric(key)
        steps = {st["at"]: st for st in t.band.steps}
        points = []
        for j, r in enumerate(runs):
            st = steps.get(j)
            span = t.ranges[j]
            points.append(
                {
                    "run": h.runs[r].id,
                    "value": rounded(t.points[j]),
                    **(
                        {
                            "low": rounded(span[0]),
                            "high": rounded(span[1]),
                            "median": rounded(span[2]),
                        }
                        if span
                        else {}
                    ),
                    "band": (
                        [rounded(t.band.lo[j]), rounded(t.band.hi[j])]
                        if t.band.lo[j] is not None
                        else None
                    ),
                    "step": st["dir"] if st else None,
                    **({"worse": st["worse"]} if st else {}),
                }
            )
        return {
            "suite": s.name,
            "case": s.cases[c],
            "metric": key,
            "label": d["label"],
            "unit": d.get("unit", ""),
            "better": d.get("better"),
            "variant": variant,
            "noise": rounded(analysis.noise(h, s, key, runs[-1]), 4),
            "steps": len(t.band.steps),
            "points": points,
            "runs": self.table(*runs),
            "view": self.view(
                tab="cases",
                run=h.runs[runs[-1]].id,
                suite=s.name,
                case=s.cases[c],
                metric=key,
                line=variant,
            ),
        }

    def compare(
        self,
        suite: str,
        metric: str | None = None,
        dim: str | None = None,
        base: str | None = None,
        held: list[str] | None = None,
        mode: str = "base",
        machine: str | None = None,
        branch: str | None = None,
        last: int | None = None,
        limit: int = LIMIT,
        offset: int = 0,
        quick: bool = False,
    ) -> dict[str, Any]:
        """A metric of a suite along one dimension (variant, compiler,
        machine, branch, commit, a tag, or run), against a baseline value,
        the held dimensions equal; for each combination of them the latest
        run of each value. mode "norm" compares each first against its
        own run's reference: how times of different sessions and machines
        compare at all. Quick runs count when asked, or when they are all
        there is."""
        h = self.h
        s = self.suite(suite)
        key = self.metric(s, metric)
        scope = [
            r.index
            for r in h.runs
            if (not machine or r.machine == machine)
            and (not branch or r.branch == branch)
        ]
        full = [r for r in scope if not h.runs[r].quick]
        if not quick and any(h.entries_of(s, r) for r in full):
            scope = full  # quick runs only when asked, or all there is
        if last:
            scope = scope[-last:]
        entries = [e for r in scope for e in h.entries_of(s, r)]
        dims = analysis.varying(h, entries)
        if not dims:
            raise QueryError("nothing varies among the runs in scope")
        dim = dim or dims[0]
        if dim not in dims:
            raise QueryError(f"{dim!r} does not vary; these do: " + ", ".join(dims))
        others = [d for d in dims if d not in (dim, "run")]
        if held is None:
            held = analysis.default_held(h, entries, dim, others)
        unknown = [d for d in held if d not in others]
        if unknown:
            raise QueryError(
                f"cannot hold {', '.join(unknown)} equal; "
                "these vary: " + ", ".join(others)
            )
        p = analysis.pivot(h, s, key, entries, dim, base, held, mode)
        d = s.metric(key)
        geomean = [
            1
            if v == p.base
            else rounded(
                analysis.gmean(
                    [row["cells"][i]["ratio"] for row in p.rows if row["cells"][i]]
                ),
                4,
            )
            for i, v in enumerate(p.values)
        ]
        rows: list[dict[str, Any]] = []
        named: list[int] = []
        for row in p.rows[offset : offset + limit]:
            cells: dict[str, dict[str, Any]] = {}
            for v, cell in zip(p.values, row["cells"], strict=True):
                if cell:
                    e = h.entries[cell["entry"]]
                    named.append(e.run)
                    # the baseline says so; any other has its ratio to it
                    cells[v] = {
                        "value": rounded(cell["value"]),
                        **(
                            {"base": True}
                            if v == p.base
                            else {"ratio": rounded(cell["ratio"], 4)}
                        ),
                        "run": h.runs[e.run].id,
                        "variant": e.name,
                    }
            rows.append(
                {"case": s.cases[row["case"]], "group": row["group"], "cells": cells}
            )
        return {
            "suite": s.name,
            "metric": key,
            "label": d["label"],
            "unit": d.get("unit", ""),
            "better": d.get("better"),
            "dim": dim,
            "dims": dims,
            "values": p.values,
            "base": p.base,
            "held": p.held,
            "mode": mode,
            "from_runs": p.runs,
            "from_machines": p.machines,
            "geomean": dict(zip(p.values, geomean, strict=True)),
            "total": len(p.rows),
            "offset": offset,
            "rows": rows,
            "runs": self.table(*named),
            "view": self.view(
                tab="compare",
                suite=s.name,
                metric=key,
                dim=dim,
                base=p.base,
                cmode=mode,
                held=",".join(p.held) or "-",
            ),
        }

    def explain(
        self,
        suite: str,
        case: str,
        run: int | str | None = None,
        against: int | str | None = "previous",
        variant: str | None = None,
        metric: str | None = None,
    ) -> dict[str, Any]:
        """Why a metric of a case (the suite's primary by default) moved
        from run `against` to `run` under a variant (the reference by
        default): past its noise or not, more than its repetitions spread
        or not, and what moved with it (instructions: the code; cycles:
        layout or memory; neither: the host). With the nbench ab command
        that settles it, interleaved in one session."""
        h = self.h
        s = self.suite(suite)
        c = self.case_index(s, case)
        key = self.metric(s, metric)
        after = self.latest_with(s, c) if run is None else self.run(run)
        before = self.run(against, relative_to=after)
        a = self.entry(s, after, variant)
        name = h.label(a)
        b = h.entry_in(before, name)
        if b is None or not s.has(b):
            raise QueryError(f"{name!r} did not run {suite} in {h.runs[before].id}")
        x = analysis.explain(h, s, c, b, a, key)
        ra, rb = h.runs[after], h.runs[before]
        same = ra.commit == rb.commit
        command = (
            f"nbench ab -s {s.name} -c '{s.cases[c]}' -r {x.repetitions}"
            if same
            else f"nbench ab -s {s.name} -v before=git:{rb.commit} "
            f"-v after=git:{ra.commit} -c '{s.cases[c]}' "
            f"-r {x.repetitions}"
        )
        d = s.metric(key)
        return {
            "suite": s.name,
            "case": s.cases[c],
            "variant": name,
            "metric": key,
            "label": d["label"],
            "unit": d.get("unit", ""),
            "run": ra.id,
            "against": rb.id,
            "runs": self.table(after, before),
            "was": rounded(x.was),
            "now": rounded(x.now),
            "change": rounded(x.change),
            "noise": rounded(x.noise),
            "spread": rounded(x.spread, 4),
            "past_noise": x.past,
            # true, false, or null: its repetitions' spread is not known
            "real": x.real,
            "cause": x.cause,
            "lines": x.lines,
            "confirm": command,
            "view": self.view(
                tab="cases",
                run=ra.id,
                vs=rb.id,
                suite=s.name,
                case=s.cases[c],
                metric=key,
                line=name,
                point=ra.id,
            ),
        }


def of_documents(
    documents: Iterable[tuple[Path | None, Document]], page: str | Path | None = None
) -> Query:
    """A Query of (directory, document) pairs (nbench diff, run
    --baseline): runs that need not share a reports directory."""
    return Query(History.of(documents), page)
