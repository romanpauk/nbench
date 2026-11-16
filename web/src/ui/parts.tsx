import type { ComponentChildren } from "preact";
import { FLAGS, type Flags } from "../analysis/flags";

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
