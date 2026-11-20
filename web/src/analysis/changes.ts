import type { Model, Suite } from "../data/model";
import { change, worseBy } from "./stats";

/** How much a metric moves between runs of the same program: its own noise,
 *  else the run's threshold. */
export function tolerance(m: Model, s: Suite, key: string, run: number): number {
  const noise = s.metric(key).noise;
  return noise === null || noise === undefined ? m.runs[run].threshold ?? 0.03 : noise;
}

export interface Change {
  suite: Suite;
  c: number;
  entry: number;
  before: number;
  key: string;
  was: number;
  now: number;
  /** now against was; null from 0 */
  change: number | null;
  /** worse or better by the metric's direction; changed when it has none */
  verdict: "worse" | "better" | "changed";
}

/** How far now is from was, as a fraction of was: any change from 0 is a
 *  large one (nbench/analysis.py moved). */
export function moved(was: number, now: number): number {
  return Math.abs(now - was) / Math.max(Math.abs(was), 1e-12);
}

/** The absolute difference of a metric of a case below which it has not
 *  moved: its abs_tol, or min_events over a run of the entries (per
 *  operation, by the fewest operations, for a count per operation):
 *  nbench/analysis.py floor. */
export function floor(s: Suite, c: number, key: string, ...entries: (number | null)[]): number {
  const def = s.metric(key), tol = def.abs_tol || 0, events = def.min_events;
  if (!events) return tol;
  if (!def.per_op) return Math.max(tol, events);
  const ops = entries.map(e => s.value(c, "operations", e)).filter((o): o is number => !!o);
  return ops.length ? Math.max(tol, events / Math.min(...ops)) : tol;
}

/** A case that newly failed under an entry, having had a result under the
 *  entry it is compared with: worse, as nbench/analysis.py changes has it
 *  (its Change of key "error"). */
export interface Failure {
  suite: Suite;
  c: number;
  entry: number;
  before: number;
  key: "error";
  verdict: "worse";
  error: string;
}

/** What changes lists: a metric that moved, or a case that newly failed. */
export type Moved = Change | Failure;

export const isFailure = (x: Moved): x is Failure => "error" in x;

/** Where a change goes among those of its verdict: the largest first, a
 *  failure after them, and changes from 0, which have no size relative to
 *  what was, last, the largest difference first (nbench/analysis.py rank). */
function rank(x: Moved): [number, number] {
  if (isFailure(x)) return [0, 0];
  return x.was === 0 ? [1, -Math.abs(x.now)] : [0, -moved(x.was, x.now)];
}

export function byRank(a: Moved, b: Moved): number {
  const ra = rank(a), rb = rank(b);
  return ra[0] - rb[0] || ra[1] - rb[1];
}

const VERDICTS = { worse: 0, better: 1, changed: 2 };
const cmp = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

/** The order nbench/analysis.py changes lists them in: worse first, then
 *  better, then the rest, each by rank, then by suite, case, metric and
 *  entry. */
export function inOrder(a: Moved, b: Moved): number {
  return VERDICTS[a.verdict] - VERDICTS[b.verdict] || byRank(a, b) || cmp(a.suite.name, b.suite.name)
    || cmp(a.suite.cases[a.c], b.suite.cases[b.c]) || cmp(a.key, b.key) || a.entry - b.entry;
}

/** (earlier entry, later entry) of two runs: by name, else the only two
 *  (nbench/analysis.py pairs). */
export function pairs(m: Model, before: number, after: number): [number, number][] {
  const byName = (run: number) => new Map(m.byRun[run].map(e => [m.label(e), e]));
  const old = byName(before), now = byName(after);
  const common = [...now].filter(([n]) => old.has(n)).map(([n, e]): [number, number] => [old.get(n)!, e]);
  if (common.length) return common;
  return old.size === 1 && now.size === 1 ? [[[...old.values()][0], [...now.values()][0]]] : [];
}

/** The pairs of two runs that both ran a suite. */
function matched(m: Model, s: Suite, to: number, from: number): [number, number][] {
  return pairs(m, from, to).filter(([b, a]) => s.has(a) && s.has(b));
}

/** The entries under which a case newly failed from run `from` to run
 *  `to`: it failed, and had a result under the entry it is compared with
 *  (nbench/analysis.py changes, of key "error": worse). */
export function failed(m: Model, s: Suite, c: number, to: number, from: number): Failure[] {
  return matched(m, s, to, from).filter(([b, a]) => s.error(c, a) !== null && s.error(c, b) === null && s.holds(c, b))
    .map(([before, entry]) => ({ suite: s, c, entry, before, key: "error", verdict: "worse", error: s.error(c, entry)! }));
}

/** Everything that changed from run `from` to run `to`, in order: every
 *  metric of every case that moved, and every case that newly failed
 *  (nbench/analysis.py changes of two runs). */
export function between(m: Model, to: number, from: number): Moved[] {
  const all: Moved[] = [];
  for (const s of m.suites) {
    if (!m.entriesOf(s, to).length) continue;
    for (let c = 0; c < s.cases.length; c++) {
      const fails = failed(m, s, c, to, from), gone = new Set(fails.map(x => x.entry));
      all.push(...fails, ...changes(m, s, c, to, from).filter(x => !gone.has(x.entry)));
    }
  }
  return all.sort(inOrder);
}

/** (iterations before, after) of a case whose iterations differ between two
 *  entries, or that one calibrated and the other was given, where either
 *  run kept iterations between runs; null when they ran alike or either is
 *  not known. Its per-operation values hold what
 *  it does once over its iterations: of other iterations they do not
 *  compare (nbench/analysis.py resized). */
export function resized(m: Model, s: Suite, c: number, before: number, after: number): [number, number] | null {
  const kept = (e: number) => !!m.runs[m.entries[e].run].counts_kept;
  if (!kept(before) && !kept(after)) return null;
  const was = s.value(c, "iterations", before), now = s.value(c, "iterations", after);
  if (was === null || now === null) return null;
  // one calibrated, the other given its iterations: their stacks start apart
  const calibrated = (e: number) => s.value(c, "calibrated", e) ?? 0;
  return was === now && calibrated(before) === calibrated(after) ? null : [was, now];
}

/** The metrics (of `keys`, else every one shown) of a case that moved past
 *  their noise from run `from` to run `to`, variant by variant (matched as
 *  pairs does): nbench/analysis.py changes, without failures (failed has
 *  those; the page lists them apart). A case of other iterations is not
 *  compared per operation (resized). */
export function changes(m: Model, s: Suite, c: number, to: number, from: number, keys?: string[]): Change[] {
  const out: Change[] = [];
  const shown = keys ? s.shown.filter(k => keys.includes(k)) : s.shown;
  for (const [before, e] of matched(m, s, to, from)) {
    const other = resized(m, s, c, before, e) !== null;
    for (const key of shown) {
      const def = s.metric(key), was = s.value(c, key, before), now = s.value(c, key, e);
      if (was === null || now === null) continue;
      if (other && def.per_op) continue;
      if (Math.abs(now - was) <= floor(s, c, key, e, before)) continue;
      let noise = tolerance(m, s, key, to);
      if (key === s.primary) {
        noise = Math.max(noise, s.value(c, key + "_noise", e) ?? 0, s.value(c, key + "_noise", before) ?? 0);
      }
      if (moved(was, now) <= noise) continue;
      const verdict = !def.better ? "changed" : worseBy(now, was, def.better) > 0 ? "worse" : "better";
      out.push({ suite: s, c, entry: e, before, key, was, now, change: change(was, now), verdict });
    }
  }
  return out;
}
