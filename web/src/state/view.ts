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

export function metricOf(s: Suite, wanted: string): string {
  const keys = s.shown;
  return keys.includes(wanted) ? wanted : s.primary && keys.includes(s.primary) ? s.primary : keys[0] ?? "";
}

export function view(m: Model, r: Route): View {
  const found = m.runs.findIndex(x => x.id === r.run);
  const run = found >= 0 ? found : latestFull(m);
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
