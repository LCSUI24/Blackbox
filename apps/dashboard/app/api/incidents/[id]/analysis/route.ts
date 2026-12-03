import { api } from "@/lib/api";
import {
  UUID_RE,
  allowlist,
  postPreamble,
  resultError,
  validationError,
} from "@/lib/bffServer";
import { demoLimiter } from "@/lib/ratelimit";

export const dynamic = "force-dynamic";

export async function POST(
  req: Request,
  { params }: { params: Promise<{ id: string }> },
): Promise<Response> {
  const body = await postPreamble(req, demoLimiter);
  if (body instanceof Response) return body;

  const errors = allowlist(body, {});
  if (errors.length > 0) return validationError(errors);
  const { id } = await params;
  if (!UUID_RE.test(id)) {
    return validationError([{ event_index: null, field: "id", reason: "uuid_parsing" }]);
  }

  const r = await api.analyze(id.toLowerCase());
  if (!r.ok) return resultError(r);
  return Response.json(r.data, { status: 201 });
}
