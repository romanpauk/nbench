//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { along, defaultHeld, pivot, varying, type CompareMode } from "../analysis/compare";
import { tolerance } from "../analysis/changes";
import { gmean, ratio } from "../analysis/stats";
import { navigate } from "../state/route";
import type { View } from "../state/view";
import { openCase } from "./overview";
import type { ComponentChildren } from "preact";
import { scaleOf } from "./format";
import { Commit, Num, Panel, RunLabel, Seg, Select, SortHead, sortRows, Under, useSort } from "./parts";

const MODES: [CompareMode, string][] = [["base", "As measured"], ["norm", "Each relative to its run's reference"]];

/** The columns' widths: the first from its labels, the rest equal, so
 *  choosing another baseline, sorting or a value's form moves nothing. */
function Columns({ labels, count }: { labels: string[]; count: number }) {
  const first = Math.min(44, Math.max(14, ...labels.map(x => x.length)) + 2);
  return <colgroup><col style={`width:${first}ch`} />{Array.from({ length: count }, (_, i) => <col key={i} />)}</colgroup>;
}
const tableWidth = (labels: string[], count: number) => `min-width:${Math.min(44, Math.max(14, ...labels.map(x => x.length)) + 2) + 18 * count}ch`;

/** A column's header: its value, and under it the unit and whether it is
 *  the baseline (a line every header has, so none grows). */
function Head({ children, baseline, unit }: { children: ComponentChildren; baseline: boolean; unit: string }) {
  return <>{children}<Under>{unit ? `${unit} · ` : ""}{baseline ? "baseline, 1×" : "against it"}</Under></>;
}

function ByParameter({ v, param }: { v: View; param: string }) {
  const { m, r, run, suite: s, metric: k } = v;
  const def = s.metric(k), entries = m.entriesOf(s, run), tol = tolerance(m, s, k, run);
  const { rows, values } = along(s, param);
  const base = values.includes(r.base) ? r.base : values[0];
  const out: { rest: string; e: number; c: number; cells: (number | null)[]; ratios: (number | null)[] }[] = [];
  for (const [rest, byValue] of rows) for (const e of entries) {
    const b = byValue.has(base) ? s.value(byValue.get(base)!, k, e) : null;
    const cells = values.map(x => (byValue.has(x) ? s.value(byValue.get(x)!, k, e) : null));
    if (cells.some(x => x !== null)) out.push({ rest, e, c: byValue.get(base) ?? [...byValue.values()][0], cells, ratios: cells.map(x => ratio(x, b)) });
  }
  const sort = useSort(`${s.name}\u0000${k}\u0000${param}\u0000${base}`);
  const sc = scaleOf(def.unit, out.flatMap(o => o.cells));
  const sorted = sortRows(out, sort[0], (o, col) => col === -1 ? `${o.rest} ${m.label(o.e)}` : values[col] === base ? o.cells[col] : o.ratios[col]);
  return (
    <>
      <div class="controls">
        <Select label="Baseline" id="base" value={base} options={values.map(x => [x, x])} onChange={x => navigate({ base: x })} />
      </div>
      <p class="note">{def.label} in <RunLabel run={m.runs[run]} />. Each column is one {param}, {param}={base} the baseline; each row is a variant on the cases that differ only in {param}. Click a row for the case.</p>
      {out.length ? (
        <div class="scroll"><table class="metrics" style={tableWidth(out.map(o => `${o.rest} · ${m.label(o.e)}`), values.length)}>
          <Columns labels={out.map(o => `${o.rest} · ${m.label(o.e)}`)} count={values.length} />
          <thead><tr><SortHead sort={sort} col={-1}>{param} →</SortHead>{values.map((x, j) => (
            <SortHead key={x} sort={sort} col={j} title={x === base ? undefined : "Sort by the ratio to the baseline"}><Head baseline={x === base} unit={sc.unit}>{param}={x}</Head></SortHead>
          ))}</tr></thead>
          <tbody>
            <tr class="gm"><td>geometric mean <span class="muted">({out.length} rows)</span></td>{values.map((x, i) => (
              <Num key={x} value={gmean(out.map(o => o.cells[i]))} ratio={x === base ? undefined : gmean(out.map(o => o.ratios[i]))} isBase={x === base} better={def.better} tol={tol} scale={sc} />
            ))}</tr>
            {sorted.slice(0, 600).map((o, i) => (
              <tr key={i} class="click" onClick={() => openCase(s, s.cases[o.c])}>
                <td>{o.rest || s.title} <span class="muted">· {m.label(o.e)}</span></td>
                {o.cells.map((x, j) => <Num key={j} value={x} ratio={values[j] === base ? undefined : o.ratios[j]} isBase={values[j] === base} better={def.better} tol={tol} scale={sc} />)}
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
  // before any return: a hook is called on every render
  const sort = useSort(`${s.name}\u0000${k}\u0000${r.dim}\u0000${r.base}\u0000${r.cmode}\u0000${r.held}`);
  const def = s.metric(k);
  const scope = new Set(v.scope);
  const entries = m.entries.map((_, i) => i).filter(i => scope.has(m.entries[i].run) && s.has(i));
  const params = s.varying.map(p => `case ${p}`);
  const dims = varying(m, entries).concat(params);
  const head = (
    <div class="controls">
      <Select label="Suite" id="csuite" value={s.name} options={m.suites.map(x => [x.name, x.title])} onChange={x => navigate({ suite: x, case: "", dim: "", base: "", held: "" })} />
      <Select label="Metric" id="metric" value={k} options={s.shown.map(x => [x, s.metric(x).label])} onChange={x => navigate({ metric: x })} />
      {dims.length ? <Select label="Columns by" id="dim" value={dims.includes(r.dim) ? r.dim : dims[0]} options={dims.map(d => [d, d])} onChange={x => navigate({ dim: x, base: "", held: "" })} /> : null}
    </div>
  );
  if (!dims.length) return <Panel title={`${def.label} compared`}>{head}<p class="note">Nothing varies among the runs in scope: widen the scope (machine, branch, runs) or run more variants.</p></Panel>;
  const dim = dims.includes(r.dim) ? r.dim : dims[0];
  if (dim.startsWith("case ")) return <Panel title={`${def.label} by ${dim.slice(5)}`}>{head}<ByParameter v={v} param={dim.slice(5)} /></Panel>;
  const others = dims.filter(d => d !== dim && d !== "run" && !d.startsWith("case "));
  const held = new Set(r.held ? r.held.split(",").filter(d => others.includes(d)) : defaultHeld(m, entries, dim, others));
  const p = pivot(m, s, k, entries, dim, r.base, held, r.cmode);
  const toggle = (d: string) => { const next = new Set(held); next.has(d) ? next.delete(d) : next.add(d); navigate({ held: [...next].join(",") || "-" }); };
  const tol = tolerance(m, s, k, v.run);
  const rows = sortRows(p.rows, sort[0], (row, col) => col === -1 ? `${s.cases[row.c]} ${row.group}`
    : p.values[col] === p.base ? row.cells[col]?.value ?? null : row.cells[col]?.ratio ?? null);
  const several = p.runs > 1 || p.machines > 1;
  const norm = several && r.cmode === "norm";
  const sc = scaleOf(def.unit, p.rows.flatMap(row => row.cells.map(x => x?.value ?? null)));
  const heldText = held.size ? ` with the same ${[...held].join(", ")}` : "";
  const warn = p.machines > 1 && r.cmode === "base" ? `The values come from ${p.machines} machines: times compare only each against its run's reference first; counts compare as long as the binaries are the same.`
    : p.runs > 1 && r.cmode === "base" ? `The values come from ${p.runs} runs: times drift between sessions, so compare them each against its run's reference first; counts and sizes compare as they are.` : "";
  return (
    <Panel title={`${def.label} by ${dim}`}>
      {head}
      <div class="controls">
        <Select label="Baseline" id="base" value={p.base} options={p.values.map(x => [x, x])} onChange={x => navigate({ base: x })} />
        {several ? <Seg label="Values" value={r.cmode} options={MODES} onChange={x => navigate({ cmode: x })} /> : null}
      </div>
      {others.length ? <div class="controls"><span class="lab" title="What is the same across a row: a row compares only results that differ in the columns' dimension">Same in a row</span><div class="chips">{others.map(d => (
        <button key={d} class="chip" aria-pressed={held.has(d)} onClick={() => toggle(d)}>{d}</button>
      ))}</div></div> : null}
      <p class="note">Each column is one {dim}, {p.base} the baseline (1×); each row is a case{heldText}, so across a row only the {dim} differs; each value is the latest run's{norm ? ", first divided by its run's reference variant (which cancels the drift between runs and machines)" : ""}. Click a row for the case.</p>
      {warn ? <p class="warn">{warn}</p> : null}
      {p.rows.length ? (
        <div class="scroll"><table class="metrics" style={tableWidth(p.rows.map(row => `${s.cases[row.c]} · ${row.group}`), p.values.length)}>
          <Columns labels={p.rows.map(row => `${s.cases[row.c]} · ${row.group}`)} count={p.values.length} />
          <thead><tr><SortHead sort={sort} col={-1}>case</SortHead>{p.values.map((x, j) => (
            <SortHead key={x} sort={sort} col={j} title={x === p.base ? undefined : "Sort by the ratio to the baseline"}><Head baseline={x === p.base} unit={sc.unit}>{dim === "commit" ? <Commit commit={x} url={m.commitUrl(x)} /> : x}</Head></SortHead>
          ))}</tr></thead>
          <tbody>
            <tr class="gm"><td>geometric mean <span class="muted">({p.rows.length} rows)</span></td>{p.values.map((x, i) => (
              <Num key={x} value={gmean(p.rows.map(row => row.cells[i]?.value ?? null))} ratio={x === p.base ? undefined : gmean(p.rows.map(row => row.cells[i]?.ratio ?? null))}
                isBase={x === p.base} better={def.better} tol={tol} scale={sc} />
            ))}</tr>
            {rows.slice(0, 600).map((row, i) => (
              <tr key={i} class="click" onClick={() => openCase(s, s.cases[row.c])}>
                <td class="name" title={s.cases[row.c]}>{s.cases[row.c]}{row.group ? <span class="muted"> · {row.group}</span> : null}</td>
                {row.cells.map((x, j) => !x ? <td key={j} class="num muted">–</td>
                  : <Num key={j} value={x.value} ratio={p.values[j] === p.base ? undefined : x.ratio} isBase={p.values[j] === p.base} better={def.better} tol={tol} scale={sc}
                      title={`${m.runs[m.entries[x.entry].run].label} · ${m.label(x.entry)}`} />)}
              </tr>
            ))}
          </tbody>
        </table></div>
      ) : <p class="note">No combination has {p.base} and another {dim}: hold fewer dimensions equal.</p>}
      {p.rows.length > 600 ? <p class="note">The first 600 of {p.rows.length} rows.</p> : null}
    </Panel>
  );
}
