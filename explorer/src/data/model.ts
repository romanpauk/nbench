//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import type { Dataset, Entry, Gap, MetricDef, RawSuite, Run } from "./schema";

const SECTIONS = ["time", "cpu", "cache", "memory", "process", "other", "run"];
const UNKNOWN: MetricDef = { label: "", unit: "", better: null, section: "other", noise: null, abs_tol: 0, min_events: null, per_op: false, explain: null };
const STATISTIC = /_(noise|spread)$/;

/** Whether a run asked for every case another asks for (the same suite
 *  and case filters, or none; full if the other is; every variant of the
 *  other's); null when either was packed without its selection
 *  (python/nbench/model.py covers). */
export function covers(earlier: Run, later: Run): boolean | null {
  const a = earlier.selection, b = later.selection;
  if (!a || !b) return null;
  return (!a.suites || a.suites === b.suites) && (!a.filter || a.filter === b.filter)
    && (!a.quick || b.quick) && b.variants.every(v => a.variants.includes(v));
}

/** Where x is in a sorted array between lo and hi, or -1. */
function find(sorted: Int32Array, x: number, lo = 0, hi = sorted.length): number {
  const end = hi;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (sorted[mid] < x) lo = mid + 1;
    else hi = mid;
  }
  return lo < end && sorted[lo] === x ? lo : -1;
}

/** A suite: its cases and each case's results under each entry, compact as
 *  python/nbench/model.py holds them: each entry's cells (a case under the entry)
 *  consecutive and by case, each metric a sparse column of the cells that
 *  have it. */
export class Suite {
  readonly name: string;
  readonly title: string;
  readonly description: string;
  readonly primary: string | null;
  readonly cases: string[];
  readonly groups: string[];
  readonly threads: number[];
  readonly params: Record<string, string>[];
  readonly entries: number[];
  readonly keys: string[];
  readonly shown: string[];
  private readonly raw: RawSuite;
  private readonly frame = new Map<number, [number, number]>();
  private readonly cellCase: Int32Array;
  private readonly caseIndex = new Map<string, number>();
  private readonly errors = new Map<number, string>();
  private readonly model: Model;

  constructor(raw: RawSuite, model: Model) {
    this.raw = raw;
    this.model = model;
    this.name = raw.name;
    this.title = raw.title || raw.name;
    this.description = raw.description || "";
    this.primary = raw.primary;
    this.cases = raw.cases;
    this.groups = raw.groups;
    this.threads = raw.threads;
    this.params = raw.params;
    this.entries = raw.entries;
    this.cellCase = raw.cell_case as Int32Array;
    const frames = raw.frames as Int32Array;
    raw.entries.forEach((e, k) => this.frame.set(e, [frames[k], frames[k + 1]]));
    raw.cases.forEach((c, i) => this.caseIndex.set(c, i));
    for (const [cell, message] of raw.errors) this.errors.set(cell, message);
    this.keys = [...raw.keys].sort((a, b) =>
      (SECTIONS.indexOf(this.metric(a).section) - SECTIONS.indexOf(this.metric(b).section)) ||
      ((this.metric(a).order || 0) - (this.metric(b).order || 0)) || a.localeCompare(b));
    this.shown = this.keys.filter(k => this.metric(k).section !== "run" && !STATISTIC.test(k));
  }

  /** What a key is in this suite: the suite's definition, else the runs'. */
  metric(key: string): MetricDef {
    return this.raw.metrics[key] || this.model.metrics[key] || { ...UNKNOWN, label: key };
  }
  index(name: string): number {
    return this.caseIndex.get(name) ?? -1;
  }
  has(entry: number): boolean {
    return this.frame.has(entry);
  }
  /** The cell of a case under an entry, or -1. */
  private cell(c: number, entry: number | null): number {
    if (entry === null || c < 0) return -1;
    const f = this.frame.get(entry);
    return f ? find(this.cellCase, c, f[0], f[1]) : -1;
  }
  value(c: number, key: string, entry: number | null): number | null {
    const column = this.raw.values[key];
    if (!column) return null;
    const cell = this.cell(c, entry);
    if (cell < 0) return null;
    const at = column.cells ? find(column.cells as Int32Array, cell) : cell;
    return at < 0 ? null : (column.values as Float64Array)[at];
  }
  /** Every repetition of a value, from the best by the primary metric. */
  reps(c: number, key: string, entry: number | null): Float64Array | null {
    const r = this.raw.reps[key];
    if (!r) return null;
    const cell = this.cell(c, entry), at = cell < 0 ? -1 : find(r.cells as Int32Array, cell);
    if (at < 0) return null;
    const offsets = r.offsets as Int32Array;
    return (r.values as Float64Array).subarray(offsets[at], offsets[at + 1]);
  }
  /** Whether a case has a result (values or an error) under an entry. */
  holds(c: number, entry: number): boolean {
    return this.cell(c, entry) >= 0;
  }
  error(c: number, entry: number): string | null {
    if (!this.errors.size) return null;
    return this.errors.get(this.cell(c, entry)) ?? null;
  }
  /** Whether a case has anything (a value or an error) under one of the entries. */
  ran(c: number, entries: number[]): boolean {
    return entries.some(e => this.error(c, e) !== null || this.shown.some(k => this.value(c, k, e) !== null));
  }
  /** The parameters that vary among the cases. */
  get varying(): string[] {
    const seen = new Map<string, Set<string>>();
    for (const p of this.params) for (const [k, v] of Object.entries(p)) (seen.get(k) ?? seen.set(k, new Set()).get(k)!).add(v);
    return [...seen].filter(([, v]) => v.size > 1).map(([k]) => k);
  }
}

/** The dataset, indexed. */
export class Model {
  readonly project: string;
  readonly back: string;
  readonly runs: Run[];
  readonly entries: Entry[];
  readonly dims: string[];
  readonly runDims: string[];
  readonly metrics: Record<string, MetricDef>;
  readonly suites: Suite[];
  readonly byRun: number[][];
  readonly data: Dataset;

  constructor(data: Dataset) {
    this.data = data;
    this.project = data.project;
    this.back = data.back;
    this.runs = data.runs;
    this.entries = data.entries;
    this.dims = data.dims;
    this.runDims = data.run_dims;
    this.metrics = data.metrics;
    this.byRun = data.runs.map(() => []);
    data.entries.forEach((e, i) => this.byRun[e.run].push(i));
    this.suites = data.suites.map(s => new Suite(s, this));
  }

  suite(name: string): Suite | undefined {
    return this.suites.find(s => s.name === name);
  }
  label(entry: number): string {
    return this.entries[entry].name;
  }
  /** The entry of a variant's name in a run. */
  entryIn(run: number, name: string): number | null {
    return this.byRun[run].find(e => this.entries[e].name === name) ?? null;
  }
  /** The page of a commit ("abc1234", or "abc1234+" of a dirty tree): a
   *  run's of that commit; null when none is known. */
  commitUrl(commit: string): string | null {
    const bare = commit.replace(/\+$/, "");
    const run = [...this.runs].reverse().find(r => r.commit === bare && r.commit_url);
    return run?.commit_url || null;
  }
  /** A suite's entries in a run. */
  entriesOf(s: Suite, run: number): number[] {
    return this.byRun[run].filter(e => s.has(e));
  }
  /** The reference of an entry: its run's reference, in the entry's matrix cell. */
  reference(entry: number): number | null {
    const en = this.entries[entry], run = this.runs[en.run];
    if (en.ref !== undefined) return en.ref;
    const exact = this.entryIn(en.run, run.reference);
    if (exact !== null) return exact;
    return this.entryIn(en.run, run.reference + en.name.slice((en.dims.variant || "").length));
  }
  dim(entry: number, d: string): string {
    return d === "run" ? this.runs[this.entries[entry].run].label : this.entries[entry].dims[d] ?? "";
  }
  gapsOf(run: number): Gap[] {
    return this.data.gaps.filter(g => g.run === run);
  }
  /** The run a run is compared with by default: the latest earlier one on
   *  the same machine (and branch) that shares a suite, full runs before
   *  quick, not a failed gate's; of those, the latest whose selection covers
   *  the run's, else the latest (python/nbench/model.py previous_of). */
  previous(run: number): number | null {
    const r = this.runs[run];
    let found: number | null = null;
    for (let p = run - 1; p >= 0; p--) {
      const q = this.runs[p];
      if (q.failed_gate || q.machine !== r.machine || (r.branch && q.branch && q.branch !== r.branch) || (q.quick && !r.quick)) continue;
      if (!this.suites.some(s => this.entriesOf(s, p).length && this.entriesOf(s, run).length)) continue;
      if (covers(q, r)) return p;
      if (found === null) found = p;
    }
    return found;
  }
}
