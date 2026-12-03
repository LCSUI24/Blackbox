import { api } from "@/lib/api";
import {
  UUID_RE,
  allowlist,
  postPreamble,
  resultError,
  validationError,
} from "@/lib/bffServer";
import { demoLimiter } from "@/lib/ratelimit";
import type { GenerateTest } from "@/lib/types";

export const dynamic = "force-dynamic";

export async function POST(
  req: Request,
  { params }: { params: Promise<{ id: string }> },
): Promise<Response> {
  const body = await postPreamble(req, demoLimiter);
  if (body instanceof Response) return body;

  // `approved: false` passes here; the API answers it with 422 approval_required.
  const errors = allowlist(body, {
    invariant_id: (v) => typeof v === "string" && v.length <= 128,
    approved: (v) => typeof v === "boolean",
  });
  if (errors.length > 0) return validationError(errors);
  const { id } = await params;
  if (!UUID_RE.test(id)) {
    return validationError([{ event_index: null, field: "id", reason: "uuid_parsing" }]);
  }
  const { invariant_id, approved } = body as GenerateTest;

  const r = await api.generateTest(id.toLowerCase(), { invariant_id, approved });
  if (!r.ok) return resultError(r);
  return Response.json(r.data, { status: 201 });
}
