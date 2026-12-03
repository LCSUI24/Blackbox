import { demo } from "@/lib/api";
import {
  UUID_RE,
  allowlist,
  postPreamble,
  resultError,
  validationError,
} from "@/lib/bffServer";
import { demoLimiter } from "@/lib/ratelimit";
import type { DemoReset } from "@/lib/types";

export const dynamic = "force-dynamic";

export async function POST(req: Request): Promise<Response> {
  const body = await postPreamble(req, demoLimiter);
  if (body instanceof Response) return body;

  const errors = allowlist(body, {
    session_user_id: (v) => typeof v === "string" && UUID_RE.test(v),
  });
  if (errors.length > 0) return validationError(errors);
  // Forward only the validated UUID (Req 19.2).
  const session_user_id = (body as DemoReset).session_user_id.toLowerCase();

  const r = await demo.reset({ session_user_id });
  if (!r.ok) return resultError(r);
  return new Response(null, { status: 204 });
}
