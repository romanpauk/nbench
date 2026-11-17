import type { Dataset, Entry, Gap, MetricDef, RawSuite, Run } from "./schema";

const SECTIONS = ["time", "cpu", "cache", "memory", "process", "other", "run"];
const UNKNOWN: MetricDef = { label: "", unit: "", better: null, section: "other", noise: null, abs_tol: 0, min_events: null, per_op: false, explain: null };
const STATISTIC = /_(noise|spread)$/;

/** A suite: its cases, the entries (variant × run) of its columns, and a
 *  column of numbers per metric, NaN where there is none. */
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
  private readonly raw: RawSuite;
  private readonly column = new Map<number, number>();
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
    raw.entries.forEach((e, i) => this.column.set(e, i));
    raw.cases.forEach((c, i) => this.caseIndex.set(c, i));
    for (const [c, col, message] of raw.errors) this.errors.set(c * raw.entries.length + col, message);
    this.keys = [...raw.keys].sort((a, b) =>
      (SECTIONS.indexOf(this.metric(a).section) - SECTIONS.indexOf(this.metric(b).section)) ||
      ((this.metric(a).order || 0) - (this.metric(b).order || 0)) || a.localeCompare(b));
  }

  /** What a key is in this suite: the suite's definition, else the runs'. */
  metric(key: string): MetricDef {
    return this.raw.metrics[key] || this.model.metrics[key] || { ...UNKNOWN, label: key };
  }
  /** The metrics shown: not bookkeeping, not statistics of another. */
  get shown(): string[] {
    return this.keys.filter(k => this.metric(k).section !== "run" && !STATISTIC.test(k));
  }
  index(name: string): number {
    return this.caseIndex.get(name) ?? -1;
  }
  has(entry: number): boolean {
    return this.column.has(entry);
  }
  value(c: number, key: string, entry: number | null): number | null {
    if (entry === null || c < 0) return null;
    const col = this.column.get(entry), values = this.raw.values[key] as Float64Array | undefined;
    if (col === undefined || !values) return null;
    const v = values[c * this.entries.length + col];
    return Number.isNaN(v) ? null : v;
  }
  /** Every repetition of a value, from the best by the primary metric. */
  reps(c: number, key: string, entry: number | null): Float64Array | null {
    if (entry === null || c < 0) return null;
    const col = this.column.get(entry), r = this.raw.reps[key];
    if (col === undefined || !r) return null;
    const offsets = r.offsets as Int32Array, i = c * this.entries.length + col;
    const lo = offsets[i], hi = offsets[i + 1];
    return hi > lo ? (r.values as Float64Array).subarray(lo, hi) : null;
  }
  error(c: number, entry: number): string | null {
    const col = this.column.get(entry);
    return col === undefined ? null : this.errors.get(c * this.entries.length + col) ?? null;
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
   *  the same machine (and branch) that shares a suite, full runs before quick. */
  previous(run: number): number | null {
    const r = this.runs[run];
    for (let p = run - 1; p >= 0; p--) {
      const q = this.runs[p];
      if (q.machine !== r.machine || (r.branch && q.branch && q.branch !== r.branch) || (q.quick && !r.quick)) continue;
      if (this.suites.some(s => this.entriesOf(s, p).length && this.entriesOf(s, run).length)) return p;
    }
    return null;
  }
}
