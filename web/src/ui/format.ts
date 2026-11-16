// How numbers read: three significant digits, ratios with ×, heat by which
// way is better.

export function sig(x: number | null | undefined, d = 3): string {
  if (x === null || x === undefined || !Number.isFinite(x)) return "–";
  if (x === 0) return "0";
  const a = Math.abs(x);
  if (a >= 1e6) return x.toExponential(d - 1).replace("e+", "e");
  if (a >= 1000) return Math.round(x).toLocaleString("en-US");
  return String(Number(x.toPrecision(d)));
}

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
