//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { median, worseBy } from "./stats";

export interface Band {
  lo: (number | null)[];
  hi: (number | null)[];
  steps: { at: number; dir: "up" | "down"; worse: boolean | null }[];
}

/** The noise band of a series: at each point, the median of up to `window`
 *  earlier points, give or take the larger of the metric's noise and their
 *  own spread; a point out of it is a step. */
export function band(points: (number | null)[], spreads: (number | null)[], noise: number, absTol: number,
                     better: "lower" | "higher" | null, window = 5): Band {
  const lo: (number | null)[] = [], hi: (number | null)[] = [], steps: Band["steps"] = [];
  for (let j = 0; j < points.length; j++) {
    const before = points.slice(Math.max(0, j - window), j).filter((x): x is number => x !== null);
    if (!before.length) { lo.push(null); hi.push(null); continue; }
    const base = median(before)!;
    const spread = median(spreads.slice(Math.max(0, j - window), j).filter((x): x is number => x !== null)) ?? 0;
    const tol = Math.max(noise, spread);
    lo.push(base * (1 - tol));
    hi.push(base * (1 + tol));
    const v = points[j];
    if (v !== null && (v < base * (1 - tol) || v > base * (1 + tol)) && Math.abs(v - base) > absTol) {
      steps.push({ at: j, dir: v > base ? "up" : "down", worse: better ? worseBy(v, base, better) > 0 : null });
    }
  }
  return { lo, hi, steps };
}
