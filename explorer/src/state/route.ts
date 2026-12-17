//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { signal } from "@preact/signals";

// The selection lives in the address: every view is a function of it, so
// back, links and reloading all show the same thing.

export type Tab = "overview" | "cases" | "compare" | "runs";
export type Show = "abs" | "rel" | "both";

export interface Route {
  tab: Tab;
  run: string;          // a run's id; the latest full run when empty
  vs: string;           // "auto" (the previous run), "none", or a run's id
  machine: string;
  branch: string;
  last: number;
  quick: boolean;
  suite: string;
  case: string;
  metric: string;
  point: string;        // a run's id: the trend's selected point
  line: string;         // the trend line whose band is drawn
  show: Show;           // every number: its value, relative, or both
  along: string;
  of: string;
  dim: string;
  base: string;
  cmode: "base" | "norm"; // compare: relative to the baseline, or each to its run's reference first
  held: string;         // comma-separated; "" is the default
  gapSuite: string;
  gapMin: number;
  gapSort: "ratio" | "suite" | "case";
  gapPage: number;
  chKind: "worse" | "better" | "all";
  chPage: number;
  filter: string;
  sort: string;         // a table's sorted column: COLUMN:DIRECTION:TABLE (parts.tsx useSort)
}

export const DEFAULTS: Route = {
  tab: "overview", run: "", vs: "auto", machine: "", branch: "", last: 0, quick: false,
  suite: "", case: "", metric: "", point: "", line: "", show: "both", along: "", of: "",
  dim: "", base: "", cmode: "base", held: "", gapSuite: "", gapMin: 1.03, gapSort: "ratio", gapPage: 0,
  chKind: "worse", chPage: 0, filter: "", sort: "",
};

export function parse(hash: string): Route {
  const p = new URLSearchParams(hash.replace(/^#/, ""));
  const r: Route = { ...DEFAULTS };
  for (const [k, v] of p) {
    if (!(k in DEFAULTS)) continue;
    const d = DEFAULTS[k as keyof Route];
    (r as unknown as Record<string, unknown>)[k] = typeof d === "number" ? Number(v) || d : typeof d === "boolean" ? v === "1" : v;
  }
  return r;
}

export function format(r: Route): string {
  const p = new URLSearchParams();
  for (const k of Object.keys(DEFAULTS) as (keyof Route)[]) {
    if (r[k] === DEFAULTS[k] || r[k] === "") continue;
    p.set(k, typeof r[k] === "boolean" ? "1" : String(r[k]));
  }
  return "#" + p.toString();
}

export const route = signal<Route>(parse(typeof location === "undefined" ? "" : location.hash));

/** A new selection, a history entry of its own: back shows the view before
 *  it. `replace` changes the current entry instead (one entry for what is
 *  typed into a field). A selection that changes nothing makes none. */
export function navigate(changes: Partial<Route>, replace = false) {
  const before = format(route.value);
  route.value = { ...route.value, ...changes };
  const hash = format(route.value);
  if (hash === before) return;
  try {
    if (replace) history.replaceState(null, "", hash);
    else history.pushState(null, "", hash);
  } catch {
    // a page opened from a file in some browsers keeps no history: the view still changes
  }
}

if (typeof window !== "undefined") window.addEventListener("popstate", () => { route.value = parse(location.hash); });
