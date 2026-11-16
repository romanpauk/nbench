import { along, defaultHeld, pivot, varying, type CompareMode } from "../analysis/compare";
import { gmean, ratio } from "../analysis/stats";
import { navigate } from "../state/route";
import type { View } from "../state/view";
import { heat, ratioText, sig } from "./format";
import { openCase } from "./overview";
import { Panel, Seg, Select, Unit } from "./parts";

const MODES: [CompareMode, string][] = [["abs", "Absolute"], ["base", "Relative to the baseline"], ["norm", "Relative, each to its run's reference"]];

function ByParameter({ v, param }: { v: View; param: string }) {
  const { m, r, run, suite: s, metric: k } = v;
  const def = s.metric(k), entries = m.entriesOf(s, run);
  const { rows, values } = along(s, param);
  const base = values.includes(r.base) ? r.base : values[0];
  const rel = r.cmode !== "abs";
  const out: { rest: string; e: number; c: number; cells: (number | null)[] }[] = [];
  for (const [rest, byValue] of rows) for (const e of entries) {
    const b = byValue.has(base) ? s.value(byValue.get(base)!, k, e) : null;
    const cells = values.map(x => (byValue.has(x) ? s.value(byValue.get(x)!, k, e) : null)).map(x => (rel ? ratio(x, b) : x));
    if (cells.some(x => x !== null)) out.push({ rest, e, c: byValue.get(base) ?? [...byValue.values()][0], cells });
  }
  return (
    <>
      <div class="controls">
        <Select label="Baseline" id="base" value={base} options={values.map(x => [x, x])} onChange={x => navigate({ base: x })} />
        <Seg label="Values" value={rel ? "base" : "abs"} options={[["abs", "Absolute"], ["base", "Relative to the baseline"]]} onChange={x => navigate({ cmode: x as CompareMode })} />
      </div>
      <p class="note">{def.label} in {m.runs[run].label}: the cases of each combination of the other parameters, by {param}, under each variant{rel ? `, relative to ${param}=${base}` : ""}. Click a row for the case.</p>
      {out.length ? (
        <div class="scroll"><table>
          <thead><tr><th>{param} →</th>{values.map(x => <th key={x} class="plain">{x}{x === base && rel ? <span class="muted"> (baseline)</span> : null}</th>)}</tr></thead>
          <tbody>
            {rel ? <tr class="gm"><td>geometric mean <span class="muted">({out.length} rows)</span></td>{values.map((x, i) => {
              const g = gmean(out.map(o => o.cells[i]));
              return x === base ? <td key={x} class="num ref">1×</td> : <td key={x} {...heat(g, def.better)}>{ratioText(g)}</td>;
            })}</tr> : null}
            {out.slice(0, 600).map((o, i) => (
              <tr key={i} class="click" onClick={() => openCase(s, s.cases[o.c])}>
                <td>{o.rest || s.title} <span class="muted">· {m.label(o.e)}</span></td>
                {o.cells.map((x, j) => rel ? (values[j] === base ? <td key={j} class="num ref">{ratioText(x)}</td> : <td key={j} {...heat(x, def.better)}>{ratioText(x)}</td>) : <td key={j} class="num">{sig(x)}</td>)}
              </tr>
            ))}
          </tbody>
        </table></div>
      ) : <p class="note">No cases of {param} in this run.</p>}
    </>
  );
}

export function Compare({ v }: { v: View }) {
  const { m, r, suite: s, metric: k } = v;
  const def = s.metric(k);
  const scope = new Set(v.scope);
  const entries = m.entries.map((_, i) => i).filter(i => scope.has(m.entries[i].run) && s.has(i));
  const params = s.varying.map(p => `case ${p}`);
  const dims = varying(m, entries).concat(params);
  const head = (
    <div class="controls">
      <Select label="Suite" id="csuite" value={s.name} options={m.suites.map(x => [x.name, x.title])} onChange={x => navigate({ suite: x, case: "", dim: "", base: "", held: "" })} />
      <Select label="Metric" id="metric" value={k} options={s.shown.map(x => [x, `${s.metric(x).label}${s.metric(x).unit ? ` (${s.metric(x).unit})` : ""}`])} onChange={x => navigate({ metric: x })} />
      {dims.length ? <Select label="Dimension" id="dim" value={dims.includes(r.dim) ? r.dim : dims[0]} options={dims.map(d => [d, d])} onChange={x => navigate({ dim: x, base: "", held: "" })} /> : null}
    </div>
  );
  if (!dims.length) return <Panel title="Compare">{head}<p class="note">Nothing varies among the runs in scope: widen the scope (machine, branch, runs) or run more variants.</p></Panel>;
  const dim = dims.includes(r.dim) ? r.dim : dims[0];
  if (dim.startsWith("case ")) return <Panel title={`Compare by ${dim}`}>{head}<ByParameter v={v} param={dim.slice(5)} /></Panel>;
  const others = dims.filter(d => d !== dim && d !== "run" && !d.startsWith("case "));
  const held = new Set(r.held ? r.held.split(",").filter(d => others.includes(d)) : defaultHeld(m, entries, dim, others));
  const p = pivot(m, s, k, entries, dim, r.base, held, r.cmode);
  const toggle = (d: string) => { const next = new Set(held); next.has(d) ? next.delete(d) : next.add(d); navigate({ held: [...next].join(",") || "-" }); };
  const warn = p.machines > 1 ? `The values come from ${p.machines} machines: times compare only relative to each run's reference (the last mode); counts compare as long as the binaries are the same.`
    : p.runs > 1 ? `The values come from ${p.runs} runs: times drift between sessions, so compare them relative to each run's reference (the last mode); counts and sizes compare as they are.` : "";
  return (
    <Panel title={`Compare by ${dim}`}>
      {head}
      <div class="controls">
        <Select label="Baseline" id="base" value={p.base} options={p.values.map(x => [x, x])} onChange={x => navigate({ base: x })} />
        <Seg label="Values" value={r.cmode} options={MODES} onChange={x => navigate({ cmode: x })} />
      </div>
      {others.length ? <div class="controls"><span class="lab">Held equal</span><div class="chips">{others.map(d => (
        <button key={d} class="chip" aria-pressed={held.has(d)} onClick={() => toggle(d)}>{d}</button>
      ))}</div></div> : null}
      <p class="note">{def.label}<Unit unit={r.cmode === "abs" ? def.unit : ""} />. For every combination of the held dimensions, the latest run of each {dim}. Click a row for the case.</p>
      {warn ? <p class="warn">{warn}</p> : null}
      {p.rows.length ? (
        <div class="scroll"><table>
          <thead><tr><th>case</th>{p.values.map(x => <th key={x} class="plain">{x}{x === p.base ? <span class="muted"> (baseline)</span> : null}</th>)}</tr></thead>
          <tbody>
            <tr class="gm"><td>geometric mean <span class="muted">({p.rows.length} rows)</span></td>{p.values.map((x, i) => {
              const g = gmean(p.rows.map(row => row.cells[i]?.value ?? null));
              return r.cmode === "abs" || x === p.base ? <td key={x} class="num">{r.cmode === "abs" ? sig(g) : ratioText(g)}</td> : <td key={x} {...heat(g, def.better)}>{ratioText(g)}</td>;
            })}</tr>
            {p.rows.slice(0, 600).map((row, i) => (
              <tr key={i} class="click" onClick={() => openCase(s, s.cases[row.c])}>
                <td class="name" title={s.cases[row.c]}>{s.cases[row.c]}{row.group ? <span class="muted"> · {row.group}</span> : null}</td>
                {row.cells.map((x, j) => !x ? <td key={j} class="num muted">–</td>
                  : r.cmode === "abs" ? <td key={j} class="num">{sig(x.value)}</td>
                  : p.values[j] === p.base ? <td key={j} class="num ref">{ratioText(x.value)}</td>
                  : <td key={j} {...heat(x.value, def.better)} title={`${m.runs[m.entries[x.entry].run].label} · ${m.label(x.entry)}`}>{ratioText(x.value)}</td>)}
              </tr>
            ))}
          </tbody>
        </table></div>
      ) : <p class="note">No combination has {p.base} and another {dim}: hold fewer dimensions equal.</p>}
      {p.rows.length > 600 ? <p class="note">The first 600 of {p.rows.length} rows.</p> : null}
    </Panel>
  );
}
