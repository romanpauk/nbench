import type { Model, Suite } from "../data/model";
import { change, worseBy } from "./stats";

/** How much a metric moves between runs of the same program: its own noise,
 *  else the run's threshold. */
export function tolerance(m: Model, s: Suite, key: string, run: number): number {
  const noise = s.metric(key).noise;
  return noise === null || noise === undefined ? m.runs[run].threshold || 0.03 : noise;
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

/** The order of changes: the largest first, and changes from 0, which have
 *  no size relative to what was, after those that have one, the largest
 *  difference first (nbench/analysis.py rank). */
export function byRank(a: Change, b: Change): number {
  const za = a.was === 0, zb = b.was === 0;
  if (za !== zb) return za ? 1 : -1;
  return za ? Math.abs(b.now) - Math.abs(a.now) : moved(b.was, b.now) - moved(a.was, a.now);
}

/** The metrics of a case that moved past their noise from run `from` to
 *  run `to`, variant by variant (matched by name): nbench/analysis.py
 *  changes, without failures (the page lists those apart). */
export function changes(m: Model, s: Suite, c: number, to: number, from: number, keys?: string[]): Change[] {
  const out: Change[] = [];
  for (const e of m.entriesOf(s, to)) {
    const before = m.entryIn(from, m.label(e));
    if (before === null || !s.has(before)) continue;
    for (const key of keys ?? s.shown) {
      const def = s.metric(key), was = s.value(c, key, before), now = s.value(c, key, e);
      if (was === null || now === null) continue;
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
