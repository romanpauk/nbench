//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// How numbers read: a metric's values in a unit of their size, one scale
// for all shown side by side; ratios with ×; heat by which way is better.

/** Three significant digits, for what has no unit (ratios). */
export function sig(x: number | null | undefined, d = 3): string {
  if (x === null || x === undefined || !Number.isFinite(x)) return "–";
  if (x === 0) return "0";
  const a = Math.abs(x);
  if (a >= 1000) return grouped(x.toFixed(0));
  return String(Number(x.toPrecision(d)));
}

// The scale of a metric's numbers: python/nbench/scale.py, which says how, has the
// same rules (test/vectors.json holds its answers).
const FAMILIES: Record<string, [string, number][]> = {
  time: [["ns", 1], ["µs", 1e3], ["ms", 1e6], ["s", 1e9]],
  binary: [["B", 1], ["KiB", 2 ** 10], ["MiB", 2 ** 20], ["GiB", 2 ** 30], ["TiB", 2 ** 40]],
  decimal: [["B", 1], ["kB", 1e3], ["MB", 1e6], ["GB", 1e9], ["TB", 1e12]],
  count: [["", 1], ["k", 1e3], ["M", 1e6], ["G", 1e9], ["T", 1e12]],
  fixed: [["", 1]],
};
const UNITS: Record<string, [string, number]> = {
  ns: ["time", 0], us: ["time", 1], "µs": ["time", 1], ms: ["time", 2], s: ["time", 3],
  B: ["binary", 0], KiB: ["binary", 1], MiB: ["binary", 2], GiB: ["binary", 3], TiB: ["binary", 4],
  kB: ["decimal", 1], KB: ["decimal", 1], MB: ["decimal", 2], GB: ["decimal", 3], TB: ["decimal", 4],
  // a count recorded in thousands, millions: "M guest instructions/s"
  k: ["count", 1], K: ["count", 1], M: ["count", 2], G: ["count", 3], T: ["count", 4],
};
const FIXED = new Set(["%", "×", "x"]);
const MAX_DECIMALS = 6;

function family(unit: string): [string, number, string] {
  const m = /^([^/ ]*)(.*)$/.exec(unit)!;
  const known = Object.hasOwn(UNITS, m[1]) ? UNITS[m[1]] : undefined;
  if (known) return [known[0], known[1], m[2]];
  return [FIXED.has(unit) ? "fixed" : "count", 0, unit];
}

function unitOf(name: string, step: number, rest: string): string {
  const prefix = FAMILIES[name][step][0];
  if (!prefix || !rest || rest.startsWith("/") || rest.startsWith(" ")) return (prefix + rest).trim();
  return `${prefix} ${rest}`;
}

const digitsOf = (v: number) => Math.floor(Math.log10(v)) + 1;

function grouped(text: string): string {
  const sign = text.startsWith("-") ? "-" : "";
  const [whole, part] = text.replace(/^-/, "").split(".");
  return sign + whole.replace(/\B(?=(\d{3})+$)/g, ",") + (part ? "." + part : "");
}

/** How numbers of one kind are shown: in `unit`, each divided by `factor`,
 *  with `decimals` decimals. */
export interface Scale { unit: string; factor: number; decimals: number; digits: number }

/** The scale of numbers shown together (a column, a chart, a row),
 *  recorded in `unit`: the median between 1 and 1000 (1024 in KiB..),
 *  shown to `digits` significant digits. */
export function scaleOf(unit: string, values: Iterable<number | null | undefined>, digits = 3): Scale {
  const [name, at, rest] = family(unit);
  const steps = FAMILIES[name], size = steps[at][1];
  const present: number[] = [];
  for (const x of values) if (x !== null && x !== undefined && Number.isFinite(x) && x !== 0) present.push(Math.abs(x));
  if (!present.length) return { unit: unitOf(name, at, rest), factor: 1, decimals: 0, digits };
  present.sort((a, b) => a - b);
  const middle = present[Math.floor((present.length - 1) / 2)] * size;
  let step = 0;
  steps.forEach(([, s], i) => { if (s <= middle) step = i; });
  const factor = steps[step][1] / size;
  const decimals = present.every(x => Number.isInteger(x / factor)) ? 0
    : Math.min(MAX_DECIMALS, Math.max(0, digits - digitsOf(middle / steps[step][1])));
  return { unit: unitOf(name, step, rest), factor, decimals, digits };
}

/** A number on a scale, without the unit. */
export function num(x: number | null | undefined, s: Scale): string {
  if (x === null || x === undefined || !Number.isFinite(x)) return "–";
  if (x === 0) return "0";
  const y = x / s.factor;
  // one digit more than asked at most: a number far above the others drops its decimals
  let out = y.toFixed(Math.min(s.decimals, Math.max(0, s.digits + 1 - digitsOf(Math.abs(y)))));
  // too small for the scale's decimals: its two first digits
  if (Number(out) === 0) out = y.toFixed(Math.min(MAX_DECIMALS * 2, 2 - digitsOf(Math.abs(y))));
  return grouped(out);
}

/** A number on a scale, with its unit. */
export function withUnit(x: number | null | undefined, s: Scale): string {
  const t = num(x, s);
  return s.unit && t !== "–" ? `${t} ${s.unit}` : t;
}

/** An axis tick, already on its scale: as many digits as the tick has. */
export function tick(x: number): string {
  const y = Number(x.toPrecision(6));
  return Math.abs(y) >= 1000 ? grouped(String(y)) : String(y);
}

/** One number alone, with its unit. */
export const quantity = (x: number | null | undefined, unit: string, digits = 3) => withUnit(x, scaleOf(unit, [x], digits));

export const ratioText = (r: number | null) => (r === null || Number.isNaN(r) ? "–" : r === Infinity ? "∞" : r === 0 ? "0" : sig(r) + "×");

/** The class and style of a cell that shows a ratio: green where better
 *  than 1 by the metric's direction, red where worse, deeper further off. */
export function heat(r: number | null, better: "lower" | "higher" | null, tol = 0.03): { class: string; style?: string } {
  if (!better || r === null || Number.isNaN(r) || r < 0 || Math.abs(r - 1) <= tol) return { class: "num" };
  const good = better === "higher" ? r > 1 : r < 1;
  const depth = Number.isFinite(r) && r > 0 ? Math.min(55, Math.abs(Math.log2(r)) * 38) : 55;
  return { class: `num heat ${good ? "good" : "bad"}`, style: `--p:${Math.max(8, depth).toFixed(0)}` };
}

export const PALETTE = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)", "var(--s7)", "var(--s8)"];
