import { notFound } from "next/navigation";
import { CompletenessBanner } from "@/components/CompletenessBanner";
import { ErrorState } from "@/components/ErrorState";
import { IncidentHeader } from "@/components/IncidentHeader";
import { TraceExplorer } from "@/components/TraceExplorer";
import { api } from "@/lib/api";
import { UUID_RE } from "@/lib/bffServer";
import { guard } from "@/lib/guard";

export const dynamic = "force-dynamic";

export default async function TracePage({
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
  if (!UUID_RE.test(id)) notFound();

  // Trace and events in parallel (Req 13.2); the header links to the incident when set (Req 13.3).
  const [trace, events] = await Promise.all([api.trace(id), api.events(id)]);
  if (!trace.ok) {
    if (trace.status === 404) notFound();
    return <ErrorState code={trace.error.code} message={trace.error.message} />;
  }
  if (!events.ok) {
    if (events.status === 404) notFound();
    return <ErrorState code={events.error.code} message={events.error.message} />;
  }

  return (
    <div className="flex flex-col gap-4">
      <IncidentHeader trace={trace.data} />
      <CompletenessBanner trace={trace.data} truncated={events.data.truncated} />
      <TraceExplorer events={events.data.items} completeness={trace.data.completeness} rawStep={step} />
    </div>
  );
}
