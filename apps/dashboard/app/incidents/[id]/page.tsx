import { notFound } from "next/navigation";
import { CompletenessBanner } from "@/components/CompletenessBanner";
import { ErrorState } from "@/components/ErrorState";
import { IncidentHeader } from "@/components/IncidentHeader";
import { InvestigationPanel } from "@/components/InvestigationPanel";
import { TraceExplorer } from "@/components/TraceExplorer";
import { api } from "@/lib/api";
import { guard } from "@/lib/guard";

export const dynamic = "force-dynamic";

export default async function IncidentPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ step?: string | string[] }>;
}) {
  const g = await guard();
  if (!g.ok) return <ErrorState code={g.error.code} message={g.error.message} />;

  const { id } = await params;
  const { step } = await searchParams;

  // Incident first, then events by its trace_id (Req 12.12); no /state call (Req 12.11).
  const incident = await api.incident(id);
  if (!incident.ok) {
    if (incident.status === 404) notFound();
    return <ErrorState code={incident.error.code} message={incident.error.message} />;
  }
  const events = await api.events(incident.data.trace_id);
  if (!events.ok) {
    if (events.status === 404) notFound();
    return <ErrorState code={events.error.code} message={events.error.message} />;
  }

  const inv = await api.investigation(id);
  const stepByEventId = Object.fromEntries(events.data.items.map((e, i) => [e.event_id, i]));

  return (
    <div className="flex flex-col gap-4">
      <h1 className="sr-only">Incident</h1>
      <IncidentHeader trace={incident.data.trace} incident={incident.data} />
      <CompletenessBanner trace={incident.data.trace} truncated={events.data.truncated} />
      {/* key: an evidence `?step=` link re-seeds the explorer's step state. */}
      <TraceExplorer
        key={String(step)}
        events={events.data.items}
        completeness={incident.data.trace.completeness}
        rawStep={step}
      />
      {inv.ok ? (
        <InvestigationPanel incidentId={id} initial={inv.data} stepByEventId={stepByEventId} />
      ) : (
        <ErrorState code={inv.error.code} message={inv.error.message} />
      )}
    </div>
  );
}
