import type { ComponentChildren } from "preact";
import { FLAGS, type Flags } from "../analysis/flags";
import { pct } from "../analysis/explain";
import { ratio } from "../analysis/stats";
import { navigate, route, type Show } from "../state/route";
import { heat, ratioText, sig } from "./format";

export function Select<T extends string | number>(props: {
  label: string; value: T; options: [T, string][]; onChange: (v: T) => void; id?: string; hidden?: boolean;
}) {
  if (props.hidden) return null;
  const id = props.id ?? `select-${props.label.toLowerCase().replace(/\W+/g, "-")}`;
  return (
    <div class="field">
      <label for={id}>{props.label}</label>
      <select id={id} value={String(props.value)}
        onChange={e => {
          const raw = (e.currentTarget as HTMLSelectElement).value;
          const found = props.options.find(([v]) => String(v) === raw);
          props.onChange(found ? found[0] : (raw as T));
        }}>
        {props.options.map(([v, text]) => <option key={String(v)} value={String(v)}>{text}</option>)}
      </select>
    </div>
  );
}

export function Seg<T extends string>(props: { label: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div class="seg" role="group" aria-label={props.label}>
      {props.options.map(([v, text]) => (
        <button key={v} aria-pressed={props.value === v} onClick={() => props.onChange(v)}>{text}</button>
      ))}
    </div>
  );
}

export const PAGE = 50;

export function Pager(props: { page: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(props.total / PAGE)), page = Math.min(props.page, pages - 1);
  if (props.total <= PAGE) return null;
  return (
    <div class="pager">
      <button disabled={page <= 0} onClick={() => props.onPage(page - 1)}>‹ previous</button>
      <span class="count">{page * PAGE + 1}–{Math.min(props.total, (page + 1) * PAGE)} of {props.total}</span>
      <button disabled={page >= pages - 1} onClick={() => props.onPage(page + 1)}>next ›</button>
    </div>
  );
}

export function paged<T>(items: T[], page: number): T[] {
  const pages = Math.max(1, Math.ceil(items.length / PAGE));
  const p = Math.min(page, pages - 1);
  return items.slice(p * PAGE, (p + 1) * PAGE);
}

/** The icon of a flag: drawn, so it looks the same whatever fonts a viewer has. */
export function Icon(props: { name: keyof Flags | "open" | "closed" | "up" | "down" }) {
  const d: Record<string, string> = {
    gap: "M6 2 L11 10 H1 Z", up: "M6 2 L11 10 H1 Z", down: "M6 10 L11 2 H1 Z",
    worse: "M6 1 V11 M2 5 L6 1 L10 5", better: "M6 1 V11 M2 7 L6 11 L10 7",
    noisy: "M1 7 Q3.5 2 6 6 T11 5", host: "M3.5 2 V10 M8.5 2 V10", error: "M2 2 L10 10 M10 2 L2 10",
    open: "M2 4 L6 8 L10 4", closed: "M4 2 L8 6 L4 10",
  };
  const filled = props.name === "gap" || props.name === "up" || props.name === "down";
  return (
    <svg class={`icon icon-${props.name}`} width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
      <path d={d[props.name]} fill={filled ? "currentColor" : "none"} stroke={filled ? "none" : "currentColor"} stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
  );
}

export function FlagMarks(props: { flags: Flags; counts?: Partial<Record<keyof Flags, number>> }) {
  return (
    <span class="flags">
      {FLAGS.filter(([k]) => props.counts ? props.counts[k] : props.flags[k]).map(([k, why]) => (
        <span key={k} class={`flag ${k}`} title={why}><Icon name={k} />{props.counts ? props.counts[k] : null}</span>
      ))}
    </span>
  );
}

export function Panel(props: { title?: ComponentChildren; note?: ComponentChildren; children?: ComponentChildren }) {
  return (
    <section class="panel">
      {props.title ? <h2>{props.title}</h2> : null}
      {props.note ? <p class="note">{props.note}</p> : null}
      {props.children}
    </section>
  );
}

export function Unit(props: { unit: string }) {
  return props.unit ? <span class="muted"> {props.unit}</span> : null;
}

/** A number against what it is compared with (`base`, or a ratio given):
 *  colored better or worse by the metric's direction past `tol`, and shown
 *  as the value, relative (a ratio, or a change for `pct`), or both, as the
 *  bar above the tabs says. The compared-with one itself is `isBase`. */
export function Num(props: {
  value: number | null; base?: number | null; ratio?: number | null; better: "lower" | "higher" | null;
  isBase?: boolean; pct?: boolean; tol?: number; strong?: boolean; digits?: number; as?: "td" | "span"; title?: string;
  /** a ratio alone, with no value to show (a geometric mean of ratios) */
  forceRel?: boolean;
}) {
  const show = props.forceRel ? "rel" : route.value.show;
  const r = props.ratio !== undefined ? props.ratio
    : props.base === undefined ? undefined
    : props.base === 0 && props.value !== null && props.value !== 0 ? Infinity : ratio(props.value, props.base);
  const value = sig(props.value, props.digits);
  const rel = r === undefined ? null : props.pct ? (r === Infinity ? "∞" : pct(r === null ? null : r - 1)) : ratioText(r);
  const h = props.isBase || r === undefined ? { class: "num" } : heat(r, props.better, props.tol);
  let body;
  // the compared-with one is 1× of itself (a change table's earlier run keeps its value)
  const one = props.isBase && !props.pct && props.value !== null;
  if (one && show === "rel") body = "1×";
  else if (one && show === "both") body = <><span class="v">{value}</span><span class="r">1×</span></>;
  else if (props.isBase) body = value;
  else if (rel === null) body = value;
  else if (show === "abs") body = value;
  else if (show === "rel") body = rel;
  else body = <><span class="v">{value}</span><span class="r">{rel}</span></>;
  const cls = `${h.class}${show === "both" && (rel !== null || one) ? " both" : ""}${props.isBase ? " ref" : ""}${props.strong ? " best" : ""}`;
  const title = props.title ?? (show === "rel" ? value : show === "abs" && rel !== null && !props.isBase ? rel : undefined);
  const Tag = props.as ?? "td";
  return <Tag class={cls} style={h.style} title={title}>{body}</Tag>;
}

/** The switch of every number: its value, relative, or both. */
export function ShowSwitch() {
  return <Seg label="Values" value={route.value.show} options={[["abs", "Absolute"], ["rel", "Relative"], ["both", "Both"]]}
    onChange={x => navigate({ show: x as Show })} />;
}
