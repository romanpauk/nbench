//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import { useEffect } from "preact/hooks";
import type { Model } from "../data/model";
import { navigate, route, type Tab } from "../state/route";
import { view, type View } from "../state/view";
import { Cases, isOpen, listed } from "./cases";
import { Compare } from "./compare";
import { Overview } from "./overview";
import { RunLabel, Select, ShowSwitch } from "./parts";
import { Runs } from "./runs";

const TABS: [Tab, string][] = [["overview", "Overview"], ["cases", "Cases"], ["compare", "Compare"], ["runs", "Runs"]];

function ContextBar({ v }: { v: View }) {
  const { m, r } = v;
  const machines = [...new Set(m.runs.map(x => x.machine))], branches = [...new Set(m.runs.map(x => x.branch).filter(Boolean))];
  const many = m.runs.length > 1, auto = m.previous(v.run);
  const others = m.runs.map((x, i) => [x, i] as const).filter(([, i]) => i !== v.run).reverse();
  return (
    <div class="context" role="toolbar" aria-label="Context">
      <Select label="Run" id="run" hidden={!many} value={m.runs[v.run].id}
        options={m.runs.map(x => [x.id, x.label + (x.quick ? " (quick)" : "")] as [string, string]).reverse()}
        onChange={x => navigate({ run: x, point: "" })} />
      <Select label="Against" id="vs" hidden={!many} value={r.vs}
        options={[["auto", `previous run${auto !== null ? ` (${m.runs[auto].date.slice(5)})` : ""}`], ["none", "nothing"],
          ...others.map(([x]) => [x.id, x.label] as [string, string])]}
        onChange={x => navigate({ vs: x })} />
      <Select label="Machine" id="machine" hidden={machines.length < 2} value={r.machine}
        options={[["", "every machine"], ...machines.map(x => [x, x] as [string, string])]} onChange={x => navigate({ machine: x })} />
      <Select label="Branch" id="branch" hidden={branches.length < 2} value={r.branch}
        options={[["", "every branch"], ...branches.map(x => [x, x] as [string, string])]} onChange={x => navigate({ branch: x })} />
      <Select label="Runs" id="last" hidden={m.runs.length < 11} value={r.last}
        options={[[0, `all ${m.runs.length}`], ...[10, 30, 100].filter(n => n < m.runs.length).map(n => [n, `last ${n}`] as [number, string])]}
        onChange={x => navigate({ last: x })} />
      {m.runs.some(x => x.quick) && !m.runs.every(x => x.quick) ? (
        <div class="field"><label><input type="checkbox" checked={r.quick} onChange={e => navigate({ quick: (e.currentTarget as HTMLInputElement).checked })} /> quick runs</label></div>
      ) : null}
      <div class="field push"><span class="lab">Values</span><ShowSwitch /></div>
    </div>
  );
}

/** j and k move through the cases' list, / finds. */
function useKeys(v: View) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = /INPUT|SELECT|TEXTAREA/.test((e.target as HTMLElement)?.tagName ?? "");
      if (v.r.tab !== "cases" || typing || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "/") { e.preventDefault(); document.getElementById("filter")?.focus(); return; }
      if (e.key !== "j" && e.key !== "k") return;
      const all = listed(v).flatMap(({ s, cases }) => (isOpen(v, s) ? cases.map(c => [s, c] as const) : []));
      const i = all.findIndex(([s, c]) => s === v.suite && c === v.c);
      const next = all[Math.max(0, Math.min(all.length - 1, i + (e.key === "j" ? 1 : -1)))];
      if (next) navigate({ suite: next[0].name, case: next[0].cases[next[1]], point: "" });
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [v]);
}

export function App({ m }: { m: Model }) {
  const v = view(m, route.value);
  useKeys(v);
  const first = m.runs[0], last = m.runs[m.runs.length - 1];
  return (
    <>
      <header class="top">
        <h1>{m.project ? `${m.project} bench` : "bench"}</h1>
        <div class="sub">{m.runs.length > 1 ? `${m.runs.length} runs, ${first.date} to ${last.date}` : <><RunLabel run={first} /> · {first.machine}</>}</div>
        {m.back ? <a class="sub" href={m.back}>every run</a> : null}
      </header>
      <div class="bar">
        <ContextBar v={v} />
        <nav class="tabs" role="tablist">
          {TABS.map(([t, text]) => <button key={t} role="tab" aria-selected={v.r.tab === t} onClick={() => navigate({ tab: t })}>{text}</button>)}
        </nav>
      </div>
      <main>
        {v.r.tab === "cases" ? <Cases v={v} /> : v.r.tab === "compare" ? <Compare v={v} /> : v.r.tab === "runs" ? <Runs v={v} /> : <Overview v={v} />}
      </main>
    </>
  );
}
