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
  change: number;
  verdict: "worse" | "better";
}

/** The metrics of a case that moved past their noise from run `from` to
 *  run `to`, variant by variant (matched by name). */
export function changes(m: Model, s: Suite, c: number, to: number, from: number, keys?: string[]): Change[] {
  const out: Change[] = [];
  for (const e of m.entriesOf(s, to)) {
    const before = m.entryIn(from, m.label(e));
    if (before === null || !s.has(before)) continue;
    for (const key of keys ?? s.shown) {
      const def = s.metric(key), was = s.value(c, key, before), now = s.value(c, key, e);
      if (was === null || now === null || !def.better) continue;
      if (Math.abs(now - was) <= (def.abs_tol || 0)) continue;
      let noise = tolerance(m, s, key, to);
      if (key === s.primary) {
        noise = Math.max(noise, s.value(c, key + "_noise", e) ?? 0, s.value(c, key + "_noise", before) ?? 0);
      }
      const ch = change(was, now);
      if (ch === null || Math.abs(ch) <= noise) continue;
      out.push({ suite: s, c, entry: e, before, key, was, now, change: ch, verdict: worseBy(now, was, def.better) > 0 ? "worse" : "better" });
    }
  }
  return out;
}
