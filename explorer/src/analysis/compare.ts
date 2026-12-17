//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import type { Model, Suite } from "../data/model";
import { ratio } from "./stats";

/** Relative to the baseline's value, or each first to its own run's
 *  reference (how times of different sessions and machines compare). */
export type CompareMode = "base" | "norm";

export interface PivotRow {
  c: number;
  /** the held dimensions' values, when there is more than one combination */
  group: string;
  /** each value's entry, its value, and its ratio to the baseline's */
  cells: ({ entry: number; value: number | null; ratio: number | null } | null)[];
}

export interface Pivot {
  dim: string;
  values: string[];
  base: string;
  held: string[];
  rows: PivotRow[];
  runs: number;
  machines: number;
}

/** The dimensions that vary among entries. */
export function varying(m: Model, entries: number[]): string[] {
  return [...m.dims, "run"].filter(d => new Set(entries.map(e => m.dim(e, d))).size > 1);
}

/** One dimension of the entries against a baseline value, with the held
 *  dimensions equal: for each combination of them, the latest run's entry of
 *  each value, and a row per case. */
export function pivot(m: Model, s: Suite, key: string, entries: number[], dim: string, base: string,
                      held: Set<string>, mode: CompareMode): Pivot {
  const values = [...new Set(entries.map(e => m.dim(e, dim)))];
  const b = values.includes(base) ? base : values[0];
  const groups = new Map<string, Map<string, number>>();
  for (const e of entries) {
    const g = JSON.stringify([...held].map(d => m.dim(e, d)));
    const byValue = groups.get(g) ?? groups.set(g, new Map()).get(g)!;
    const v = m.dim(e, dim), seen = byValue.get(v);
    if (seen === undefined || m.entries[seen].run < m.entries[e].run) byValue.set(v, e);
  }
  const used = [...groups].filter(([, bv]) => bv.has(b) && bv.size > 1);
  const rel = (c: number, e: number) => { const r = m.reference(e); return r === null ? null : ratio(s.value(c, key, e), s.value(c, key, r)); };
  const cell = (c: number, e: number, be: number) =>
    mode === "base" ? ratio(s.value(c, key, e), s.value(c, key, be)) : ratio(rel(c, e), rel(c, be));
  const rows: PivotRow[] = [];
  for (let c = 0; c < s.cases.length; c++) {
    for (const [g, bv] of used) {
      const be = bv.get(b)!;
      if (s.value(c, key, be) === null && values.every(v => !bv.has(v) || s.value(c, key, bv.get(v)!) === null)) continue;
      rows.push({ c, group: used.length > 1 ? (JSON.parse(g) as string[]).filter(Boolean).join(" · ") : "",
        cells: values.map(v => bv.has(v) ? { entry: bv.get(v)!, value: s.value(c, key, bv.get(v)!), ratio: cell(c, bv.get(v)!, be) } : null) });
    }
  }
  const chosen = used.flatMap(([, bv]) => [...bv.values()]);
  return { dim, values, base: b, held: [...held], rows,
    runs: new Set(chosen.map(e => m.entries[e].run)).size,
    machines: new Set(chosen.map(e => m.runs[m.entries[e].run].machine)).size };
}

/** A suite's cases along one of their parameters: a row per combination of
 *  the others, the case of each value. */
export function along(s: Suite, param: string, cases?: number[]) {
  const rows = new Map<string, Map<string, number>>(), values = new Set<string>();
  for (const c of cases ?? s.cases.map((_, i) => i)) {
    const ps = s.params[c] || {};
    if (!(param in ps)) continue;
    const rest = Object.keys(ps).filter(k => k !== param).sort().map(k => `${k}=${ps[k]}`).join(" · ");
    (rows.get(rest) ?? rows.set(rest, new Map()).get(rest)!).set(ps[param], c);
    values.add(ps[param]);
  }
  const all = [...values];
  return { rows, values: all.every(v => v !== "" && Number.isFinite(+v)) ? all.sort((a, b) => +a - +b) : all };
}

/** The dimensions held equal by default when comparing by `dim`: what the
 *  variant is, not what the run is, and not a dimension the compared one
 *  determines (a git variant's ref goes with its name: holding it would
 *  leave nothing to compare). */
export function defaultHeld(m: Model, entries: number[], dim: string, others: string[]): string[] {
  const runDims = new Set(m.runDims);
  return others.filter(d => {
    if (runDims.has(d)) return false;
    const byValue = new Map<string, Set<string>>();
    for (const e of entries) {
      const v = m.dim(e, dim);
      (byValue.get(v) ?? byValue.set(v, new Set()).get(v)!).add(m.dim(e, d));
    }
    // a value missing (older runs, other variants) does not count against it
    const determined = [...byValue.values()].every(s => [...s].filter(Boolean).length <= 1);
    const varies = new Set([...byValue.values()].flatMap(s => [...s])).size > 1;
    return !(determined && varies);
  });
}
