//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import type { Model, Suite } from "../data/model";
import { changes, failed, tolerance } from "./changes";

export interface Flags {
  gap?: boolean;
  worse?: boolean;
  better?: boolean;
  noisy?: boolean;
  host?: boolean;
  error?: boolean;
}

/** The flags in the order they show, each with what it means. */
export const FLAGS: [keyof Flags, string][] = [
  ["gap", "the reference is behind another variant"],
  ["worse", "worse than the run compared with"],
  ["better", "better than the run compared with"],
  ["noisy", "its repetitions spread widely"],
  ["host", "off CPU a quarter of its time: the host took it"],
  ["error", "failed"],
];

/** What stands out about the cases of a run, against another run. */
export class FlagIndex {
  private readonly cache = new Map<string, Flags>();
  private readonly gaps = new Set<string>();

  constructor(private readonly m: Model, private readonly run: number, private readonly vs: number | null) {
    for (const g of m.gapsOf(run)) this.gaps.add(`${g.suite}\u0000${g.case}`);
  }

  of(s: Suite, c: number): Flags {
    const key = `${s.name}\u0000${c}`;
    let f = this.cache.get(key);
    if (f) return f;
    f = {};
    const name = s.cases[c], p = s.primary, entries = this.m.entriesOf(s, this.run);
    if (this.gaps.has(`${s.name}\u0000${name}`)) f.gap = true;
    if (this.vs !== null && p) {
      const ch = changes(this.m, s, c, this.run, this.vs, [p]);
      if (ch.some(x => x.verdict === "worse") || failed(this.m, s, c, this.run, this.vs).length) f.worse = true;
      else if (ch.some(x => x.verdict === "better")) f.better = true;
    }
    for (const e of entries) {
      if (s.error(c, e) !== null) f.error = true;
      const spread = p ? s.value(c, p + "_spread", e) : null;
      if (p && spread !== null && spread > Math.max(0.1, 2 * tolerance(this.m, s, p, this.run))) f.noisy = true;
      const off = s.value(c, "off_cpu", e), threads = Number(s.params[c]?.threads ?? s.threads[c] ?? 1);
      if (off !== null && off > 0.25 && threads <= 1) f.host = true;
    }
    this.cache.set(key, f);
    return f;
  }

  /** How many cases of a suite have each flag. */
  count(s: Suite, cases: number[]): Partial<Record<keyof Flags, number>> {
    const out: Partial<Record<keyof Flags, number>> = {};
    for (const c of cases) for (const k of Object.keys(this.of(s, c)) as (keyof Flags)[]) out[k] = (out[k] ?? 0) + 1;
    return out;
  }
}
