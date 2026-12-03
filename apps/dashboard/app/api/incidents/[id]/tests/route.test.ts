import { describe, expect, it, vi } from "vitest";

import { ID, describeActionRoute } from "@/test/actionRoute";
import { json, post, stubFetch } from "@/test/bff";

const VALID = { invariant_id: "failed_checkout_keeps_balance", approved: true };

async function load() {
  vi.resetModules();
  return (await import("@/app/api/incidents/[id]/tests/route")).POST;
}

describeActionRoute({
  name: "/api/incidents/[id]/tests",
  load,
  bffPath: (id) => `/api/incidents/${id}/tests`,
  upstreamPath: (id) => `/incidents/${id}/tests`,
  valid: VALID,
  upstreamBody: VALID,
  timeoutMs: 5000,
  upstreamErrors: [
    { status: 404, code: "not_found" },
    { status: 422, code: "approval_required" },
    { status: 422, code: "unsupported_invariant" },
    { status: 422, code: "insufficient_evidence" },
  ],
  result: {
    id: "11111111-2222-4333-8444-555555555555",
    incident_id: ID.toLowerCase(),
    adapter: "checkout_v1",
    invariant_id: "failed_checkout_keeps_balance",
    invariant_text: "A failed checkout leaves balance and order count unchanged",
    fixture: { amount: 150_000, initial_balance: 500_000, initial_orders: 0 },
    code: "INITIAL_BALANCE = 500000\n",
    test_hash: "a".repeat(64),
    fixture_hash: "b".repeat(64),
    created_at: "2026-12-01T10:00:00Z",
  },
});

describe("POST /api/incidents/[id]/tests body checks", () => {
  for (const [label, body] of [
    ["non-boolean approved", { ...VALID, approved: "true" }],
    ["missing approved", { invariant_id: VALID.invariant_id }],
    ["invariant_id over 128 chars", { ...VALID, invariant_id: "x".repeat(129) }],
  ] as const) {
    it(`returns 422 for ${label} with no upstream call`, async () => {
      const f = stubFetch(() => json({}, 201));
      const res = await (await load())(post(`http://dashboard/api/incidents/${ID}/tests`, body), {
        params: Promise.resolve({ id: ID }),
      });
      expect(res.status).toBe(422);
      expect((await res.json()).error.code).toBe("validation_error");
      expect(f.upstreamCalls()).toHaveLength(0);
    });
  }

  it("forwards approved: false so the API answers approval_required", async () => {
    const f = stubFetch(() => json({}, 201));
    await (await load())(
      post(`http://dashboard/api/incidents/${ID}/tests`, { ...VALID, approved: false }),
      { params: Promise.resolve({ id: ID }) },
    );
    const [[, init]] = f.upstreamCalls() as [[string, RequestInit]];
    expect(JSON.parse(String(init.body))).toEqual({ ...VALID, approved: false });
  });
});
