import Link from "next/link";
import { StatusBadge } from "@/components/StatusBadge";
import { formatUtc, shortId } from "@/lib/format";
import type { IncidentItem, TraceSummary } from "@/lib/types";

const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand";

/**
 * Header for incident and trace pages (Req 12.1, 13.2, 13.3). With `incident` it shows the
 * trigger, status, invariant id and opened time; without it (trace mode) it links to the
 * trace's incident when one exists. Captured strings (method, route) render as text only.
 */
export function IncidentHeader({
  trace,
  incident,
}: {
  trace: TraceSummary;
  incident?: IncidentItem;
}) {
  return (
    <header className="flex flex-col gap-2 rounded-md border border-line bg-surface p-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {incident ? (
          <>
            <StatusBadge kind="trigger" value={incident.trigger} />
            <span className="font-mono text-xs font-medium text-fg-muted">{incident.status}</span>
          </>
        ) : (
          <h1 className="font-mono text-base font-semibold">Trace</h1>
        )}
        <span className="break-all font-mono">
          {trace.method ?? "—"} {trace.route ?? "—"}
        </span>
        <StatusBadge kind="status" value={trace.status_code ?? trace.status} />
        <StatusBadge kind="completeness" value={trace.completeness} />
        <span className="font-mono tabular-nums text-fg-muted">
          {trace.duration_ms === null ? "— ms" : `${trace.duration_ms} ms`}
        </span>
      </div>
      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-fg-muted">
        {incident ? (
          <>
            <div className="flex gap-1.5">
              <dt>Opened</dt>
              <dd className="font-mono text-fg">{formatUtc(incident.opened_at)}</dd>
            </div>
            <div className="flex gap-1.5">
              <dt>Invariant</dt>
              <dd className="break-all font-mono text-fg">{incident.invariant_id ?? "—"}</dd>
            </div>
          </>
        ) : (
          <div className="flex gap-1.5">
            <dt>Last received</dt>
            <dd className="font-mono text-fg">{formatUtc(trace.last_received_at)}</dd>
          </div>
        )}
        <div className="flex gap-1.5">
          <dt>Trace</dt>
          <dd className="font-mono text-fg" title={trace.id}>
            {shortId(trace.id)}
          </dd>
        </div>
        <div className="flex gap-1.5">
          <dt>Events</dt>
          <dd className="font-mono tabular-nums text-fg">{trace.event_count}</dd>
        </div>
      </dl>
      {!incident && trace.incident_id ? (
        <Link
          href={`/incidents/${encodeURIComponent(trace.incident_id)}`}
          className={`self-start rounded-md text-brand underline-offset-2 hover:underline ${FOCUS}`}
        >
          View incident {shortId(trace.incident_id)} →
        </Link>
      ) : null}
    </header>
  );
}
