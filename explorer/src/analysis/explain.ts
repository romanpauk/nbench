//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import type { Model, Suite } from "../data/model";
import { tolerance } from "./changes";
import { change } from "./stats";

export const pct = (x: number | null, sign = true) =>
  x === null || !Number.isFinite(x) ? "–" : `${sign && x > 0 ? "+" : ""}${(x * 100).toFixed(Math.abs(x) < 0.1 ? 1 : 0)}%`;

export interface Explanation {
  /** moved past its noise */
  past: boolean;
  /** past its noise and more than its repetitions spread; null when the
   *  spread is not known (only each run's best repetition was kept) */
  real: boolean | null;
  /** the change and whether it is past the noise and the spread */
  lines: string[];
  /** where the change comes from: code, layout and memory, or the host */
  cause: "code" | "layout" | "host" | "unknown" | "none";
  /** repetitions an interleaved A/B needs to tell the change from the spread */
  repetitions: number;
}

/** Why a metric of a case moved from entry `before` to entry `after`, from
 *  what moved with it: instructions are the code's work, cycles with the
 *  same instructions are layout, caches or memory, and time with the same
 *  cycles is the host. */
export function explain(m: Model, s: Suite, c: number, before: number, after: number, key: string): Explanation {
  const ch = (k: string) => change(s.value(c, k, before), s.value(c, k, after));
  const moved = ch(key), def = s.metric(key), run = m.entries[after].run;
  const noise = tolerance(m, s, key, run);
  const known = [s.value(c, key + "_spread", before), s.value(c, key + "_spread", after)].filter((x): x is number => x !== null);
  const spread = known.length ? Math.max(...known) : null;
  const repetitions = Math.min(30, Math.max(5, Math.ceil(8 * ((spread || 0.02) / Math.max(Math.abs(moved ?? 0), 0.005)) ** 2)));
  if (moved === null) return { lines: ["No earlier value to compare with."], cause: "none", repetitions, past: false, real: false };
  const past = Math.abs(moved) > noise;
  const real = !past ? false : spread === null ? null : Math.abs(moved) > spread;
  const spreadText = spread === null
    ? (past ? "; only each run's best repetition was kept, so it is not shown to be more than their spread" : "")
    : spread ? `; its repetitions spread ${pct(spread, false)}${Math.abs(moved) <= spread ? ", as much as it moved: not shown to be real" : ""}` : "";
  const lines = [`${def.label} ${pct(moved)}: ${past ? "past" : "within"} its noise (±${pct(noise, false)})${spreadText}.`];
  if (!past) return { lines, cause: "none", repetitions, past, real };
  let cause: Explanation["cause"] = "unknown";
  const ins = key === "instructions" ? null : ch("instructions"), cyc = key === "cycles" ? null : ch("cycles");
  if (ins !== null && Math.abs(ins) > 0.01) {
    cause = "code";
    lines.push(`Instructions ${pct(ins)}: the code does ${ins > 0 ? "more" : "less"} work.`);
  } else if (cyc !== null && Math.abs(cyc) > 0.02) {
    cause = "layout";
    // counts of events of the cache and memory sections, in the suite's order
    const misses = s.keys.filter(k => s.metric(k).min_events != null && ["cache", "memory"].includes(s.metric(k).section))
      .map(k => [k, ch(k)] as const).filter(([, v]) => v !== null && Math.abs(v) > 0.1);
    lines.push(`Same instructions, cycles ${pct(cyc)}: layout, caches or memory` +
      (misses.length ? ` (${misses.map(([k, v]) => `${s.metric(k).label} ${pct(v)}`).join(", ")})` : "") + ".");
  } else if (ins !== null || cyc !== null) {
    cause = "host";
    lines.push("Same instructions and cycles: the host (frequency, descheduling), not the code.");
  } else {
    lines.push("No counters to tell the code from the host.");
  }
  const offBefore = s.value(c, "off_cpu", before), offAfter = s.value(c, "off_cpu", after);
  if (offAfter !== null && offAfter - (offBefore ?? 0) > 0.1) {
    cause = "host";
    lines.push(`Off CPU ${pct(offAfter, false)} of the time (was ${pct(offBefore ?? 0, false)}): the host took the CPU.`);
  }
  return { lines, cause, repetitions, past, real };
}
