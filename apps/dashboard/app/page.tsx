import Link from "next/link";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { IncidentTable } from "@/components/IncidentTable";
import { MetricTile } from "@/components/MetricTile";
import { api } from "@/lib/api";
import { formatUtc } from "@/lib/format";
import { guard } from "@/lib/guard";

export const dynamic = "force-dynamic";

const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand";
const H2 = "font-mono text-base font-semibold";

export default async function OverviewPage() {
  const g = await guard();
  if (!g.ok) return <ErrorState code={g.error.code} message={g.error.message} />;

  const [overview, recent] = await Promise.all([
    api.overview(),
    api.incidents(new URLSearchParams({ limit: "5" })),
  ]);
  if (!overview.ok) return <ErrorState code={overview.error.code} message={overview.error.message} />;
  const o = overview.data;

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex flex-wrap items-baseline gap-3">
          <h1 className="font-mono text-xl font-semibold">Overview</h1>
          <p className="break-all font-mono text-[13px] text-fg-muted">
            Project <span className="text-fg">{o.project.name}</span>
            {o.project.is_demo ? (
              <span className="ml-2 rounded-md bg-raised px-2 py-0.5 text-xs text-fg-muted">
                Demo project
              </span>
            ) : null}
          </p>
        </div>
        <p className="font-mono text-[13px] text-fg-muted tabular-nums">
          Latest event {formatUtc(o.latest_event_at)}
        </p>
      </header>

      {o.events_total === 0 ? (
        <EmptyState title="No events yet" action={{ href: "/demo", label: "Run the demo" }}>
          Instrument a FastAPI app with the BlackBox SDK (see the README) to send events, or run the
          checkout demo to record a synthetic incident.
        </EmptyState>
      ) : null}

      <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <MetricTile label="Traces" value={o.traces_total} detail={`${o.traces_24h} in last 24 h`} />
        <MetricTile
          label="Incidents"
          value={o.incidents_total}
          detail={`${o.incidents_24h} in last 24 h`}
        />
        <MetricTile label="Events" value={o.events_total} detail={`${o.events_24h} in last 24 h`} />
        <MetricTile label="Incomplete traces" value={o.incomplete_traces} />
      </dl>

      <section className="flex flex-col gap-2">
        <h2 className={H2}>Incidents by trigger</h2>
        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <MetricTile label="HTTP 5xx" value={o.incidents_by_trigger.http_5xx} />
          <MetricTile label="Exception" value={o.incidents_by_trigger.exception} />
          <MetricTile label="Invariant violation" value={o.incidents_by_trigger.invariant_violation} />
        </dl>
      </section>

      <section className="flex flex-col gap-2">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className={H2}>Recent incidents</h2>
          <Link href="/incidents" className={`rounded-md text-fg-muted hover:text-fg ${FOCUS}`}>
            View all →
          </Link>
        </div>
        {!recent.ok ? (
          <ErrorState code={recent.error.code} message={recent.error.message} />
        ) : recent.data.items.length === 0 ? (
          <p className="text-fg-muted">No incidents recorded.</p>
        ) : (
          <IncidentTable items={recent.data.items} compact />
        )}
      </section>

      <Link
        href="/demo"
        className={`self-start rounded-md border border-control px-3 py-1.5 transition-colors duration-150 hover:bg-raised ${FOCUS}`}
      >
        Run the checkout demo →
      </Link>
    </div>
  );
}
