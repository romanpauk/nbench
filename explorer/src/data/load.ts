//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { SCHEMA, type Dataset, type RawSuite } from "./schema";

/** The dataset from its packed form: base64 of gzip of
 *  [u32 header length][JSON header][padding to 8][typed arrays, 8-aligned]. */
export async function unpack(packed: string): Promise<Dataset> {
  const text = atob(packed.trim());
  const bytes = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i++) bytes[i] = text.charCodeAt(i);
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
  const buffer = await new Response(stream).arrayBuffer();
  const length = new DataView(buffer).getUint32(0, true);
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, length))) as Dataset;
  if (header.schema !== SCHEMA) {
    throw new Error(`the data is of version ${header.schema}, this page reads version ${SCHEMA}: ` +
      "write the page again from the results with the same nbench (nbench explore)");
  }
  let base = 4 + length;
  base += (8 - (base % 8)) % 8;
  const arrays = (header.blobs || []).map(b => {
    if (b.type === "f64") return new Float64Array(buffer, base + b.offset, b.length);
    const ints = new Int32Array(buffer, base + b.offset, b.length);
    // i32d: differences, added up in place
    if (b.type === "i32d") for (let i = 1; i < ints.length; i++) ints[i] += ints[i - 1];
    return ints;
  });
  // every {"blob": i}, wherever it is, becomes its array
  const resolve = (x: unknown): unknown => {
    if (Array.isArray(x)) return x.map(resolve);
    if (x && typeof x === "object") {
      const keys = Object.keys(x);
      if (keys.length === 1 && keys[0] === "blob") return arrays[(x as { blob: number }).blob];
      return Object.fromEntries(Object.entries(x).map(([k, v]) => [k, resolve(v)]));
    }
    return x;
  };
  for (const s of header.suites) {
    s.frames = resolve(s.frames) as Int32Array;
    s.cell_case = resolve(s.cell_case) as Int32Array;
    s.values = resolve(s.values) as RawSuite["values"];
    s.reps = resolve(s.reps) as RawSuite["reps"];
  }
  delete header.blobs;
  return header;
}
