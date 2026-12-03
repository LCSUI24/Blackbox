"use client";
// Thin Recharts wrappers for the overview (design.md, Charts). Each chart has an aria-label
// summary plus a visually-hidden table (R3.3) and swaps to EmptyChart text when empty (R3.4).
import { useId, useSyncExternalStore, type ReactNode } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipContentProps,
  type TooltipValueType,
} from "recharts";
import { incidentRate } from "@/lib/format";
import type { LatencyPoint, Point, StatusClassCounts, Verdict, VerdictCounts } from "@/lib/types";

const C = {
  brand: "var(--color-brand)",
  incident: "var(--color-incident)",
  ok: "var(--color-ok)",
  warn: "var(--color-warn)",
  info: "var(--color-info)",
  muted: "var(--color-fg-muted)",
  subtle: "var(--color-fg-subtle)",
  line: "var(--color-line)",
  lineStrong: "var(--color-line-strong)",
  sunken: "var(--color-sunken)",
} as const;
const TICK = { fill: C.subtle, fontSize: 11, fontFamily: "var(--font-mono)" };
const MONO = "font-mono tabular-nums";

const REDUCED = "(prefers-reduced-motion: reduce)";
function subscribe(cb: () => void): () => void {
  const m = window.matchMedia(REDUCED);
  m.addEventListener("change", cb);
  return () => m.removeEventListener("change", cb);
}
/** False under reduced motion and during SSR (no draw-in before hydration). */
function useAnimate(): boolean {
  return !useSyncExternalStore(subscribe, () => window.matchMedia(REDUCED).matches, () => true);
}

/** Bucket start as UTC "HH:MM", or "MM-DD HH:MM" when the series spans more than a day. */
function bucketLabel(iso: string, long: boolean): string {
  const s = new Date(iso).toISOString();
  return long ? `${s.slice(5, 10)} ${s.slice(11, 16)}` : s.slice(11, 16);
}
function spansDays(ts: string[]): boolean {
  return ts.length > 1 && Date.parse(ts[ts.length - 1]) - Date.parse(ts[0]) > 86_400_000;
}
const ms = (v: number) => `${Math.round(v).toLocaleString("en-US")} ms`;
const n = (v: number) => v.toLocaleString("en-US");
const pct = (part: number, total: number) => `${((part / total) * 100).toFixed(1)}%`;

/** Text block shown in a chart's place when its range has no data. */
export function EmptyChart({ text }: { text: string }) {
  return (
    <div className="flex h-full min-h-40 items-center justify-center rounded-md border border-dashed border-line bg-sunken px-4 text-center text-sm text-fg-subtle">
      {text}
    </div>
  );
}

/** Chart well (`role="img"` + summary) followed by its screen-reader table. */
function Frame({
  summary,
  head,
  rows,
  height,
  children,
  legend,
}: {
  summary: string;
  head: [string, string];
  rows: [string, string][];
  height: string;
  children: ReactNode;
  legend?: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-2">
      <div role="img" aria-label={summary} className={`w-full ${height}`}>
        {children}
      </div>
      {legend}
      {/* sr-only on the wrapper: a <table> ignores the 1px width and would widen the page. */}
      <div className="sr-only">
      <table>
        <caption>{summary}</caption>
        <thead>
          <tr>
            <th scope="col">{head[0]}</th>
            <th scope="col">{head[1]}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([k, v]) => (
            <tr key={k}>
              <th scope="row">{k}</th>
              <td>{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </div>
  );
}

type TipProps = Partial<
  Pick<TooltipContentProps<TooltipValueType, string | number>, "active" | "payload" | "label">
> & {
  fmt: (v: number) => string;
  title?: (label: unknown) => string;
};
/** Dark tooltip: overlay surface, strong outline, mono values. */
function DarkTooltip({ active, payload, label, fmt, title }: TipProps) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border border-line-strong bg-overlay px-3 py-2 text-xs shadow-[0_8px_30px_rgba(0,0,0,0.5)]">
      {title ? <p className={`mb-1 text-fg-subtle ${MONO}`}>{title(label)}</p> : null}
      <ul className="flex flex-col gap-0.5">
        {payload.map((p) => (
          <li key={String(p.name)} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-fg-muted">
              <Swatch color={String(p.color ?? p.payload?.fill ?? C.subtle)} />
              {p.name}
            </span>
            <span className={`text-fg ${MONO}`}>{typeof p.value === "number" ? fmt(p.value) : "—"}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
function Swatch({ color }: { color: string }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 8 8" className="size-2 shrink-0">
      <rect width="8" height="8" rx="2" fill={color} />
    </svg>
  );
}
const CURSOR = { stroke: C.lineStrong, strokeDasharray: "3 3" };

/** Count over time (requests or incidents) as a gradient-filled area. */
export function AreaTrend({
  data,
  label,
  tone = "brand",
  empty = "No requests recorded in this range",
}: {
  data: Point[];
  label: string;
  tone?: "brand" | "incident";
  empty?: string;
}) {
  const id = useId();
  const animate = useAnimate();
  const total = data.reduce((s, p) => s + p.count, 0);
  if (total === 0) return <EmptyChart text={empty} />;
  const long = spansDays(data.map((p) => p.t));
  const peak = data.reduce((a, b) => (b.count > a.count ? b : a));
  const color = C[tone];
  const summary = `${label}: ${n(total)} total across ${data.length} buckets, peak ${n(peak.count)} at ${bucketLabel(peak.t, long)} UTC.`;
  return (
    <Frame
      summary={summary}
      head={["Bucket (UTC)", label]}
      rows={data.map((p) => [bucketLabel(p.t, long), n(p.count)])}
      height="h-44"
    >
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 8, right: 24, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.28} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke={C.line} strokeWidth={1} vertical={false} />
          <XAxis dataKey="t" tickFormatter={(t: string) => bucketLabel(t, long)} tick={TICK} tickLine={false} axisLine={{ stroke: C.line }} minTickGap={32} />
          <YAxis allowDecimals={false} tick={TICK} tickLine={false} axisLine={false} width={36} />
          <Tooltip cursor={CURSOR} content={(p) => <DarkTooltip {...p} fmt={n} title={(t) => `${bucketLabel(String(t), long)} UTC`} />} />
          <Area type="monotone" dataKey="count" name={label} stroke={color} strokeWidth={1.75} fill={`url(#${id})`} isAnimationActive={animate} activeDot={{ r: 3, strokeWidth: 0, fill: color }} />
        </AreaChart>
      </ResponsiveContainer>
    </Frame>
  );
}

/** p50 (solid) and p95 (dashed) latency over time; buckets without requests are gaps. */
export function LatencyLines({ data }: { data: LatencyPoint[] }) {
  const animate = useAnimate();
  const known = data.filter((p) => p.p50 !== null || p.p95 !== null);
  if (known.length === 0) return <EmptyChart text="No latency recorded in this range" />;
  const long = spansDays(data.map((p) => p.t));
  const max = (k: "p50" | "p95") => Math.max(...known.map((p) => p[k] ?? 0));
  const summary = `Latency over ${known.length} buckets with requests: highest p50 ${ms(max("p50"))}, highest p95 ${ms(max("p95"))}.`;
  const legend = (
    <ul className="flex gap-4 text-xs text-fg-muted">
      <li className="flex items-center gap-1.5">
        <svg aria-hidden="true" width="16" height="2"><line x1="0" y1="1" x2="16" y2="1" stroke={C.info} strokeWidth="2" /></svg>p50
      </li>
      <li className="flex items-center gap-1.5">
        <svg aria-hidden="true" width="16" height="2"><line x1="0" y1="1" x2="16" y2="1" stroke={C.warn} strokeWidth="2" strokeDasharray="4 3" /></svg>p95
      </li>
    </ul>
  );
  return (
    <Frame
      summary={summary}
      head={["Bucket (UTC)", "p50 / p95"]}
      rows={known.map((p) => [bucketLabel(p.t, long), `${p.p50 === null ? "—" : ms(p.p50)} / ${p.p95 === null ? "—" : ms(p.p95)}`])}
      height="h-44"
      legend={legend}
    >
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 24, bottom: 0, left: 0 }}>
          <CartesianGrid stroke={C.line} strokeWidth={1} vertical={false} />
          <XAxis dataKey="t" tickFormatter={(t: string) => bucketLabel(t, long)} tick={TICK} tickLine={false} axisLine={{ stroke: C.line }} minTickGap={32} />
          <YAxis tick={TICK} tickLine={false} axisLine={false} width={44} tickFormatter={(v: number) => `${Math.round(v)}`} unit="ms" />
          <Tooltip cursor={CURSOR} content={(p) => <DarkTooltip {...p} fmt={ms} title={(t) => `${bucketLabel(String(t), long)} UTC`} />} />
          <Line type="monotone" dataKey="p50" name="p50" stroke={C.info} strokeWidth={1.75} dot={{ r: 2, strokeWidth: 0, fill: C.info }} connectNulls={false} isAnimationActive={animate} />
          <Line type="monotone" dataKey="p95" name="p95" stroke={C.warn} strokeWidth={1.75} strokeDasharray="5 4" dot={{ r: 2, strokeWidth: 0, fill: C.warn }} connectNulls={false} isAnimationActive={animate} />
        </LineChart>
      </ResponsiveContainer>
    </Frame>
  );
}

const STATUS: Record<keyof StatusClassCounts, { label: string; color: string }> = {
  "1xx": { label: "1xx", color: C.muted },
  "2xx": { label: "2xx", color: C.ok },
  "3xx": { label: "3xx", color: C.info },
  "4xx": { label: "4xx", color: C.warn },
  "5xx": { label: "5xx", color: C.incident },
  none: { label: "No recorded status", color: C.subtle },
};
/** Non-zero status classes as horizontal bars, largest first (stable on ties). */
export function statusBars(c: StatusClassCounts) {
  return (Object.keys(STATUS) as (keyof StatusClassCounts)[])
    .map((k) => ({ key: k, ...STATUS[k], count: c[k] }))
    .filter((b) => b.count > 0)
    .sort((a, b) => b.count - a.count);
}
export function StatusBars({ counts }: { counts: StatusClassCounts }) {
  const animate = useAnimate();
  const bars = statusBars(counts);
  if (bars.length === 0) return <EmptyChart text="No requests recorded in this range" />;
  const total = bars.reduce((s, b) => s + b.count, 0);
  const summary = `Status classes across ${n(total)} requests: ${bars.map((b) => `${b.label} ${n(b.count)}`).join(", ")}.`;
  return (
    <Frame
      summary={summary}
      head={["Status class", "Requests"]}
      rows={bars.map((b) => [b.label, `${n(b.count)} (${pct(b.count, total)})`])}
      height="h-44"
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={bars} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 0 }} barCategoryGap={8}>
          <CartesianGrid stroke={C.line} strokeWidth={1} horizontal={false} />
          <XAxis type="number" allowDecimals={false} tick={TICK} tickLine={false} axisLine={{ stroke: C.line }} />
          <YAxis type="category" dataKey="label" tick={TICK} tickLine={false} axisLine={false} width={bars.some((b) => b.key === "none") ? 124 : 40} />
          <Tooltip cursor={{ fill: C.sunken }} content={(p) => <DarkTooltip {...p} fmt={(v) => `${n(v)} (${pct(v, total)})`} />} />
          <Bar dataKey="count" name="Requests" radius={[0, 3, 3, 0]} isAnimationActive={animate}>
            {bars.map((b) => (
              <Cell key={b.key} fill={b.color} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </Frame>
  );
}

type Slice = { name: string; value: number; fill: string };
/** Donut with a centered mono figure and a text legend (labels + counts, not color alone). */
function Donut({ slices, center, caption, summary, head, animate }: {
  slices: Slice[];
  center: string;
  caption: string;
  summary: string;
  head: [string, string];
  animate: boolean;
}) {
  const total = slices.reduce((s, x) => s + x.value, 0);
  const legend = (
    <ul className="flex flex-col gap-1 text-xs">
      {slices.map((s) => (
        <li key={s.name} className="flex items-center justify-between gap-3">
          <span className="flex items-center gap-1.5 text-fg-muted">
            <Swatch color={s.fill} />
            {s.name}
          </span>
          <span className={`text-fg ${MONO}`}>{n(s.value)}</span>
        </li>
      ))}
    </ul>
  );
  return (
    <Frame
      summary={summary}
      head={head}
      rows={slices.map((s) => [s.name, `${n(s.value)} (${pct(s.value, total)})`])}
      height="h-40"
      legend={legend}
    >
      <div className="relative h-full">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Tooltip content={(p) => <DarkTooltip {...p} fmt={(v) => `${n(v)} (${pct(v, total)})`} />} />
            <Pie data={slices} dataKey="value" nameKey="name" innerRadius="68%" outerRadius="92%" startAngle={90} endAngle={-270} paddingAngle={slices.filter((s) => s.value > 0).length > 1 ? 2 : 0} stroke="none" isAnimationActive={animate}>
              {slices.map((s) => (
                <Cell key={s.name} fill={s.fill} />
              ))}
            </Pie>
          </PieChart>
        </ResponsiveContainer>
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
          <span className={`text-lg font-semibold text-fg ${MONO}`}>{center}</span>
          <span className="text-[11px] text-fg-subtle">{caption}</span>
        </div>
      </div>
    </Frame>
  );
}

const VERDICT: Record<Verdict, { label: string; color: string }> = {
  VERIFIED: { label: "Verified", color: C.ok },
  NOT_VERIFIED: { label: "Not verified", color: C.incident },
  INCONCLUSIVE: { label: "Inconclusive", color: C.warn },
};
/** Verification outcomes in the range. */
export function VerdictDonut({ counts }: { counts: VerdictCounts }) {
  const animate = useAnimate();
  const slices = (Object.keys(VERDICT) as Verdict[])
    .map((k) => ({ name: VERDICT[k].label, value: counts[k], fill: VERDICT[k].color }))
    .filter((s) => s.value > 0);
  const total = slices.reduce((s, x) => s + x.value, 0);
  if (total === 0) return <EmptyChart text="No verifications recorded in this range" />;
  const summary = `${n(total)} verifications: ${slices.map((s) => `${s.name} ${n(s.value)}`).join(", ")}.`;
  return <Donut slices={slices} center={n(total)} caption="runs" summary={summary} head={["Verdict", "Verifications"]} animate={animate} />;
}

/** Share of traces that opened an incident. */
export function RateDonut({ incidents, traces }: { incidents: number; traces: number }) {
  const animate = useAnimate();
  if (traces === 0) return <EmptyChart text="No requests recorded in this range" />;
  const rate = incidentRate(incidents, traces);
  const slices = [
    { name: "With incident", value: incidents, fill: C.incident },
    { name: "Without incident", value: Math.max(0, traces - incidents), fill: C.lineStrong },
  ];
  const summary = `Incident rate ${rate}: ${n(incidents)} of ${n(traces)} traces opened an incident.`;
  return <Donut slices={slices} center={rate} caption="incident rate" summary={summary} head={["Traces", "Count"]} animate={animate} />;
}
