//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { between, isFailure, tolerance, type Change } from "../analysis/changes";
import { pct } from "../analysis/explain";
import { gmean, ratio } from "../analysis/stats";
import type { Suite } from "../data/model";
import { navigate } from "../state/route";
import type { View } from "../state/view";
import { scaleOf, type Scale } from "./format";

/** The scales of rows shown together, one per kind (a metric): its numbers
 *  compare down the table. `one` when every row is of one kind, whose unit
 *  is then the columns', not each row's. */
function scalesOf<T>(rows: T[], kind: (x: T) => string, unit: (x: T) => string, values: (x: T) => (number | null)[]) {
  const by = new Map<string, T[]>();
  for (const x of rows) (by.get(kind(x)) ?? by.set(kind(x), []).get(kind(x))!).push(x);
  const scales = new Map<string, Scale>([...by].map(([k, xs]) => [k, scaleOf(unit(xs[0]), xs.flatMap(values))]));
  return { of: (x: T) => scales.get(kind(x))!, one: scales.size === 1 ? [...scales.values()][0] : null };
}
import { FlagMarks, Icon, Num, paged, Pager, Panel, RunLabel, Seg, Select, Under } from "./parts";

export const openCase = (s: Suite, name: string) => navigate({ tab: "cases", suite: s.name, case: name, point: "" });

function CaseLink(props: { s: Suite; name: string; text?: string }) {
  return <a href="#" onClick={e => { e.preventDefault(); openCase(props.s, props.name); }}>{props.text ?? props.name}</a>;
}

function Tiles({ v }: { v: View }) {
  const { m, run } = v;
  return (
    <div class="tiles">
      {m.suites.filter(s => m.entriesOf(s, run).length).map(s => {
        const entries = m.entriesOf(s, run), cases = s.cases.map((_, c) => c).filter(c => s.ran(c, entries));
        const ref = entries.find(e => m.reference(e) === e), def = s.primary ? s.metric(s.primary) : null;
        let wins = 0, n = 0;
        if (ref !== undefined && def?.better && s.primary) {
          for (const c of cases) {
            const vals = entries.map(e => s.value(c, s.primary!, e)).filter((x): x is number => x !== null);
            if (vals.length < 2) continue;
            n++;
            if (s.value(c, s.primary, ref) === (def.better === "lower" ? Math.min(...vals) : Math.max(...vals))) wins++;
          }
        }
        const counts = v.flags.count(s, cases);
        return (
          <button key={s.name} class="tile" onClick={() => navigate({ tab: "cases", suite: s.name, case: "", point: "" })}>
            <h3>{s.title} <span class="count">{cases.length}</span></h3>
            {n ? <div class="row"><span>{m.label(ref!)} best in</span><span>{wins} of {n}</span></div> : null}
            {entries.filter(e => e !== ref && m.reference(e) !== null).slice(0, 4).map(e => (
              <div class="row" key={e}><span>{m.label(e)}</span>
                <Num as="span" value={null} better={def?.better ?? null} tol={s.primary ? tolerance(m, s, s.primary, run) : undefined}
                  ratio={gmean(cases.map(c => ratio(s.value(c, s.primary!, e), s.value(c, s.primary!, m.reference(e)))))} forceRel /></div>
            ))}
            <div class="row"><span>{Object.keys(counts).length ? <FlagMarks flags={{}} counts={counts} /> : <span class="muted">nothing stands out</span>}</span></div>
          </button>
        );
      })}
    </div>
  );
}

function Gaps({ v }: { v: View }) {
  const { m, r, run } = v;
  let gaps = m.gapsOf(run).filter(g => (!r.gapSuite || g.suite === r.gapSuite) && (g.ratio ?? Infinity) >= r.gapMin);
  gaps = gaps.sort(r.gapSort === "ratio" ? (a, b) => (b.ratio ?? Infinity) - (a.ratio ?? Infinity)
    : r.gapSort === "suite" ? (a, b) => a.suite.localeCompare(b.suite) || (b.ratio ?? 0) - (a.ratio ?? 0) : (a, b) => a.case.localeCompare(b.case));
  const suites = m.suites.filter(s => m.entriesOf(s, run).length);
  const page = paged(gaps, r.gapPage);
  // a scale per unit of the suites' metrics: one unit, and it is the columns'
  const unitOf = (g: (typeof gaps)[number]) => { const s = m.suite(g.suite)!; return s.primary ? s.metric(s.primary).unit : ""; };
  const gs = scalesOf(page, unitOf, unitOf, g => [g.theirs, g.ours]);
  return (
    <Panel title={<>Gaps <span class="count">{gaps.length}</span></>}
      note="Cases where the reference's best is behind the best other variant by more than its noise, against that variant, with the counters where it spends more.">
      <div class="controls">
        <Select label="Suite" value={r.gapSuite} options={[["", "every suite"], ...suites.map(s => [s.name, s.title] as [string, string])]}
          onChange={x => navigate({ gapSuite: x, gapPage: 0 })} id="gap-suite" />
        <div class="field"><label for="gap-min">Ratio at least</label>
          <input id="gap-min" type="number" step="0.01" min="1" value={r.gapMin}
            onChange={e => navigate({ gapMin: Number((e.currentTarget as HTMLInputElement).value) || 1, gapPage: 0 })} /></div>
        <Select label="Sort by" value={r.gapSort} options={[["ratio", "ratio"], ["suite", "suite"], ["case", "case"]]}
          onChange={x => navigate({ gapSort: x, gapPage: 0 })} id="gap-sort" />
      </div>
      {gaps.length ? (
        <div class="scroll"><table>
          <thead><tr><th>case</th><th>suite</th><th>best other</th><th>value<Under>{gs.one?.unit}</Under></th><th>reference</th><th>value<Under>{gs.one?.unit}</Under></th><th class="plain">where the reference spends more</th></tr></thead>
          <tbody>{page.map((g, i) => {
            const s = m.suite(g.suite)!, def = s.primary ? s.metric(s.primary) : null, sc = gs.of(g);
            return (
              <tr key={i}><td class="name"><CaseLink s={s} name={g.case} /></td><td>{s.title}</td>
                <td>{m.label(g.who)}</td><Num value={g.theirs} isBase better={def?.better ?? null} scale={sc} unit={!gs.one} />
                <td>{m.label(g.ref)}</td><Num value={g.ours} base={g.theirs} better={def?.better ?? null} tol={0} scale={sc} unit={!gs.one} />
                <td class="text">{g.reasons.join("; ") || "no counter stands out"}</td></tr>
            );
          })}</tbody>
        </table></div>
      ) : <p class="note">None.</p>}
      <Pager page={r.gapPage} total={gaps.length} onPage={p => navigate({ gapPage: p })} />
    </Panel>
  );
}

function Changes({ v }: { v: View }) {
  const { m, r, run, vs } = v;
  if (vs === null) return (
    <Panel title="Changes">
      <p class="note">{r.vs === "none" ? "Not compared with another run: choose one under Against." : "No earlier run in scope to compare with: widen the scope (machine, branch, quick runs) or choose one under Against."}</p>
    </Panel>
  );
  const all = between(m, run, vs);
  const worse = all.filter(x => x.verdict === "worse").length, better = all.filter(x => x.verdict === "better").length;
  const shown = r.chKind === "all" ? all : all.filter(x => x.verdict === r.chKind);
  const page = paged(shown, r.chPage);
  // a scale per metric: one metric, and its unit is the columns'
  const cs = scalesOf(page.filter((x): x is Change => !isFailure(x)), x => `${x.suite.metric(x.key).label}\u0000${x.suite.metric(x.key).unit}`, x => x.suite.metric(x.key).unit, x => [x.was, x.now]);
  return (
    <Panel title={<>Changes since <RunLabel run={m.runs[vs]} /> <span class="count">{worse} worse, {better} better{all.length > worse + better ? `, ${all.length - worse - better} other` : ""}</span></>}
      note="Each metric of each case and variant that moved past its noise, and each case that newly failed. Times of different sessions move with the host; a case shows whether its counters moved with them.">
      <div class="controls">
        <Seg label="Changes" value={r.chKind} options={[["worse", `worse (${worse})`], ["better", `better (${better})`], ["all", "all"]]}
          onChange={x => navigate({ chKind: x, chPage: 0 })} />
      </div>
      {shown.length ? (
        <div class="scroll"><table>
          <thead><tr><th>case</th><th>variant</th><th class="plain">metric</th><th>was<Under>{cs.one?.unit}</Under></th><th>now<Under>{cs.one?.unit}</Under></th></tr></thead>
          <tbody>{page.map((x, i) => {
            if (isFailure(x)) return (
              <tr key={i}><td class="name"><CaseLink s={x.suite} name={x.suite.cases[x.c]} text={`${x.suite.name} · ${x.suite.cases[x.c]}`} /></td>
                <td>{m.label(x.entry)}</td><td class="text">failed</td><td class="text" colSpan={2}>{x.error}</td></tr>
            );
            const def = x.suite.metric(x.key), sc = cs.of(x);
            return (
              <tr key={i}><td class="name"><CaseLink s={x.suite} name={x.suite.cases[x.c]} text={`${x.suite.name} · ${x.suite.cases[x.c]}`} /></td>
                <td>{m.label(x.entry)}</td><td class="text">{def.label}{cs.one ? null : <span class="muted"> {sc.unit}</span>}</td>
                <Num value={x.was} isBase pct better={def.better} scale={sc} /><Num value={x.now} base={x.was} pct better={def.better} tol={0} scale={sc} /></tr>
            );
          })}</tbody>
        </table></div>
      ) : <p class="note">Nothing.</p>}
      <Pager page={r.chPage} total={shown.length} onPage={p => navigate({ chPage: p })} />
    </Panel>
  );
}

function Unsteady({ v }: { v: View }) {
  const { m, run } = v;
  const rows: [Suite, number][] = [];
  for (const s of m.suites) {
    const entries = m.entriesOf(s, run);
    if (!entries.length) continue;
    for (let c = 0; c < s.cases.length; c++) { const f = v.flags.of(s, c); if (f.noisy || f.host) rows.push([s, c]); }
  }
  if (!rows.length) return null;
  return (
    <Panel title={<>Unsteady <span class="count">{rows.length}</span></>}
      note={<>Repetitions spread widely (<Icon name="noisy" />), or the run was off CPU much of its time (<Icon name="host" />): their times say more about the host than the code.</>}>
      <div class="scroll"><table><tbody>{rows.slice(0, 100).map(([s, c]) => (
        <tr key={`${s.name}/${c}`}><td class="name"><CaseLink s={s} name={s.cases[c]} text={`${s.name} · ${s.cases[c]}`} /></td>
          <td class="text"><FlagMarks flags={v.flags.of(s, c)} /></td>
          <td class="num">{m.entriesOf(s, run).map(e => pct(s.primary ? s.value(c, s.primary + "_spread", e) : null, false)).join(" ")}</td></tr>
      ))}</tbody></table></div>
    </Panel>
  );
}

function Failures({ v }: { v: View }) {
  const { m, run } = v;
  const rows: { s?: Suite; suite: string; name: string; why: string }[] = [];
  for (const s of m.suites) for (let c = 0; c < s.cases.length; c++) {
    const errs = m.entriesOf(s, run).filter(e => s.error(c, e) !== null);
    if (errs.length) rows.push({ s, suite: s.name, name: s.cases[c], why: errs.map(e => `${m.label(e)}: ${s.error(c, e)}`).join("; ") });
  }
  for (const d of m.data.disagreements.filter(d => d.run === run)) {
    rows.push({ s: m.suite(d.suite), suite: d.suite, name: d.case, why: `disagreement on ${d.key}: ${Object.entries(d.values).map(([k, xs]) => `${k} ${xs.join(", ")}`).join("; ")}` });
  }
  if (!rows.length) return null;
  return (
    <Panel title={<>Failures <span class="count">{rows.length}</span></>}>
      <div class="scroll"><table class="text"><tbody>{rows.slice(0, 200).map((x, i) => (
        <tr key={i}><td>{x.suite}</td><td class="name">{x.s ? <CaseLink s={x.s} name={x.name} /> : x.name}</td><td>{x.why}</td></tr>
      ))}</tbody></table></div>
    </Panel>
  );
}

export function Overview({ v }: { v: View }) {
  const { m, run, vs } = v, r = m.runs[run];
  return (
    <div class="stack">
      <Panel title={<><RunLabel run={r} /> <span class="muted light">{r.machine}{r.branch ? ` · ${r.branch}` : ""}{r.quick ? " · quick" : ""}</span></>}
        note={<>{m.byRun[run].length} variants, the best of {r.repetitions ?? "?"} repetitions of each case, reference {r.reference}{vs !== null ? <>; compared with <RunLabel run={m.runs[vs]} /></> : null}.</>}>
        <Tiles v={v} />
      </Panel>
      <Gaps v={v} />
      <Changes v={v} />
      <Unsteady v={v} />
      <Failures v={v} />
    </div>
  );
}
