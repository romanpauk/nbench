//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { navigate } from "../state/route";
import type { View } from "../state/view";
import { Commit, Panel, RunLabel } from "./parts";

export function Runs({ v }: { v: View }) {
  const { m, run } = v;
  const scope = new Set(v.scope);
  const tags = [...new Set(m.runs.flatMap(r => Object.keys(r.tags || {})))];
  const r = m.runs[run];
  const skipped = m.data.skipped.filter(k => k.run === run);
  return (
    <div class="stack">
      <Panel title={<>{m.runs.length} runs</>} note={`In scope: ${scope.size}, by the machine, branch, number of runs and quick runs chosen above. Click a run to show it.`}>
        <div class="scroll"><table class="text">
          <thead><tr><th>date</th><th>commit</th><th>branch</th><th>machine</th><th>cpu</th>{tags.map(t => <th key={t}>{t}</th>)}<th>variants</th><th>suites</th><th /></tr></thead>
          <tbody>{m.runs.map((x, R) => (
            <tr key={x.id} class={`click${R === run ? " on" : ""}`} style={scope.has(R) ? undefined : { opacity: 0.55 }}
              onClick={() => navigate({ run: x.id, point: "" })}>
              <td>{x.date}{x.quick ? " (quick)" : ""}</td><td class="name"><Commit commit={x.commit + (x.dirty ? "+" : "")} url={x.commit_url} /></td><td>{x.branch}</td>
              <td>{x.machine}</td><td>{x.cpu}</td>{tags.map(t => <td key={t}>{x.tags?.[t] ?? ""}</td>)}
              <td>{x.order.join(", ")}</td><td>{m.suites.filter(s => m.entriesOf(s, R).length).map(s => s.name).join(", ")}</td>
              <td>{x.href ? <a href={`${x.href}report.md`} onClick={e => e.stopPropagation()}>report.md</a> : null}</td>
            </tr>
          ))}</tbody>
        </table></div>
      </Panel>
      <Panel title={<RunLabel run={r} />}>
        <dl class="meta">
          <dt>machine</dt><dd>{r.machine}: {r.cpu}, kernel {r.kernel}, CPUs {r.cpus}</dd>
          <dt>repetitions</dt><dd>{r.repetitions}, at least {r.min_time} each{r.quick ? ", quick" : ""}{r.serial ? ", one at a time" : ", side by side"}</dd>
          {r.filter ? <><dt>filter</dt><dd>{r.filter}</dd></> : null}
          <dt>reference</dt><dd>{r.reference}</dd>
        </dl>
        <div class="scroll gap-above"><table class="text">
          <thead><tr><th>variant</th><th>dimensions</th><th>artifact</th><th>sha256</th><th>package</th><th>values</th></tr></thead>
          <tbody>{m.byRun[run].map(e => {
            const en = m.entries[e], info = r.variants[en.name];
            return (
              <tr key={e}><td>{en.name}</td>
                <td>{Object.entries(en.dims).filter(([d]) => !["machine", "branch", "commit"].includes(d)).map(([d, x]) => `${d}=${x}`).join(" ")}</td>
                <td>{info?.artifact || "–"}</td><td class="name">{info?.sha256 ?? ""}</td><td>{info?.package ?? ""}</td>
                <td>{Object.entries(info?.values ?? {}).map(([a, b]) => `${a}=${b}`).join(" ")}</td></tr>
            );
          })}</tbody>
        </table></div>
        {skipped.length ? <>
          <h3 class="gap-above">Skipped</h3>
          <div class="scroll"><table class="text"><tbody>{skipped.map((k, i) => (
            <tr key={i}><td>{k.suite}</td><td>{k.case}</td><td>{k.variant || "–"}</td><td>{k.reason}</td></tr>
          ))}</tbody></table></div>
        </> : null}
      </Panel>
    </div>
  );
}
