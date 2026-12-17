//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// Numbers of a few values: medians, spreads, geometric means, ratios.

export function median(xs: ArrayLike<number>): number | null {
  const s = Array.from(xs).sort((a, b) => a - b);
  if (!s.length) return null;
  return s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
}

/** The worst against the best of repetitions, as a fraction (0.1 = 10%). */
export function spread(xs: ArrayLike<number>): number | null {
  const s = Array.from(xs);
  if (s.length < 2) return null;
  const lo = Math.min(...s), hi = Math.max(...s);
  return lo > 0 ? hi / lo - 1 : null;
}

export function gmean(xs: (number | null)[]): number | null {
  const ok = xs.filter((x): x is number => x !== null && x > 0 && Number.isFinite(x));
  return ok.length ? Math.exp(ok.reduce((a, x) => a + Math.log(x), 0) / ok.length) : null;
}

export function ratio(v: number | null, r: number | null): number | null {
  if (v === null || r === null) return null;
  if (r === 0) return v === 0 ? 1 : null;
  return v / r;
}

/** How much worse a value is than another, as a fraction, which way is better. */
export function worseBy(v: number, best: number, better: "lower" | "higher" | null): number {
  if (better === "higher") return v ? best / v - 1 : Infinity;
  return best ? v / best - 1 : v === best ? 0 : Infinity;
}

export function change(was: number | null, now: number | null): number | null {
  return was === null || now === null || was === 0 ? null : now / was - 1;
}
