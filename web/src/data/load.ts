import { SCHEMA, type Dataset } from "./schema";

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
  const arrays = (header.blobs || []).map(b =>
    b.type === "f64" ? new Float64Array(buffer, base + b.offset, b.length) : new Int32Array(buffer, base + b.offset, b.length));
  const resolve = (x: unknown) => (x && typeof x === "object" && "blob" in x ? arrays[(x as { blob: number }).blob] : x);
  for (const s of header.suites) {
    for (const k of Object.keys(s.values)) s.values[k] = resolve(s.values[k]) as Float64Array;
    for (const k of Object.keys(s.reps)) {
      s.reps[k] = { offsets: resolve(s.reps[k].offsets) as Int32Array, values: resolve(s.reps[k].values) as Float64Array };
    }
  }
  delete header.blobs;
  return header;
}
