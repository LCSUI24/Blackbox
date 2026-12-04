import { demo } from "@/lib/api";
import { allowlist, postPreamble, resultError, validationError } from "@/lib/bffServer";
import { demoLimiter } from "@/lib/ratelimit";
import type { DemoTrigger, TriggerResult } from "@/lib/types";

export const dynamic = "force-dynamic";

const oneOf =
  (...values: string[]) =>
  (v: unknown) =>
    typeof v === "string" && values.includes(v);

export async function POST(req: Request): Promise<Response> {
  const body = await postPreamble(req, demoLimiter);
  if (body instanceof Response) return body;

  const errors = allowlist(body, {
    scenario: oneOf("success", "failure", "double_charge"),
    variant: oneOf("buggy", "fixed"),
  });
  if (errors.length > 0) return validationError(errors);
  const { scenario, variant } = body as DemoTrigger;

  const r = await demo.trigger({ scenario, variant });
  if (!r.ok) return resultError(r);
  const d: TriggerResult = r.data;
  return Response.json({
    trace_id: d.trace_id,
    http_status: d.http_status,
    balance_before: d.balance_before,
    balance_after: d.balance_after,
    order_count: d.order_count,
    session_user_id: d.session_user_id,
  } satisfies TriggerResult);
}
