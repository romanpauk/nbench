//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// The page writes numbers as python/nbench/scale.py does: test/scales.json holds
// its answers (python3 python/tests/vectors.py writes it).
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { num, quantity, scaleOf } from "../src/ui/format";

interface Vector { unit: string; digits: number; values: (number | null)[]; scale: [string, number, number]; texts: string[]; alone: string[] }
const VECTORS: Vector[] = JSON.parse(readFileSync(new URL("./scales.json", import.meta.url), "utf8"));

describe("numbers as nbench writes them", () => {
  it("has vectors", () => expect(VECTORS.length).toBeGreaterThan(20));
  for (const [i, v] of VECTORS.entries()) {
    it(`${i}: ${JSON.stringify(v.unit)} ${v.values.slice(0, 3).join(", ")}`, () => {
      const s = scaleOf(v.unit, v.values, v.digits);
      expect([s.unit, Number(s.factor.toPrecision(12)), s.decimals]).toEqual(v.scale);
      expect(v.values.map(x => num(x, s))).toEqual(v.texts);
      expect(v.values.map(x => quantity(x, v.unit, v.digits))).toEqual(v.alone);
    });
  }
});
