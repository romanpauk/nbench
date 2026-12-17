#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Derived metrics: expressions over one run's metrics, and derivations over
the aggregated cases of a suite (differences of scenarios, steady state)."""

import ast
import operator
from collections.abc import Callable
from typing import Any

from .metrics import Metric

OPERATORS: dict[type, Callable[..., Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


class Expression:
    """An arithmetic expression over metric keys: names, numbers, + - * /
    ** and parentheses. A key that is not a Python name is written m["a/b"].
    """

    def __init__(self, text):
        self.text = text
        self.tree = ast.parse(text, mode="eval").body
        self.names = set()
        self.check(self.tree)

    def check(self, node):
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            self.check(node.left)
            self.check(node.right)
        elif isinstance(node, ast.UnaryOp) and type(node.op) in OPERATORS:
            self.check(node.operand)
        elif isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            pass
        elif isinstance(node, ast.Name):
            self.names.add(node.id)
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and node.value.id == "m"
            and isinstance(node.slice, ast.Constant)
        ):
            self.names.add(str(node.slice.value))
        else:
            raise ValueError(
                f"{self.text!r}: only numbers, metric names and + - * / ** are allowed"
            )

    def __call__(self, metrics):
        """The value, or None when a key is missing or it divides by 0."""
        if any(not isinstance(metrics.get(n), (int, float)) for n in self.names):
            return None
        try:
            return self.evaluate(self.tree, metrics)
        except ZeroDivisionError:
            return None

    def evaluate(self, node, metrics):
        if isinstance(node, ast.BinOp):
            return OPERATORS[type(node.op)](
                self.evaluate(node.left, metrics), self.evaluate(node.right, metrics)
            )
        if isinstance(node, ast.UnaryOp):
            return OPERATORS[type(node.op)](self.evaluate(node.operand, metrics))
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return metrics[node.id]
        return metrics[str(node.slice.value)]


def apply(expressions, metrics):
    """metrics with every expression that can be computed added."""
    for key, expression in expressions.items():
        value = expression(metrics)
        if value is not None:
            metrics[key] = value
    return metrics


class Derive:
    """Values computed from the aggregated results.

    fn(results, variant) -> {case: {key: number}} for one variant, where
    results[suite][case] is that variant's aggregated metrics of the case.
    into names a suite whose cases the values join as more metrics (the
    steady state of a guest program); without it they are a suite of their
    own (differences of scenarios), whose cases params(case) describes.
    primary is the metric that ranks such a suite; metrics define the keys
    it makes. reads is {suite: keys} it needs: the run warns of a key no
    case of a variant has."""

    def __init__(
        self,
        name,
        fn,
        *,
        title=None,
        description="",
        primary=None,
        metrics=(),
        into=None,
        params=None,
        reads=None,
    ):
        self.name, self.fn = name, fn
        self.title, self.description = title or name, description
        self.primary = primary
        self.metrics = list(metrics)
        self.into, self.params = into, params
        self.reads = {k: list(v) for k, v in (reads or {}).items()}


def steady_state(
    suite,
    base,
    per,
    of=("cycles",),
    name="steady",
    title=None,
    into=True,
    derive=None,
    metrics=(),
):
    """Each case of suite less its base case, per unit of `per`: what a run
    costs past a trivial program's fixed cost (startup, memory setup).
    of: the metrics to divide, whole-process counts, or {metric: key of the
    result}. derive: {key: expression} over the steady state, where each
    metric it names is the case's less base's, per unit of `per`: a ratio
    of two is theirs in the steady state ("frontend_slots / (8 *
    cycles)"). metrics: definitions of the keys it makes. The values join
    the suite's cases as more metrics, unless into is False."""
    keys = (
        dict(of)
        if isinstance(of, dict)
        else {k: f"{k}_per_{per}" for k in ([of] if isinstance(of, str) else of)}
    )
    expressions = {k: Expression(v) for k, v in (derive or {}).items()}
    names = sorted({n for e in expressions.values() for n in e.names})

    def fn(results, variant):
        cases = results.get(suite, {})
        floor = cases.get(base, {})
        table = {}
        for case, metrics in cases.items():
            if case == base or per not in metrics or per not in floor:
                continue
            units = metrics[per] - floor[per]
            if units <= 0:
                continue
            steady = {
                k: (metrics[k] - floor[k]) / units
                for k in {*keys, *names}
                if k in metrics and k in floor
            }
            row = {out: steady[key] for key, out in keys.items() if key in steady}
            row.update(
                {
                    k: v
                    for k, v in apply(expressions, dict(steady)).items()
                    if k in expressions
                }
            )
            if row:
                table[case] = row
        return table

    first = next(iter([*keys.values(), *expressions]), None)
    return Derive(
        name,
        fn,
        title=title or f"Steady state over {base}",
        primary=first,
        into=suite if into else None,
        reads={suite: [per, *keys, *names]},
        metrics=list(metrics)
        + [
            Metric(
                out, f"{key} / {per}, steady", section="time" if out == first else "cpu"
            )
            for key, out in keys.items()
        ]
        + [
            Metric(k, f"{e.text}, steady", better=None, section="cpu")
            for k, e in expressions.items()
        ],
    )


def difference(
    suite, pairs, metrics, name="costs", title=None, primary=None, params=None
):
    """Differences of cases of a suite: pairs is {label: (later, earlier)}
    or {label: (later, earlier, count)}, each the metrics of later less
    those of earlier, divided by count."""
    metrics = list(metrics)

    def fn(results, variant):
        cases = results.get(suite, {})
        table = {}
        for label, pair in pairs.items():
            later, earlier, *count = pair
            a, b = cases.get(earlier, {}), cases.get(later, {})
            row = {
                k: (b[k] - a[k]) / (count[0] if count else 1)
                for k in metrics
                if k in a and k in b
            }
            if row:
                table[label] = row
        return table

    return Derive(
        name,
        fn,
        title=title or name,
        params=params,
        reads={suite: metrics},
        primary=primary or (metrics[0] if metrics else None),
    )
