//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import type { Model, Suite } from "../data/model";
import { FlagIndex } from "../analysis/flags";
import type { Route } from "./route";

/** What every view needs, resolved from the address: the run shown, the run
 *  it is compared with, the runs in scope, the flags of the cases, and the
 *  selected suite, case and metric. */
export interface View {
  m: Model;
  r: Route;
  run: number;
  vs: number | null;
  scope: number[];
  flags: FlagIndex;
  suite: Suite;
  /** the selected case's index in the suite, -1 for none */
  c: number;
  metric: string;
}

let cached: { key: string; flags: FlagIndex } | null = null;

export function latestFull(m: Model): number {
  for (let i = m.runs.length - 1; i >= 0; i--) if (!m.runs[i].quick) return i;
  return m.runs.length - 1;
}

/** The run shown when the address names none: the latest full run, or, when
 *  it lacks the chosen suite or case, the latest run that has it (a quick
 *  one if only a quick one does). */
export function latestWith(m: Model, s: Suite | undefined, name: string): number {
  const full = latestFull(m);
  if (!s) return full;
  const c = name ? s.index(name) : -1;
  const has = (R: number) => { const es = m.entriesOf(s, R); return c >= 0 ? s.ran(c, es) : es.length > 0; };
  if (has(full)) return full;
  const order = m.runs.map((_, i) => i).reverse();
  return order.find(R => !m.runs[R].quick && has(R)) ?? order.find(has) ?? full;
}

export function metricOf(s: Suite, wanted: string): string {
  const keys = s.shown;
  return keys.includes(wanted) ? wanted : s.primary && keys.includes(s.primary) ? s.primary : keys[0] ?? "";
}

export function view(m: Model, r: Route): View {
  const found = m.runs.findIndex(x => x.id === r.run);
  const run = found >= 0 ? found : latestWith(m, m.suite(r.suite), r.case);
  let vs: number | null = null;
  if (r.vs === "auto") vs = m.previous(run);
  else if (r.vs !== "none") { const v = m.runs.findIndex(x => x.id === r.vs); vs = v >= 0 && v !== run ? v : null; }
  let scope = m.runs.map((_, i) => i).filter(i => (!r.machine || m.runs[i].machine === r.machine) &&
    (!r.branch || m.runs[i].branch === r.branch) && (r.quick || !m.runs[i].quick || i === run));
  if (r.last) scope = scope.slice(-r.last);
  const key = `${run}|${vs}`;
  if (!cached || cached.key !== key) cached = { key, flags: new FlagIndex(m, run, vs) };
  const suite = m.suite(r.suite) ?? m.suites.find(s => m.entriesOf(s, run).length) ?? m.suites[0];
  return { m, r, run, vs, scope, flags: cached.flags, suite, c: r.case ? suite.index(r.case) : -1, metric: metricOf(suite, r.metric) };
}
