import {
  Activity as ActivityIcon,
  ArrowRight,
  ChartColumn,
  Layers,
  Percent,
  Play,
  ShieldCheck,
  Siren,
  Timer,
  Zap,
} from "lucide-react";
import Link from "next/link";
import { AreaTrend, LatencyLines, RateDonut, StatusBars, VerdictDonut } from "@/components/charts/LazyCharts";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { IncidentTable } from "@/components/IncidentTable";
import { ChartTile, MetricTile } from "@/components/MetricTile";
import { TriggerBars } from "@/components/TriggerBars";
import { FOCUS, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { formatUtc, incidentRate, relativeTime } from "@/lib/format";
import { guard } from "@/lib/guard";
import type { Activity, Range } from "@/lib/types";
export const dynamic = "force-dynamic";
type SearchParams = Promise<Record<string, string | string[] | undefined>>;
const RANGE_LABEL: Record<Range, string> = { "24h": "last 24 h", "7d": "last 7 d" };
const n = (v: number) => v.toLocaleString("en-US");
const ms = (v: number | null) => (v === null ? "—" : `${n(Math.round(v))} ms`);
// Staggered entrance; zeroed by the global reduced-motion rule.
const RISE = ["", "[animation-delay:40ms]", "[animation-delay:80ms]", "[animation-delay:120ms]", "[animation-delay:160ms]", "[animation-delay:200ms]"].map(
  (d) => `animate-rise ${d}`,
);

/** Two server-rendered links; the selected one carries `aria-current` (R3.2). */
function RangeToggle({ range }: { range: Range }) {
  return (
    <div role="group" aria-label="Time range" className="inline-flex rounded-md border border-line-strong bg-sunken p-0.5">
      {(["24h", "7d"] as const).map((r) => (
        <Link
          key={r}
          href={`/?range=${r}`}
          aria-current={r === range ? "true" : undefined}
          className={`inline-flex min-h-11 min-w-14 items-center justify-center rounded px-3 font-mono text-xs font-medium transition-colors duration-150 md:min-h-8 ${FOCUS} ${
            r === range ? "bg-overlay text-fg shadow-card" : "text-fg-muted hover:text-fg"
          }`}
        >
          {r}
        </Link>
      ))}
    </div>
  );
}

/** Non-zero status classes as "2xx 12 · 5xx 3", or null when the range is empty. */
function statusSummary(c: Activity["status_classes"]): string | null {
  const parts = (Object.entries(c) as [string, number][])
    .filter(([, v]) => v > 0)
    .map(([k, v]) => `${k === "none" ? "no status" : k} ${n(v)}`);
  return parts.length ? parts.join(" · ") : null;
}

/** Range totals under the hero chart; every value is from the Activity_API. */
function RangeStats({ a }: { a: Activity }) {
  const stats: [string, string][] = [
    ["Traces", n(a.traces_total)],
    ["With incident", n(a.traces_with_incident)],
    ["p50 latency", ms(a.latency_overall.p50)],
    ["p95 latency", ms(a.latency_overall.p95)],
  ];
  return (
    <dl className="mt-auto grid grid-cols-2 gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-4">
      {stats.map(([k, v]) => (
        <div key={k} className="flex flex-col gap-0.5 bg-sunken px-3 py-2">
          <dt className="text-[11px] uppercase tracking-[0.12em] text-fg-subtle">{k}</dt>
          <dd className="font-mono text-sm font-medium text-fg tabular-nums">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function PlaygroundCta({ className }: { className: string }) {
  return (
    <Link
      href="/demo"
      className={`group relative flex min-w-0 flex-col justify-between gap-4 overflow-hidden rounded-lg border border-brand/40 bg-surface bg-sheen p-4 shadow-card transition-[border-color,transform] duration-200 before:absolute before:inset-x-0 before:top-0 before:h-px before:bg-linear-to-r before:from-transparent before:via-brand before:to-transparent hover:border-brand active:translate-y-px ${FOCUS} ${className}`}
    >
      <span className="flex items-center gap-2.5">
        <span aria-hidden="true" className="grid size-7 place-items-center rounded-md bg-brand text-canvas">
          <Play className="size-4 fill-canvas" />
        </span>
        <span className="text-sm font-semibold text-fg">Break a checkout</span>
      </span>
      <span className="text-sm leading-relaxed text-fg-muted">
        Run the synthetic checkout on buggy or fixed code and watch BlackBox record the failure.
      </span>
      <span className="inline-flex items-center gap-1 font-mono text-xs font-medium text-brand">
        Open playground
        <ArrowRight aria-hidden="true" className="size-3.5 transition-transform duration-200 group-hover:translate-x-0.5" />
      </span>
    </Link>
  );
}

export default async function OverviewPage({ searchParams }: { searchParams: SearchParams }) {
  const g = await guard();
  if (!g.ok) return <ErrorState code={g.error.code} message={g.error.message} />;
  const range: Range = (await searchParams).range === "7d" ? "7d" : "24h";
  const [overview, activity, recent] = await Promise.all([
    api.overview(),
    api.activity(range),
    api.incidents(new URLSearchParams({ limit: "5" })),
  ]);
  if (!overview.ok) return <ErrorState code={overview.error.code} message={overview.error.message} />;
  const o = overview.data;
  const a = activity.ok ? activity.data : null;
  const now = new Date(); // one anchor for every relative time on this render
  const inRange = RANGE_LABEL[range];
  const latest = o.latest_event_at;
  const status = a ? statusSummary(a.status_classes) : null;
  const verdictTotal = a ? a.verdicts.VERIFIED + a.verdicts.NOT_VERIFIED + a.verdicts.INCONCLUSIVE : 0;
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow={<span className="break-all normal-case tracking-normal">{o.project.name}</span>}
        title="Overview"
        actions={<RangeToggle range={range} />}
      />
      <p className="-mt-3 flex flex-wrap gap-x-5 gap-y-1 font-mono text-xs text-fg-muted tabular-nums">
        <span>
          Latest event{" "}
          <span className="text-fg">{latest ? relativeTime(latest, now) : "—"}</span>
          {latest ? ` (${formatUtc(latest)})` : null}
        </span>
        {a ? (
          <span>
            Window {formatUtc(a.start)} – {formatUtc(a.end)}, {a.bucket_seconds / 3600} h buckets
          </span>
        ) : null}
      </p>
      {o.events_total === 0 ? (
        <EmptyState title="No events yet" action={{ href: "/demo", label: "Run the demo" }}>
          Instrument a FastAPI app with the BlackBox SDK (see the README) to send events, or run the
          checkout demo to record a synthetic incident.
        </EmptyState>
      ) : null}
      <div className="grid grid-cols-2 gap-3 md:gap-4 md:grid-flow-row-dense md:grid-cols-6">
        {activity.ok ? (
          <ChartTile
            icon={ActivityIcon}
            title="Requests over time"
            summary={`${n(activity.data.traces_total)} requests, ${inRange}`}
            className={`col-span-2 md:col-span-4 md:row-span-2 ${RISE[0]}`}
          >
            <div className="flex flex-1 flex-col gap-4">
              <AreaTrend data={activity.data.requests} label="Requests" />
              <RangeStats a={activity.data} />
            </div>
          </ChartTile>
        ) : (
          // Activity failed: one error in the chart area; overview tiles and incidents still render.
          <div className="col-span-2 md:col-span-6">
            <ErrorState code={activity.error.code} message={activity.error.message} />
          </div>
        )}
        <MetricTile
          icon={Zap}
          label="Events"
          value={n(o.events_total)}
          detail={`${n(o.events_24h)} in last 24 h`}
          className={`md:col-span-2 ${RISE[1]}`}
        />
        <MetricTile
          icon={Layers}
          tone="info"
          label="Traces"
          value={n(o.traces_total)}
          detail={`${a ? `${n(a.traces_total)} ${inRange} · ` : ""}${n(o.incomplete_traces)} incomplete`}
          className={`md:col-span-2 ${RISE[2]}`}
        />
        <MetricTile
          icon={Siren}
          tone="incident"
          label="Incidents"
          value={n(o.incidents_total)}
          detail={a ? `${n(a.incidents_total)} opened ${inRange}` : `${n(o.incidents_24h)} opened last 24 h`}
          className={`md:col-span-2 ${RISE[3]}`}
        />
        <MetricTile
          icon={Percent}
          tone="warn"
          label="Incident rate"
          value={a ? incidentRate(a.traces_with_incident, a.traces_total) : incidentRate(o.incidents_total, o.traces_total)}
          detail={
            a
              ? `${n(a.traces_with_incident)} of ${n(a.traces_total)} traces, ${inRange}`
              : `${n(o.incidents_total)} of ${n(o.traces_total)} traces, all time`
          }
          className={`md:col-span-2 ${RISE[4]}`}
        />
        <PlaygroundCta className={`col-span-2 md:col-span-2 ${RISE[5]}`} />
        {a ? (
          <>
            <ChartTile
              icon={Siren}
              tone="incident"
              title="Incidents over time"
              summary={`${n(a.incidents_total)} opened, ${inRange}`}
              className="col-span-2 md:col-span-4"
            >
              <AreaTrend data={a.incidents} label="Incidents" tone="incident" empty="No incidents recorded in this range" />
            </ChartTile>
            <ChartTile
              icon={Percent}
              tone="warn"
              title="Incident share"
              summary={`${n(a.traces_with_incident)} of ${n(a.traces_total)} traces`}
              className="col-span-2 md:col-span-2"
            >
              <RateDonut incidents={a.traces_with_incident} traces={a.traces_total} />
            </ChartTile>
            <ChartTile
              icon={Timer}
              tone="info"
              title="Latency p50 / p95"
              summary={
                a.latency_overall.count
                  ? `${ms(a.latency_overall.p50)} / ${ms(a.latency_overall.p95)} over ${n(a.latency_overall.count)} requests`
                  : "No duration samples"
              }
              className="col-span-2 md:col-span-4"
            >
              <LatencyLines data={a.latency} />
            </ChartTile>
            <ChartTile
              icon={ChartColumn}
              tone="ok"
              title="Status classes"
              summary={status ?? "No requests"}
              className="col-span-2 md:col-span-2"
            >
              <StatusBars counts={a.status_classes} />
            </ChartTile>
          </>
        ) : null}
        <ChartTile
          icon={Siren}
          tone="incident"
          title="Incidents by trigger"
          summary={`${n(o.incidents_total)} incidents, all time`}
          className="col-span-2 md:col-span-3"
        >
          <TriggerBars counts={o.incidents_by_trigger} />
        </ChartTile>
        {a ? (
          <ChartTile
            icon={ShieldCheck}
            tone="ok"
            title="Verification outcomes"
            summary={`${n(verdictTotal)} runs, ${inRange}`}
            className="col-span-2 md:col-span-3"
          >
            <VerdictDonut counts={a.verdicts} />
          </ChartTile>
        ) : null}
        <section aria-label="Recent incidents" className="flex min-w-0 flex-col gap-3 col-span-2 md:col-span-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold tracking-tight">Recent incidents</h2>
            <Link
              href="/incidents"
              className={`inline-flex min-h-11 items-center gap-1 rounded-md text-sm text-fg-muted hover:text-fg md:min-h-8 ${FOCUS}`}
            >
              View all
              <ArrowRight aria-hidden="true" className="size-3.5" />
            </Link>
          </div>
          {!recent.ok ? (
            <ErrorState code={recent.error.code} message={recent.error.message} />
          ) : recent.data.items.length === 0 ? (
            <p className="text-sm text-fg-muted">No incidents recorded.</p>
          ) : (
            <IncidentTable items={recent.data.items} compact now={now} />
          )}
        </section>
      </div>
    </div>
  );
}
