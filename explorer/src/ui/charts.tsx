//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

import * as Plot from "@observablehq/plot";
import { useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Band } from "../analysis/noise";
import { median } from "../analysis/stats";
import { num, scaleOf, sig, tick, withUnit, type Scale } from "./format";

/** A chart's numbers: ratios with ×, else on the scale of all it draws. */
function numbers(series: Series[], rel: boolean | undefined, unit: string | undefined) {
  const sc: Scale | null = rel ? null : scaleOf(unit ?? "", series.flatMap(s => [...s.points, ...(s.ranges ?? []).flatMap(r => r ?? [])]), 4);
  return {
    // the axis in the scale's unit, so its ticks are round in it
    y: { label: sc ? sc.unit || null : null, transform: (v: number) => v / (sc?.factor ?? 1), tickFormat: (v: number) => tick(v) + (sc ? "" : "×") },
    text: (v: number | null) => (sc ? withUnit(v, sc) : v === null ? "–" : sig(v, 4) + "×"),
    plain: (v: number) => (sc ? num(v, sc) : sig(v)),
  };
}

export interface Series {
  key: string;
  color: string;
  points: (number | null)[];
  /** worst, best and median of each point's repetitions */
  ranges?: ([number, number, number] | null)[];
}

/** The element's width, measured before the first paint and on resize. */
function useWidth(ref: { current: HTMLElement | null }): number {
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => setWidth(el.clientWidth));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return width;
}

const STYLE = { background: "transparent", color: "var(--muted)", fontFamily: "var(--sans)", fontSize: "11.5px", overflow: "visible" };

export function Legend(props: { series: { key: string; color: string }[] }) {
  if (props.series.length < 2) return null;
  return (
    <div class="legend">
      {props.series.map(s => <span key={s.key}><i style={{ background: s.color }} />{s.key}</span>)}
    </div>
  );
}

/** A metric over the runs: each point a run's best, its repetitions' range
 *  and median beside it, the noise band of one line, its steps, and the
 *  selected run. A click picks the nearest run. */
export function TrendChart(props: {
  labels: string[]; series: Series[]; band?: Band; focus?: string; picked?: number; rel?: boolean;
  unit?: string; tip: (j: number) => string; onPick?: (j: number) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const width = useWidth(ref);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !width) return;
    const n = props.series.length, off = (k: number) => (n > 1 ? (k - (n - 1) / 2) * 0.1 : 0);
    const marks: Plot.Markish[] = [];
    if (props.band) {
      const rows = props.band.lo.map((lo, j) => ({ x: j, lo: lo ?? NaN, hi: props.band!.hi[j] ?? NaN }));
      marks.push(Plot.areaY(rows, { x: "x", y1: "lo", y2: "hi", fill: "var(--accent)", fillOpacity: 0.12 }));
    }
    if (props.picked !== undefined && props.picked >= 0) {
      marks.push(Plot.ruleX([props.picked], { stroke: "var(--accent)", strokeWidth: 2, strokeOpacity: 0.5 }));
    }
    marks.push(Plot.ruleY(props.rel ? [1] : [], { stroke: "var(--line)" }));
    props.series.forEach((s, k) => {
      const rows = s.points.map((y, j) => ({ x: j + off(k), j, y: y ?? NaN, r: s.ranges?.[j] ?? null }));
      const ranged = rows.filter(d => d.r);
      marks.push(Plot.ruleX(ranged, { x: "x", y1: d => d.r![0], y2: d => d.r![1], stroke: s.color, strokeWidth: 2, strokeOpacity: 0.5 }));
      marks.push(Plot.link(ranged, { x1: d => d.x - 0.06, x2: d => d.x + 0.06, y1: d => d.r![2], y2: d => d.r![2], stroke: s.color, strokeWidth: 2 }));
      const faded = props.focus !== undefined && s.key !== props.focus;
      marks.push(Plot.line(rows, { x: "x", y: "y", stroke: s.color, strokeWidth: 2, strokeOpacity: faded ? 0.45 : 1 }));
      marks.push(Plot.dot(rows.filter(d => !Number.isNaN(d.y)), { x: "x", y: "y", fill: s.color, r: 4, stroke: "var(--surface)", strokeWidth: 2 }));
    });
    const focused = props.series.findIndex(s => s.key === props.focus);
    if (props.band && focused >= 0) {
      const s = props.series[focused];
      for (const worse of [true, false, null]) {
        for (const dir of ["up", "down"] as const) {
          const steps = props.band.steps.filter(st => st.worse === worse && st.dir === dir && s.points[st.at] !== null);
          marks.push(Plot.dot(steps, {
            x: st => st.at + off(focused), y: st => s.points[st.at]!, symbol: "triangle", r: 4.5, rotate: dir === "up" ? 0 : 180,
            dy: dir === "up" ? -13 : 13, fill: worse === null ? "var(--muted)" : worse ? "var(--bad)" : "var(--good)",
          }));
        }
      }
    }
    const fmt = numbers(props.series, props.rel, props.unit);
    const tipRows = props.labels.map((_, j) => ({ x: j, y: props.series.map(s => s.points[j]).find(v => v !== null) ?? NaN, j }));
    marks.push(Plot.tip(tipRows, Plot.pointerX({ x: "x", y: "y", title: d => props.tip(d.j) + "\n" + props.series.map(s => {
      const r = s.ranges?.[d.j];
      return `${s.key}: ${fmt.text(s.points[d.j])}${r ? ` (${fmt.plain(r[0])}–${fmt.plain(r[1])})` : ""}`;
    }).join("\n") })));
    const every = Math.max(1, Math.ceil(props.labels.length / Math.max(2, Math.floor(width / 96))));
    const ticks = props.labels.map((_, j) => j).filter(j => j % every === 0 || j === props.labels.length - 1);
    const plot = Plot.plot({
      width, height: 270, marginLeft: 64, marginRight: 20, marginTop: 16, style: STYLE,
      x: { domain: [-0.5, props.labels.length - 0.5], ticks, tickFormat: (j: number) => props.labels[j] ?? "", label: null },
      y: { grid: true, zero: false, ...fmt.y },
      marks,
    });
    el.replaceChildren(plot);
    if (!props.onPick) return;
    // on the container, before the chart's own pointer handling takes the click
    const pick = props.onPick;
    plot.style.cursor = "crosshair";
    const onClick = (event: Event) => {
      const e = event as MouseEvent;
      const scale = plot.scale("x") as { invert?: (v: number) => number } | undefined;
      if (!scale?.invert) return;
      const box = plot.getBoundingClientRect();
      const j = Math.round(scale.invert((e.clientX - box.left) * (width / box.width)));
      pick(Math.max(0, Math.min(props.labels.length - 1, j)));
    };
    el.addEventListener("click", onClick, { capture: true });
    return () => el.removeEventListener("click", onClick, { capture: true });
  }, [width, props.labels, props.series, props.band, props.focus, props.picked, props.rel, props.unit]);
  return (
    <div>
      <Legend series={props.series} />
      <div class="plot" ref={ref} />
    </div>
  );
}

/** A metric along a case parameter (threads, size), a line per variant. */
export function CurveChart(props: { values: string[]; series: Series[]; rel?: boolean; unit?: string; param: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const width = useWidth(ref);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !width) return;
    const marks: Plot.Markish[] = [Plot.ruleY(props.rel ? [1] : [], { stroke: "var(--line)" })];
    const fmt = numbers(props.series, props.rel, props.unit);
    for (const s of props.series) {
      const rows = s.points.map((y, j) => ({ x: props.values[j], y: y ?? NaN }));
      marks.push(Plot.line(rows, { x: "x", y: "y", stroke: s.color, strokeWidth: 2 }));
      marks.push(Plot.dot(rows.filter(d => !Number.isNaN(d.y)), { x: "x", y: "y", fill: s.color, r: 4, stroke: "var(--surface)", strokeWidth: 2, tip: true, title: d => `${s.key}\n${props.param}=${d.x}: ${fmt.text(d.y)}` }));
    }
    el.replaceChildren(Plot.plot({
      width, height: 240, marginLeft: 64, marginRight: 20, marginTop: 16, style: STYLE,
      x: { type: "point", domain: props.values, label: props.param, labelAnchor: "right" },
      y: { grid: true, zero: false, ...fmt.y },
      marks,
    }));
  }, [width, props.values, props.series, props.rel, props.unit]);
  return (
    <div>
      <Legend series={props.series} />
      <div class="plot" ref={ref} />
    </div>
  );
}

/** Every repetition of a value as a dot on one scale: the median a tick, the best filled. */
export function RepStrip(props: { reps: ArrayLike<number>; lo: number; hi: number; best: number | null; width?: number }) {
  const W = props.width ?? 120, H = 14, xs = Array.from(props.reps);
  const x = (v: number) => 4 + (props.hi > props.lo ? (v - props.lo) / (props.hi - props.lo) : 0.5) * (W - 8);
  const med = median(xs);
  return (
    <svg class="strip" width={W} height={H} role="img" aria-label={`${xs.length} repetitions from ${sig(Math.min(...xs))} to ${sig(Math.max(...xs))}`}>
      <line x1={x(Math.min(...xs))} x2={x(Math.max(...xs))} y1={7} y2={7} stroke="var(--line)" stroke-width={2} />
      {med !== null ? <line x1={x(med)} x2={x(med)} y1={2} y2={12} stroke="var(--muted)" stroke-width={1.5} /> : null}
      {xs.map((v, i) => <circle key={i} cx={x(v)} cy={7} r={3} fill={v === props.best ? "var(--accent)" : "var(--muted)"} />)}
    </svg>
  );
}
