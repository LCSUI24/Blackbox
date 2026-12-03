import { api } from "@/lib/api";
import { UUID_RE, rateLimit, resultError, validationError } from "@/lib/bffServer";
import { guard } from "@/lib/guard";
import { pollLimiter } from "@/lib/ratelimit";
import type { TracePoll } from "@/lib/types";

export const dynamic = "force-dynamic";

export async function GET(
  req: Request,
  { params }: { params: Promise<{ id: string }> },
): Promise<Response> {
  const g = await guard();
  if (!g.ok) return resultError(g);

  const { id } = await params;
  if (!UUID_RE.test(id)) {
    return validationError([{ event_index: null, field: "id", reason: "uuid_parsing" }]);
  }

  const limited = rateLimit(req, () => pollLimiter);
  if (limited) return limited;

  const r = await api.trace(id.toLowerCase());
  if (!r.ok) return resultError(r);
  const t = r.data;
  return Response.json({
    id: t.id,
    status: t.status,
    completeness: t.completeness,
    anomalies: t.anomalies,
    incident_id: t.incident_id,
  } satisfies TracePoll);
}
