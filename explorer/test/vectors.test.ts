//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// The page computes what python/nbench/analysis.py does: test/vectors.json holds
// Python's answers on each fixture (python3 python/tests/vectors.py writes it).
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { unpack } from "../src/data/load";
import { Model } from "../src/data/model";
import { defaultHeld, pivot, varying, type CompareMode } from "../src/analysis/compare";
import { between, changes, failed, floor, inOrder, tolerance, type Change } from "../src/analysis/changes";
import { explain } from "../src/analysis/explain";
import { FlagIndex } from "../src/analysis/flags";
import { band } from "../src/analysis/noise";

const FIXTURES = new URL("../public/fixtures/", import.meta.url);
const VECTORS = JSON.parse(readFileSync(new URL("./vectors.json", import.meta.url), "utf8"));

/** Numbers as the vectors keep them: 12 significant digits. */
const num = (x: number | null) => (x === null || !Number.isFinite(x) ? null : Number(x.toPrecision(12)));
/** Equal, numbers to 1e-9 relative. */
function close(actual: unknown, expected: unknown, where: string): void {
  if (typeof expected === "number" && typeof actual === "number") {
    expect(Math.abs(actual - expected), where).toBeLessThanOrEqual(1e-9 * Math.max(1, Math.abs(expected)));
  } else if (Array.isArray(expected)) {
    expect(Array.isArray(actual), where).toBe(true);
    expect((actual as unknown[]).length, `${where} length`).toBe(expected.length);
    expected.forEach((x, i) => close((actual as unknown[])[i], x, `${where}[${i}]`));
  } else if (expected && typeof expected === "object") {
    for (const [k, v] of Object.entries(expected)) close((actual as Record<string, unknown>)?.[k], v, `${where}.${k}`);
  } else {
    expect(actual, where).toEqual(expected);
  }
}

for (const [name, v] of Object.entries(VECTORS) as [string, any][]) {
  describe(`${name}: as nbench computes it`, async () => {
    const m = new Model(await unpack(readFileSync(new URL(`${name}.b64`, FIXTURES), "utf8")));

    it("the run each run is compared with, and each entry's reference", () => {
      expect(m.runs.map((_, r) => m.previous(r))).toEqual(v.previous);
      expect(m.entries.map((_, e) => m.reference(e))).toEqual(v.reference);
    });

    it("each entry's reference, found as data packed before references were given", async () => {
      const data = await unpack(readFileSync(new URL(`${name}.b64`, FIXTURES), "utf8"));
      for (const e of data.entries) delete e.ref;
      const old = new Model(data);
      expect(old.entries.map((_, e) => old.reference(e))).toEqual(v.reference);
    });

    it("what changed past its noise", () => {
      const found = [];
      for (let r = 0; r < m.runs.length; r++) {
        const p = m.previous(r);
        if (p === null) continue;
        for (const s of m.suites) {
          if (!m.entriesOf(s, r).length) continue;
          for (let c = 0; c < s.cases.length; c++) {
            for (const x of changes(m, s, c, r, p)) {
              found.push({ run: r, against: p, suite: s.name, case: s.cases[c], entry: x.entry, before: x.before,
                key: x.key, verdict: x.verdict, change: num(x.change) });
            }
          }
        }
      }
      const key = (x: any) => `${x.run}/${x.suite}/${x.case}/${x.entry}/${x.key}`;
      const sorted = (xs: any[]) => [...xs].sort((a, b) => key(a).localeCompare(key(b)));
      expect(found.map(key).sort()).toEqual(v.changes.map(key).sort());
      close(sorted(found), sorted(v.changes), "changes");
    });

    it("what newly failed", () => {
      const found = [];
      for (let r = 0; r < m.runs.length; r++) {
        const p = m.previous(r);
        if (p === null) continue;
        for (const s of m.suites) {
          for (let c = 0; c < s.cases.length; c++) {
            for (const x of failed(m, s, c, r, p)) found.push({ run: r, suite: s.name, case: s.cases[c], entry: x.entry, before: x.before });
          }
        }
      }
      const key = (x: any) => `${x.run}/${x.suite}/${x.case}/${x.entry}`;
      expect([...found].sort((a, b) => key(a).localeCompare(key(b))))
        .toEqual([...v.failed].sort((a: any, b: any) => key(a).localeCompare(key(b))));
    });

    it("lists what changed, failures among it, as nbench does", () => {
      const found: string[] = [];
      for (let r = 0; r < m.runs.length; r++) {
        const p = m.previous(r);
        if (p === null) continue;
        for (const x of between(m, r, p)) found.push(`${r}/${x.suite.name}/${x.suite.cases[x.c]}/${x.entry}/${x.key}`);
      }
      expect(found).toEqual(v.order);
    });

    it("ranks the changes as nbench does", () => {
      for (let r = 0; r < m.runs.length; r++) {
        const p = m.previous(r);
        if (p === null) continue;
        const found: Change[] = [];
        for (const s of m.suites) {
          if (!m.entriesOf(s, r).length) continue;
          for (let c = 0; c < s.cases.length; c++) found.push(...changes(m, s, c, r, p));
        }
        found.sort(inOrder);
        const key = (x: { suite: string; case: string; entry: number; key: string }) => `${x.suite}/${x.case}/${x.entry}/${x.key}`;
        expect(found.map(x => key({ suite: x.suite.name, case: x.suite.cases[x.c], entry: x.entry, key: x.key })), `run ${r}`)
          .toEqual(v.changes.filter((x: any) => x.run === r).map(key));
      }
    });

    it("why it moved", () => {
      for (const x of v.explain) {
        const s = m.suite(x.suite)!;
        const got = explain(m, s, s.index(x.case), x.before, x.after, x.key);
        expect({ past: got.past, real: got.real, cause: got.cause, repetitions: got.repetitions, lines: got.lines },
          `${x.suite}/${x.case} ${x.key}`).toEqual({ past: x.past, real: x.real, cause: x.cause, repetitions: x.repetitions, lines: x.lines });
      }
    });

    it("a series' noise band and its steps", () => {
      for (const t of v.trends) {
        const s = m.suite(t.suite)!, c = s.index(t.case), def = s.metric(t.key);
        const entries = t.runs.map((R: number) => m.entryIn(R, t.name));
        const points = entries.map((e: number | null) => s.value(c, t.key, e));
        const spreads = entries.map((e: number | null) => s.value(c, t.key + "_spread", e));
        const noise = tolerance(m, s, t.key, t.runs[t.runs.length - 1]);
        close(noise, t.noise, `${t.suite}/${t.case} noise`);
        close(points.map(num), t.points, `${t.suite}/${t.case} points`);
        const b = band(points, spreads, noise, floor(s, c, t.key, ...entries), def.better);
        close(b.lo.map(num), t.lo, `${t.suite}/${t.case} lo`);
        close(b.hi.map(num), t.hi, `${t.suite}/${t.case} hi`);
        expect(b.steps, `${t.suite}/${t.case} steps`).toEqual(t.steps);
      }
    });

    it("a metric along a dimension", () => {
      for (const x of v.pivots) {
        const s = m.suite(x.suite)!;
        expect(varying(m, x.entries)).toEqual(x.dims);
        expect(defaultHeld(m, x.entries, x.dim, x.others)).toEqual(x.held);
        const p = pivot(m, s, x.key, x.entries, x.dim, "", new Set(x.held), x.mode as CompareMode);
        expect([p.values, p.base]).toEqual([x.values, x.base]);
        const rows = p.rows.slice(0, x.rows.length).map(row => ({ case: s.cases[row.c], group: row.group,
          cells: row.cells.map(cell => cell && { entry: cell.entry, value: num(cell.value), ratio: num(cell.ratio) }) }));
        close(rows, x.rows, `${x.suite} by ${x.dim} (${x.mode})`);
      }
    });

    it("what stands out about each case", () => {
      const flags = new FlagIndex(m, v.flags_run, v.flags_vs);
      for (const x of v.flags) {
        const s = m.suite(x.suite)!;
        expect(Object.keys(flags.of(s, s.index(x.case))).sort(), `${x.suite}/${x.case}`).toEqual(x.flags);
      }
    });
  });
}
