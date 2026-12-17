//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { unpack } from "../src/data/load";
import { Model } from "../src/data/model";
import type { Dataset } from "../src/data/schema";
import { along, pivot, varying } from "../src/analysis/compare";
import { changes, floor } from "../src/analysis/changes";
import { explain } from "../src/analysis/explain";
import { FlagIndex } from "../src/analysis/flags";
import { band } from "../src/analysis/noise";
import { latestFull, latestWith } from "../src/state/view";
import { sortRows } from "../src/ui/parts";

const FIXTURES = new URL("../public/fixtures/", import.meta.url);
const load = async (name: string) => new Model(await unpack(readFileSync(new URL(name, FIXTURES), "utf8")));

/** A dataset of one suite, two runs of two variants, by hand. */
function small(values: Record<string, number[]>, reps?: Record<string, number[][]>): Model {
  const run = (i: number) => ({ id: `r${i}`, label: `run ${i}`, date: `2026-11-1${i} 10:00`, commit: `c${i}`, dirty: false, branch: "main",
    machine: "box", cpu: "", kernel: "", cpus: "", quick: false, filter: "", tags: {}, reference: "a", threshold: 0.03,
    repetitions: 3, min_time: "0.1s", serial: false, href: "", variants: {}, order: ["a", "b"] });
  const entries = [0, 1].flatMap(r => ["a", "b"].map(n => ({ run: r, name: n, dims: { variant: n, machine: "box", branch: "main", commit: `c${r}` } })));
  const cells = 4; // one case, four entries
  const data: Dataset = {
    schema: 3, project: "t", back: "", runs: [run(0), run(1)], entries, dims: ["variant", "machine", "branch", "commit"],
    run_dims: ["machine", "branch", "commit"], metrics: {}, gaps: [], disagreements: [], skipped: [],
    suites: [{ name: "s", title: "S", description: "", kind: "native", primary: "ns_per_op", cases: ["x"], groups: ["x"], threads: [1],
      // one case: each entry's frame is one cell, cell k of entry k
      params: [{ size: "16" }], entries: [0, 1, 2, 3], keys: Object.keys(values),
      frames: Int32Array.from([0, 1, 2, 3, 4]), cell_case: Int32Array.from([0, 0, 0, 0]),
      metrics: { ns_per_op: { label: "Time", unit: "ns/op", better: "lower", section: "time", noise: 0.03, abs_tol: 0, explain: null },
        instructions: { label: "Instructions", unit: "/op", better: "lower", section: "cpu", noise: 0.01, abs_tol: 0, explain: 2 },
        cycles: { label: "Cycles", unit: "/op", better: "lower", section: "cpu", noise: 0.03, abs_tol: 0, explain: 2 },
        minor_faults: { label: "Page faults", unit: "/op", better: "lower", section: "memory", noise: null, abs_tol: 0, min_events: 10, per_op: true, explain: 0.001 },
        operations: { label: "Operations", unit: "", better: null, section: "run", noise: null, abs_tol: 0, explain: null } },
      values: Object.fromEntries(Object.entries(values).map(([k, v]) => {
        const had = v.slice(0, cells).map((x, cell) => [cell, x]).filter(([, x]) => !Number.isNaN(x));
        return [k, { cells: Int32Array.from(had.map(([cell]) => cell)), values: Float64Array.from(had.map(([, x]) => x)) }];
      })),
      reps: Object.fromEntries(Object.entries(reps ?? {}).map(([k, rs]) => {
        const offsets = [0], kept: number[] = []; const flat: number[] = [];
        rs.forEach((r, cell) => { if (r.length) { kept.push(cell); flat.push(...r); offsets.push(flat.length); } });
        return [k, { cells: Int32Array.from(kept), offsets: Int32Array.from(offsets), values: Float64Array.from(flat) }];
      })), errors: [] }],
  };
  return new Model(data);
}

describe("fixtures", () => {
  for (const name of readdirSync(FIXTURES).filter(f => f.endsWith(".b64"))) {
    it(`${name} unpacks into suites with values`, async () => {
      const m = await load(name);
      expect(m.suites.length).toBeGreaterThan(0);
      for (const s of m.suites) {
        expect(s.cases.length).toBe(s.params.length);
        const run = m.runs.length - 1;
        const entries = m.entriesOf(s, run);
        if (!entries.length) continue;
        expect(s.cases.some((_, c) => s.ran(c, entries))).toBe(true);
      }
    });
  }

  it("keeps sub-cases, parameters and repetitions", async () => {
    const m = await load("single.b64");
    const latency = m.suite("latency")!;
    const mix = latency.index("latency/mix");
    expect(mix).toBeGreaterThanOrEqual(0);
    expect(latency.value(mix, "p50_ns", m.entriesOf(latency, 0)[0])).toBeGreaterThan(0);
    const work = m.suite("work")!;
    expect(work.params[work.index("sum/4096")]).toEqual({ workload: "sum", words: "4096" });
    expect(work.varying).toContain("words");
  });

  it("pivots by machine across runs, holding the variant", async () => {
    const m = await load("example.b64");
    const s = m.suite("cases") ?? m.suites[0];
    const entries = m.entries.map((_, i) => i).filter(e => s.has(e));
    expect(varying(m, entries)).toContain("machine");
    const p = pivot(m, s, s.primary!, entries, "machine", m.runs[0].machine, new Set(["variant"]), "norm");
    expect(p.rows.length).toBeGreaterThan(0);
    expect(p.machines).toBeGreaterThan(1);
  });

  it("flags the gaps report.md lists", async () => {
    const m = await load("nalloc.b64");
    const run = m.runs.length - 1, flags = new FlagIndex(m, run, m.previous(run));
    for (const g of m.gapsOf(run)) expect(flags.of(m.suite(g.suite)!, m.suite(g.suite)!.index(g.case)).gap).toBe(true);
  });
});

describe("analysis", () => {
  it("finds changes past the noise, by variant", () => {
    // entries: run 0 a, run 0 b, run 1 a, run 1 b
    const m = small({ ns_per_op: [10, 12, 10.1, 15], instructions: [50, 60, 50, 60] });
    const s = m.suites[0];
    const found = changes(m, s, 0, 1, 0);
    expect(found.map(f => [m.label(f.entry), f.key, f.verdict])).toEqual([["b", "ns_per_op", "worse"]]);
  });

  it("counts no difference of a few events over a run", () => {
    // a million operations: 3 page faults more are none, 50 are
    const m = small({ ns_per_op: [10, 10, 10, 10], operations: [1e6, 1e6, 1e6, 1e6], minor_faults: [0, 0, 3e-6, 5e-5] });
    const found = changes(m, m.suites[0], 0, 1, 0);
    expect(found.map(f => [m.label(f.entry), f.key])).toEqual([["b", "minor_faults"]]);
    expect(floor(m.suites[0], 0, "minor_faults", 0, 2)).toBeCloseTo(1e-5);
  });

  it("tells code from layout from the host", () => {
    const code = small({ ns_per_op: [10, 0, 12, 0], instructions: [50, 0, 60, 0], cycles: [30, 0, 36, 0] });
    expect(explain(code, code.suites[0], 0, 0, 2, "ns_per_op").cause).toBe("code");
    const layout = small({ ns_per_op: [10, 0, 12, 0], instructions: [50, 0, 50, 0], cycles: [30, 0, 36, 0] });
    expect(explain(layout, layout.suites[0], 0, 0, 2, "ns_per_op").cause).toBe("layout");
    const host = small({ ns_per_op: [10, 0, 12, 0], instructions: [50, 0, 50, 0], cycles: [30, 0, 30, 0] });
    const why = explain(host, host.suites[0], 0, 0, 2, "ns_per_op");
    expect(why.cause).toBe("host");
    expect(why.lines[0]).toContain("+20%");
  });

  it("keeps every repetition of a value", () => {
    const m = small({ ns_per_op: [10, 12, 10, 12] }, { ns_per_op: [[10, 11, 13], [12, 12.5], [], [12]] });
    expect(Array.from(m.suites[0].reps(0, "ns_per_op", 0)!)).toEqual([10, 11, 13]);
    expect(m.suites[0].reps(0, "ns_per_op", 2)).toBeNull();
  });

  it("marks a step out of the noise band", () => {
    const b = band([10, 10.1, 9.9, 10, 12, 12.1], [0.01, 0.01, 0.01, 0.01, 0.01, 0.01], 0.03, 0, "lower");
    expect(b.lo[0]).toBeNull();
    expect(b.steps.map(x => [x.at, x.dir, x.worse])).toEqual([[4, "up", true], [5, "up", true]]);
  });

  it("lays cases along a parameter", () => {
    const m = small({ ns_per_op: [1, 1, 1, 1] });
    expect(along(m.suites[0], "size").values).toEqual(["16"]);
  });
});

describe("the run shown", () => {
  it("is the latest full run, or the latest that has the chosen suite and case", async () => {
    const m = await load("example.b64");
    const full = latestFull(m);
    expect(m.runs[full].quick).toBe(false);
    expect(latestWith(m, m.suite("cases"), "hash")).toBe(full);
    // the work suite ran only in the last, quick, run
    const work = m.suite("work")!;
    const R = latestWith(m, work, "hash");
    expect(m.entriesOf(work, R).length).toBeGreaterThan(0);
    expect(work.ran(work.index("hash"), m.entriesOf(work, R))).toBe(true);
  });

  it("has every repetition of a recent run", async () => {
    const m = await load("example.b64"), s = m.suite("work")!;
    const R = latestWith(m, s, "hash"), e = m.entriesOf(s, R)[0];
    expect(s.reps(s.index("hash"), "ns_per_op", e)?.length).toBe(m.runs[R].repetitions);
  });
});

describe("a variant that did not run a case", () => {
  it("has no value of it, not the next entry's", () => {
    // entry A ran only case a, entry B only case b: their frames are cells 0 and 1
    const m = small({ ns_per_op: [10, 20, 30, 40] });
    const raw = m.data.suites[0];
    m.data.entries.splice(2);
    const data: Dataset = { ...m.data, runs: m.data.runs.slice(0, 1), suites: [{ ...raw, cases: ["a", "b"], groups: ["", ""], threads: [1, 1],
      params: [{}, {}], entries: [0, 1], frames: Int32Array.from([0, 1, 2]), cell_case: Int32Array.from([0, 1]),
      values: { ns_per_op: { values: Float64Array.from([10, 20]) } }, reps: {} }] };
    const two = new Model(data), s = two.suites[0], [a, b] = [s.index("a"), s.index("b")];
    expect([s.value(a, "ns_per_op", 0), s.value(b, "ns_per_op", 1)]).toEqual([10, 20]);
    expect([s.value(b, "ns_per_op", 0), s.value(a, "ns_per_op", 1)]).toEqual([null, null]);
    expect([s.holds(b, 0), s.ran(b, [0]), s.ran(b, [0, 1])]).toEqual([false, false, true]);
  });
});

describe("sorting a table", () => {
  const rows = [{ n: "b", x: 2 }, { n: "a", x: null }, { n: "c", x: 0.5 }, { n: "d", x: NaN }, { n: "e", x: 1 }];
  const key = (r: { n: string; x: number | null }, col: number) => (col === -1 ? r.n : r.x);
  it("orders numbers either way, with the empty ones last", () => {
    expect(sortRows(rows, { col: 0, dir: 1, scope: "" }, key).map(r => r.n)).toEqual(["c", "e", "b", "a", "d"]);
    expect(sortRows(rows, { col: 0, dir: -1, scope: "" }, key).map(r => r.n)).toEqual(["b", "e", "c", "a", "d"]);
  });
  it("orders names as text, and leaves an unsorted table be", () => {
    expect(sortRows(rows, { col: -1, dir: -1, scope: "" }, key).map(r => r.n)).toEqual(["e", "d", "c", "b", "a"]);
    expect(sortRows(rows, { col: null, dir: 1, scope: "" }, key)).toBe(rows);
  });
});

describe("changes with no better way, or from 0", () => {
  it("a metric without a direction changed; one from 0 moved", () => {
    // entries: run 0 a, b; run 1 a, b
    const m = small({ ns_per_op: [10, 10, 10, 10], words: [1, 1, 5, 1], instructions: [0, 0, 0, 7] });
    const s = m.suites[0];
    const found = changes(m, s, 0, 1, 0).map(x => [m.label(x.entry), x.key, x.verdict, x.change]);
    expect(found).toEqual([["a", "words", "changed", 4], ["b", "instructions", "worse", null]]);
  });
});

describe("whether a change is real", () => {
  it("past its noise and its repetitions' spread; unknown without repetitions", () => {
    // entries: run 0 a, b; run 1 a, b
    const tight = small({ ns_per_op: [10, 10, 13, 13], ns_per_op_spread: [0.01, 0.01, 0.01, 0.01] });
    expect(explain(tight, tight.suites[0], 0, 0, 2, "ns_per_op").real).toBe(true);
    const loose = small({ ns_per_op: [10, 10, 13, 13], ns_per_op_spread: [0.5, 0.5, 0.5, 0.5] });
    expect(explain(loose, loose.suites[0], 0, 0, 2, "ns_per_op").real).toBe(false);
    const once = small({ ns_per_op: [10, 10, 13, 13] });
    expect(explain(once, once.suites[0], 0, 0, 2, "ns_per_op").real).toBe(null);
  });
});

describe("the data's version", () => {
  it("is refused when the page reads another, saying what to do", async () => {
    const packed = readFileSync(new URL("single.b64", FIXTURES), "utf8");
    const raw = new Uint8Array(await new Response(new Blob([Uint8Array.from(atob(packed), c => c.charCodeAt(0))]).stream()
      .pipeThrough(new DecompressionStream("gzip"))).arrayBuffer());
    const length = new DataView(raw.buffer).getUint32(0, true);
    const header = new TextDecoder().decode(raw.subarray(4, 4 + length)).replace(/^\{"schema":\d+/, '{"schema":9');
    expect(header.startsWith('{"schema":9')).toBe(true);
    const text = new TextEncoder().encode(header);
    const out = new Uint8Array(4 + text.length);
    new DataView(out.buffer).setUint32(0, text.length, true);
    out.set(text, 4);
    const gz = new Uint8Array(await new Response(new Blob([out]).stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer());
    await expect(unpack(btoa(String.fromCharCode(...gz)))).rejects.toThrow(/version 9.*nbench explore/);
  });
});
