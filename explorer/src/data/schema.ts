//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// The packed dataset, as python/nbench/report/dataset.py writes it.

/** The version of the data this page reads (dataset.py SCHEMA; a Python test
 *  checks they agree). Fields added keep it, and the page takes them as
 *  optional: data packed before them lacks them. A change of shape raises it. */
export const SCHEMA = 3;

export interface MetricDef {
  label: string;
  unit: string;
  better: "lower" | "higher" | null;
  section: string;
  noise: number | null;
  abs_tol: number;
  /** for a count of events: fewer over a run is no difference */
  min_events?: number | null;
  /** a count per operation (min_events is converted by the case's operations) */
  per_op?: boolean;
  explain: number | null;
  order?: number;
}

export interface VariantInfo {
  artifact: string;
  sha256: string;
  package: string;
  values: Record<string, string>;
}

export interface Run {
  id: string;
  label: string;
  date: string;
  commit: string;
  dirty: boolean;
  branch: string;
  machine: string;
  cpu: string;
  kernel: string;
  cpus: string;
  quick: boolean;
  filter: string;
  tags: Record<string, string>;
  reference: string;
  threshold: number;
  repetitions: number | null;
  min_time: string | null;
  serial: boolean;
  href: string;
  /** the commit's page in its repository; "" or absent: none known */
  commit_url?: string;
  /** what it was asked to run (python/nbench/model.py covers); null or absent:
   *  recorded before runs kept it */
  selection?: Selection | null;
  /** whether its cases ran the iterations of the run it is compared with,
   *  so that a case of other iterations is not compared per operation;
   *  absent: packed before */
  counts_kept?: boolean;
  /** whether it was the run of a gate that failed (--fail-on): never the
   *  run another is compared with by default; absent: packed before */
  failed_gate?: boolean;
  variants: Record<string, VariantInfo>;
  order: string[];
}

/** What a run was asked to run: the suites (-s) and cases (-f) it was
 *  given, quick or full, its variants. */
export interface Selection {
  suites: string;
  filter: string;
  quick: boolean;
  variants: string[];
}

/** A variant in a run, with its dimensions. */
export interface Entry {
  run: number;
  name: string;
  dims: Record<string, string>;
  /** the entry it is compared with (python/nbench/model.py decides); absent in
   *  data packed before it was given */
  ref?: number | null;
}

export interface Blob {
  blob: number;
}

export interface RawSuite {
  name: string;
  title: string;
  description: string;
  kind: string;
  primary: string | null;
  cases: string[];
  groups: string[];
  threads: number[];
  params: Record<string, string>[];
  /** the entries of its results, each with a frame of cells (a case
   *  under the entry), consecutive and by case */
  entries: number[];
  /** where each entry's cells start (entries + 1) */
  frames: Blob | Int32Array;
  /** each cell's case */
  cell_case: Blob | Int32Array;
  metrics: Record<string, MetricDef>;
  keys: string[];
  /** per key: the cells that have it (absent: every cell), ascending, and
   *  their values */
  values: Record<string, { cells?: Blob | Int32Array; values: Blob | Float64Array }>;
  /** per key: the cells that kept every repetition, and each one's slice
   *  (offsets, cells + 1) of the values */
  reps: Record<string, { cells: Blob | Int32Array; offsets: Blob | Int32Array; values: Blob | Float64Array }>;
  /** [cell, message] */
  errors: [number, string][];
}

export interface Gap {
  run: number;
  suite: string;
  case: string;
  ratio: number | null;
  ref: number;
  who: number;
  ours: number;
  theirs: number;
  reasons: string[];
}

export interface Dataset {
  schema: number;
  project: string;
  back: string;
  runs: Run[];
  entries: Entry[];
  dims: string[];
  run_dims: string[];
  metrics: Record<string, MetricDef>;
  suites: RawSuite[];
  gaps: Gap[];
  disagreements: { run: number; suite: string; case: string; key: string; values: Record<string, number[]> }[];
  skipped: { run: number; suite: string; case: string; variant: string; reason: string }[];
  /** i32d: integers kept as the differences between them, to be added up */
  blobs?: { offset: number; length: number; type: "f64" | "i32" | "i32d" }[];
}
