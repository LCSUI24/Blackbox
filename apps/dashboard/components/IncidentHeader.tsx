import { Timer } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { StatusBadge } from "@/components/StatusBadge";
import { CARD, FOCUS } from "@/components/ui";
import { formatUtc, shortId } from "@/lib/format";
import type { IncidentItem, TraceSummary } from "@/lib/types";

function Meta({ label, children, title }: { label: string; children: ReactNode; title?: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <dt className="font-mono text-[11px] uppercase tracking-[0.12em] text-fg-subtle">{label}</dt>
      <dd className="break-words font-mono text-[13px] text-fg" title={title}>
        {children}
      </dd>
    </div>
  );
}

/**
 * Recorder-style header for incident and trace pages (Req 12.1, 13.2, 13.3; ui-redesign 3.2;
 * visual-redesign 5). Eyebrow: record mark and trigger (or the "Trace" title); then the
 * `METHOD route` as the headline; then status badges and duration; then a metadata strip. Without
 * `incident` (trace mode) it links to the trace's incident when one exists. Captured strings
 * (method, route) render as text only.
 */
export function IncidentHeader({
  trace,
  incident,
}: {
  trace: TraceSummary;
  incident?: IncidentItem;
}) {
  const status = trace.status_code ?? trace.status;
  return (
    <header className={`relative flex flex-col gap-4 overflow-hidden p-4 md:p-5 ${CARD}`}>
      {/* Accent edge: incident tone for incidents, brand for plain traces. */}
      <span aria-hidden="true" className={`absolute inset-x-0 top-0 h-0.5 ${incident ? "bg-incident" : "bg-brand"}`} />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span aria-hidden="true" className="flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.14em] text-fg-subtle">
          <span className={`size-2 rounded-full ${incident ? "bg-incident" : "bg-brand"}`} />
          Recorded
        </span>
        {incident ? (
          <>
            <StatusBadge kind="trigger" value={incident.trigger} />
            {incident.trigger === "invariant_violation" && status !== null && status < 500 ? (
              <span className="font-mono text-xs font-medium text-incident">
                HTTP {status} · Business invariant violated
              </span>
            ) : null}
            <span className="rounded-md border border-line-strong px-1.5 py-0.5 font-mono text-xs font-medium text-fg-muted">
              {incident.status}
            </span>
          </>
        ) : (
          <h1 className="font-mono text-sm font-semibold uppercase tracking-[0.12em] text-brand">Trace</h1>
        )}
      </div>
      <p className="min-w-0 break-all font-mono text-xl font-semibold tracking-tight text-fg md:text-2xl">
        {trace.method ?? "—"} {trace.route ?? "—"}
      </p>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <StatusBadge kind="status" value={status} />
        <StatusBadge kind="completeness" value={trace.completeness} />
        <span className="inline-flex items-center gap-1.5 font-mono text-xs tabular-nums text-fg-muted">
          <Timer aria-hidden="true" className="size-3.5" />
          {trace.duration_ms === null ? "— ms" : `${trace.duration_ms} ms`}
        </span>
      </div>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 rounded-md border border-line bg-sunken p-3 md:grid-cols-4">
        {incident ? (
          <>
            <Meta label="Opened">{formatUtc(incident.opened_at)}</Meta>
            <Meta label="Invariant">{incident.invariant_id ?? "—"}</Meta>
          </>
        ) : (
          <Meta label="Last received">{formatUtc(trace.last_received_at)}</Meta>
        )}
        <Meta label="Trace" title={trace.id}>
          {shortId(trace.id)}
        </Meta>
        <Meta label="Events">
          <span className="tabular-nums">{trace.event_count}</span>
        </Meta>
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
