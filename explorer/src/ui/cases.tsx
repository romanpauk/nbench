//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { signal } from "@preact/signals";
import { useEffect, useRef } from "preact/hooks";
import { along } from "../analysis/compare";
import { explain, pct } from "../analysis/explain";
import { floor, tolerance } from "../analysis/changes";
import { band } from "../analysis/noise";
import { gmean, median, ratio } from "../analysis/stats";
import type { Model, Suite } from "../data/model";
import { navigate } from "../state/route";
import { metricOf, type View } from "../state/view";
import { CurveChart, RepStrip, TrendChart, type Series } from "./charts";
import { num, PALETTE, scaleOf, withUnit } from "./format";
import { FlagMarks, Icon, Num, Panel, RunLabel, Select, SortHead, sortRows, Under, Unit, useSort } from "./parts";

/** Suites unfolded in the list; the selected one always is. */
export const unfolded = signal<Set<string>>(new Set());

const matches = (filter: string, name: string) => !filter || name.toLowerCase().includes(filter.toLowerCase());

/** The suites and cases the list shows, in order. */
export function listed(v: View): { s: Suite; cases: number[] }[] {
  const { m, run, r } = v;
  return m.suites.filter(s => m.entriesOf(s, run).length).map(s => {
    const entries = m.entriesOf(s, run);
    return { s, cases: s.cases.map((_, c) => c).filter(c => matches(r.filter, s.cases[c]) && s.ran(c, entries)) };
  }).filter(x => x.cases.length || !r.filter);
}

export const isOpen = (v: View, s: Suite) => !!v.r.filter || s === v.suite || unfolded.value.has(s.name);

function CaseList({ v }: { v: View }) {
  const { r } = v;
  const current = useRef<HTMLButtonElement>(null);
  useEffect(() => { current.current?.scrollIntoView?.({ block: "nearest" }); }, [r.suite, r.case]);
  return (
    <nav class="nav" aria-label="Suites and cases">
      <div class="find"><input id="filter" type="search" placeholder="filter cases (/)" value={r.filter}
        // one entry for what is typed: back returns to before it
        onInput={e => navigate({ filter: (e.currentTarget as HTMLInputElement).value }, r.filter !== "")} /></div>
      {listed(v).map(({ s, cases }) => {
        const open = isOpen(v, s), selected = s === v.suite;
        const groups = [...new Set(cases.map(c => s.groups[c]))];
        const grouped = groups.length > 1 && groups.length < cases.length;
        return (
          <div key={s.name}>
            <button class="suite" aria-current={selected && v.c < 0} aria-expanded={open} ref={selected && v.c < 0 ? current : undefined}
              onClick={() => {
                if (selected && v.c < 0) {
                  const next = new Set(unfolded.value);
                  next.has(s.name) ? next.delete(s.name) : next.add(s.name);
                  unfolded.value = next;
                  return;
                }
                unfolded.value = new Set(unfolded.value).add(s.name);
                navigate({ suite: s.name, case: "", point: "" });
              }}>
              <span class="label"><Icon name={open ? "open" : "closed"} /> {s.title} <span class="count">{cases.length}</span></span>
              <FlagMarks flags={{}} counts={v.flags.count(s, cases)} />
            </button>
            {open ? (grouped ? groups : [null]).map(g => (
              <div key={String(g)}>
                {grouped ? <div class="group">{g}</div> : null}
                {cases.filter(c => !grouped || s.groups[c] === g).map(c => {
                  const on = selected && c === v.c;
                  return (
                    <button key={c} class="case" title={s.cases[c]} aria-current={on} ref={on ? current : undefined}
                      onClick={() => navigate({ suite: s.name, case: s.cases[c], point: "" })}>
                      <span class="label">{s.cases[c]}</span><FlagMarks flags={v.flags.of(s, c)} />
                    </button>
                  );
                })}
              </div>
            )) : null}
          </div>
        );
      })}
    </nav>
  );
}

function MetricSelect({ s, value }: { s: Suite; value: string }) {
  return <Select label="Metric" id="metric" value={value} options={s.shown.map(k => [k, s.metric(k).label])}
    onChange={k => navigate({ metric: k })} />;
}

function SuiteView({ v }: { v: View }) {
  const { m, r, run, suite: s, metric: k } = v;
  const def = s.metric(k), entries = m.entriesOf(s, run);
  const cases = s.cases.map((_, c) => c).filter(c => matches(r.filter, s.cases[c]) && s.ran(c, entries));
  const ri = entries.findIndex(e => m.reference(e) === e), compared = ri >= 0 && entries.length > 1;
  const rel = compared && r.show !== "abs", tol = tolerance(m, s, k, run);
  const sort = useSort(`${s.name}\u0000${k}`);
  const params = s.varying;
  const axis = params.includes(r.along) ? r.along : params.includes("threads") ? "threads" : params[0];
  let curve = null;
  if (axis && entries.length) {
    const { rows, values } = along(s, axis, cases);
    const groups = [...rows.keys()].filter(g => rows.get(g)!.size > 1);
    if (groups.length && values.length > 1) {
      const group = groups.includes(r.of) ? r.of : groups[0], byValue = rows.get(group)!;
      const series: Series[] = entries.slice(0, 8).map((e, i) => ({ key: m.label(e), color: PALETTE[i], points: values.map(x => {
        const c = byValue.get(x);
        if (c === undefined) return null;
        return rel ? ratio(s.value(c, k, e), s.value(c, k, m.reference(e))) : s.value(c, k, e);
      }) }));
      curve = (
        <>
          <div class="controls">
            <Select label="Along" id="along" value={axis} options={params.map(p => [p, p])} onChange={x => navigate({ along: x, of: "" })} />
            <Select label="Of" id="of" value={group} options={groups.map(g => [g, g || "every case"])} onChange={x => navigate({ of: x })} />
          </div>
          <CurveChart values={values} series={series} rel={rel} unit={rel ? "" : def.unit} param={axis} />
        </>
      );
    }
  }
  // a variant's column sorts by its ratio to the reference; the reference's, and every one with none, by value
  const rows = sortRows(cases.map(c => ({ c, vals: entries.map(e => s.value(c, k, e)) })), sort[0],
    (x, col) => col === -1 ? s.cases[x.c] : compared && col !== ri ? ratio(x.vals[col], x.vals[ri]) : x.vals[col]);
  const sc = scaleOf(def.unit, rows.flatMap(x => x.vals));
  // one metric: its unit is the columns'
  const head = (col: number, text: string) => (
    <SortHead sort={sort} col={col} title={col >= 0 && compared && col !== ri ? "Sort by the ratio to the reference" : undefined}>{text}{col >= 0 ? <Under>{sc.unit}</Under> : null}</SortHead>
  );
  return (
    <>
      <Panel title={<>{s.title} <span class="count">{cases.length} cases, {entries.length} variants</span></>} note={s.description || undefined}>
        <div class="controls">
          <MetricSelect s={s} value={k} />
        </div>
        {curve}
      </Panel>
      <Panel title={def.label}>
        <div class="scroll"><table>
          <thead><tr>{head(-1, "case")}{entries.map((e, i) => head(i, m.label(e)))}</tr></thead>
          <tbody>
            {compared ? <tr class="gm"><td>geometric mean</td>{entries.map((_, i) => (
              <Num key={i} value={gmean(rows.map(x => x.vals[i]))} ratio={i === ri ? undefined : gmean(rows.map(x => ratio(x.vals[i], x.vals[ri])))}
                isBase={i === ri} better={def.better} tol={tol} scale={sc} />
            ))}</tr> : null}
            {rows.map(x => {
              const finite = x.vals.filter((y): y is number => y !== null);
              const best = !def.better || finite.length < 2 ? null : def.better === "lower" ? Math.min(...finite) : Math.max(...finite);
              return (
                <tr key={x.c} class="click" onClick={() => navigate({ case: s.cases[x.c], point: "" })}>
                  <td class="name" title={s.cases[x.c]}>{s.cases[x.c]} <FlagMarks flags={v.flags.of(s, x.c)} /></td>
                  {x.vals.map((y, i) => {
                    const err = y === null ? s.error(x.c, entries[i]) : null;
                    if (err) return <td key={i} class="num muted" title={err}>error</td>;
                    return <Num key={i} value={y} base={compared && i !== ri ? x.vals[ri] : undefined} isBase={compared && i === ri}
                      better={def.better} tol={tol} strong={y !== null && y === best && finite.length > 1} scale={sc} />;
                  })}
                </tr>
              );
            })}
          </tbody>
        </table></div>
      </Panel>
    </>
  );
}

/** Every metric of a case as a row, a column for each variant: its best,
 *  against its reference. */
function MetricTable({ v, c }: { v: View; c: number }) {
  const { m, run, suite: s, metric: chosen } = v;
  const entries = m.entriesOf(s, run);
  const keys = s.shown.filter(k => entries.some(e => s.value(c, k, e) !== null));
  const isRef = (e: number) => m.reference(e) === e || m.reference(e) === null;
  let section = "";
  return (
    <div class="scroll"><table class="metrics" style={`min-width:${labelWidth(s) + 18 * entries.length}ch`}>
      {/* widths from the suite, not the case: moving between cases keeps the columns still */}
      <colgroup><col style={`width:${labelWidth(s)}ch`} />{entries.map(e => <col key={e} />)}</colgroup>
      <thead><tr><th>metric</th>{entries.map(e => <th key={e} class="plain variant">{m.label(e)}{isRef(e) && entries.length > 1 ? <span class="muted"> (reference)</span> : null}</th>)}</tr></thead>
      <tbody>{keys.flatMap(k => {
        const def = s.metric(k), vals = entries.map(e => s.value(c, k, e)), tol = tolerance(m, s, k, run);
        const present = vals.filter((x): x is number => x !== null), sc = scaleOf(def.unit, present);
        // the best only when it is ahead of every other by more than the metric's noise
        const sorted = [...present].sort((a, b) => def.better === "lower" ? a - b : b - a);
        const ahead = sorted.length > 1 && Math.abs(sorted[1] - sorted[0]) > Math.max(floor(s, c, k, ...entries), tol * Math.abs(sorted[0]), 1e-12);
        const best = def.better && ahead ? sorted[0] : null;
        const rows = [];
        if (def.section && def.section !== section && keys.some(x => s.metric(x).section !== def.section)) {
          rows.push(<tr key={`section ${def.section}`} class="section"><td colSpan={1 + entries.length}>{def.section}</td></tr>);
        }
        section = def.section;
        rows.push(
          <tr key={k} class={`click${k === chosen ? " on" : ""}`} onClick={() => navigate({ metric: k })} title="Follow it over the runs">
            <td>{def.label}<Unit unit={sc.unit} /></td>
            {entries.map((e, i) => {
              const reps = s.reps(c, k, e), spread = reps && reps.length > 1 ? Math.max(...reps) / Math.min(...reps) - 1 : null;
              return <Num key={e} value={vals[i]} base={isRef(e) ? undefined : s.value(c, k, m.reference(e))} isBase={isRef(e) && entries.length > 1}
                better={def.better} tol={tol} strong={vals[i] !== null && vals[i] === best} scale={sc}
                title={spread === null ? undefined : `${reps!.length} repetitions, spread ${pct(spread, false)}`} />;
            })}
          </tr>);
        return rows;
      })}</tbody>
    </table></div>
  );
}

/** The width of a suite's metric names with their units, in characters. */
function labelWidth(s: Suite): number {
  return Math.min(40, Math.max(12, ...s.shown.map(k => { const d = s.metric(k); return d.label.length + (d.unit ? d.unit.length + 1 : 0); })) + 4);
}

/** The repetitions of the chosen metric under each variant. */
function Repetitions({ v, c }: { v: View; c: number }) {
  const { m, run, suite: s, metric: k } = v;
  const entries = m.entriesOf(s, run).filter(e => (s.reps(c, k, e)?.length ?? 0) > 1);
  if (!entries.length) return null;
  const def = s.metric(k);
  const all = entries.flatMap(e => Array.from(s.reps(c, k, e)!));
  const lo = Math.min(...all), hi = Math.max(...all), sc = scaleOf(def.unit, all, 4);
  return (
    <>
      <h3 class="sub">Repetitions of {def.label}<Unit unit={sc.unit} /> <span class="count">each a dot, the median a tick, the best filled</span></h3>
      <table class="reps"><tbody>{entries.map(e => {
        const reps = s.reps(c, k, e)!, spread = Math.max(...reps) / Math.min(...reps) - 1;
        return (
          <tr key={e}><td>{m.label(e)}</td><td class="strip"><RepStrip reps={reps} lo={lo} hi={hi} best={s.value(c, k, e)} width={360} /></td>
            <td class="num muted">{num(Math.min(...reps), sc)} – {num(Math.max(...reps), sc)}</td><td class="num muted">{reps.length} repetitions, spread {pct(spread, false)}</td></tr>
        );
      })}</tbody></table>
    </>
  );
}

/** The lines of a case's trend: one per variant name over the runs. */
function trendLines(m: Model, s: Suite, runs: number[]) {
  const names: string[] = [];
  for (const R of runs) for (const e of m.entriesOf(s, R)) if (!names.includes(m.label(e))) names.push(m.label(e));
  return names.map((name, i) => ({ key: name, color: PALETTE[i] ?? "", byRun: new Map(runs.map(R => [R, m.entryIn(R, name)] as const).filter(([, e]) => e !== null && s.has(e)) as [number, number][]) }));
}

function Trend({ v, c }: { v: View; c: number }) {
  const { m, r, suite: s, metric: k } = v;
  const runs = v.scope.filter(R => s.ran(c, m.entriesOf(s, R)));
  if (runs.length < 2) return <Panel note="One run of this case in scope: its trend needs more (widen the scope, or run it again)." />;
  const def = s.metric(k);
  const lines = trendLines(m, s, runs);
  const focus = lines.find(l => l.key === r.line) ?? lines.find(l => l.key === m.runs[v.run].reference) ?? lines[0];
  const pts = (l: typeof focus) => runs.map(R => s.value(c, k, l.byRun.get(R) ?? null));
  const b = band(pts(focus), runs.map(R => s.value(c, k + "_spread", focus.byRun.get(R) ?? null)), tolerance(m, s, k, v.run), floor(s, c, k, ...runs.map(R => focus.byRun.get(R) ?? null)), def.better);
  const series: Series[] = lines.filter(l => l.color).map(l => ({ key: l.key, color: l.color, points: pts(l), ranges: runs.map(R => {
    const reps = s.reps(c, k, l.byRun.get(R) ?? null);
    return reps ? [Math.min(...reps), Math.max(...reps), median(reps)!] : null;
  }) }));
  const picked = runs.findIndex(R => m.runs[R].id === r.point);
  return (
    <>
      {/* the unit is the chart's, on its axis */}
      <Panel title={<>{def.label} over {runs.length} runs</>}>
        <div class="controls">
          <Select label="Band of" id="line" value={focus.key} options={lines.map(l => [l.key, l.key])} onChange={x => navigate({ line: x })} />
          <span class="count">Each run: its best (a dot), the range of its repetitions and their median. The band: {focus.key}'s earlier runs, give or take the larger of the metric's noise and their spread; <Icon name="up" /> <Icon name="down" /> mark a step out of it. Click a run for its detail.</span>
        </div>
        <TrendChart labels={runs.map(R => m.runs[R].date.slice(5) + (m.runs[R].quick ? " q" : ""))} series={series} band={b} focus={focus.key}
          picked={picked} unit={def.unit} tip={j => `${m.runs[runs[j]].label} · ${m.runs[runs[j]].machine}`}
          onPick={j => navigate({ point: m.runs[runs[j]].id, line: focus.key })} />
        {lines.length > 8 ? <p class="note">The first eight of {lines.length} variants are drawn.</p> : null}
      </Panel>
      {picked >= 0 ? <Point v={v} c={c} runs={runs} at={picked} entryOf={R => focus.byRun.get(R) ?? null} line={focus.key} /> : null}
    </>
  );
}

/** One run of a trend line: its repetitions, and what changed from the run before, with why. */
function Point({ v, c, runs, at, entryOf, line }: { v: View; c: number; runs: number[]; at: number; entryOf: (R: number) => number | null; line: string }) {
  const { m, suite: s, metric: k } = v;
  const R = runs[at], run = m.runs[R], e = entryOf(R), def = s.metric(k);
  if (e === null) return <Panel note={`${line} did not run this case in ${run.label}.`} />;
  const reps = s.reps(c, k, e);
  const prevR = runs.slice(0, at).reverse().find(x => s.value(c, k, entryOf(x)) !== null);
  const off = s.value(c, "off_cpu", e), best = s.value(c, k, e);
  const sc = scaleOf(def.unit, [best, ...(reps ?? [])], 4);
  let against = null;
  if (prevR !== undefined) {
    const p = entryOf(prevR)!, prun = m.runs[prevR];
    const why = explain(m, s, c, p, e, k);
    const same = prun.commit === run.commit;
    const cmd = same ? `nbench ab -s ${s.name} -c '${s.cases[c]}' -r ${why.repetitions}`
      : `nbench ab -s ${s.name} -v before=git:${prun.commit} -v after=git:${run.commit} -c '${s.cases[c]}' -r ${why.repetitions}`;
    against = (
      <>
        <h3 class="gap-above">Against <RunLabel run={prun} /></h3>
        <div class="verdict">{why.lines.map((x, i) => <div key={i}>{x}</div>)}</div>
        <div class="scroll"><table>
          <thead><tr><th>metric</th><th>{prun.date.slice(5)}</th><th>{run.date.slice(5)}</th></tr></thead>
          <tbody>{s.shown.map(key => {
            const a = s.value(c, key, p), b = s.value(c, key, e);
            if (a === null && b === null) return null;
            const d = s.metric(key), sc = scaleOf(d.unit, [a, b], 4);
            const past = Math.abs((b ?? 0) - (a ?? 0)) > floor(s, c, key, p, e);
            return <tr key={key}><td>{d.label}<Unit unit={sc.unit} /></td><Num value={a} isBase pct better={d.better} scale={sc} />
              <Num value={b} base={a} pct better={past ? d.better : null} tol={tolerance(m, s, key, R)} scale={sc} /></tr>;
          })}</tbody>
        </table></div>
        <p class="note gap-above">{same ? "Same commit: the difference is the session. " : ""}To confirm, interleaved in one session{same ? "" : ", the two commits"}:</p>
        <pre class="cmd">{cmd}</pre>
      </>
    );
  }
  return (
    <Panel title={<>{line} in <RunLabel run={run} /> <span class="count">{run.machine}</span></>}>
      <dl class="meta">
        <dt>{def.label}</dt>
        <dd>{withUnit(best, sc)}{reps && reps.length > 1 ? ` · best of ${reps.length}: ${Array.from(reps).map(x => num(x, sc)).join(", ")}; median ${withUnit(median(reps), sc)}, spread ${pct(Math.max(...reps) / Math.min(...reps) - 1, false)}` : ""}</dd>
        {off !== null ? <><dt>off CPU</dt><dd>{pct(off, false)} of the wall time</dd></> : null}
      </dl>
      {against ?? <p class="note gap-above">The first run of this case in scope.</p>}
      <p class="note gap-above">
        {run.href ? <><a href={`${run.href}raw/${s.name}/`}>raw output</a> · </> : null}
        <a href="#" onClick={ev => { ev.preventDefault(); navigate({ run: run.id, tab: "overview", point: "" }); }}>show this run</a>
      </p>
    </Panel>
  );
}

function CaseView({ v }: { v: View }) {
  const { m, run, suite: s, c } = v;
  const entries = m.entriesOf(s, run), params = Object.entries(s.params[c] || {});
  return (
    <>
      <Panel title={<><span class="name">{s.cases[c]}</span> <FlagMarks flags={v.flags.of(s, c)} /> <span class="count">{s.title}</span></>}>
        {params.length ? <div class="params">{params.map(([a, b]) => <span key={a}>{a}={b}</span>)}</div> : null}
        <p class="note"><RunLabel run={m.runs[run]} />: the best of each variant's repetitions against the reference, green better and red worse; in bold the variant ahead of the others past the metric's noise. Click a metric to follow it over the runs.</p>
        {entries.length ? <><MetricTable v={v} c={c} /><Repetitions v={v} c={c} /></> : <p class="note">Not in this run.</p>}
        {entries.filter(e => s.error(c, e) !== null).map(e => <p key={e} class="warn">{m.label(e)}: {s.error(c, e)}</p>)}
      </Panel>
      <Trend v={v} c={c} />
    </>
  );
}

export function Cases({ v }: { v: View }) {
  const view = { ...v, metric: metricOf(v.suite, v.r.metric) };
  return (
    <div class="split">
      <CaseList v={view} />
      <div class="stack">{view.c >= 0 ? <CaseView v={view} /> : <SuiteView v={view} />}</div>
    </div>
  );
}
