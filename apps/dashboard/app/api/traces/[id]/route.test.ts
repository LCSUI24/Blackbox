import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { json, stubEnv, stubFetch } from "@/test/bff";

const ID = "0b4c6d1e-2f3a-4b5c-8d9e-0f1a2b3c4d5e";
const TRACE = {
  id: ID,
  started_at: "2026-12-01T00:00:00Z",
  ended_at: "2026-12-01T00:00:01Z",
  last_received_at: "2026-12-01T00:00:01Z",
  status: 500,
  completeness: "complete",
  anomalies: [],
  out_of_order_count: 0,
  event_count: 6,
  incident_id: "99999999-8888-4777-8666-555555555555",
  method: "POST",
  route: "/checkout",
  status_code: 500,
  duration_ms: 12,
};

// pollLimiter and the guard cache are module-level: fresh modules per test.
async function route() {
  vi.resetModules();
  const { GET } = await import("@/app/api/traces/[id]/route");
  return (id: string) =>
    GET(new Request(`http://dashboard/api/traces/${id}`), { params: Promise.resolve({ id }) });
}

beforeEach(() => stubEnv());
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("GET /api/traces/[id]", () => {
  it("returns exactly five fields", async () => {
    const f = stubFetch(() => json(TRACE));
    const res = await (await route())(ID.toUpperCase());
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({
      id: ID,
      status: 500,
      completeness: "complete",
      anomalies: [],
      incident_id: TRACE.incident_id,
    });
    expect(String(f.upstreamCalls()[0]?.[0])).toBe(`http://api:8000/api/v1/traces/${ID}`);
  });

  it("returns 503 when the guard fails", async () => {
    stubFetch(() => json(TRACE), false);
    expect((await (await route())(ID)).status).toBe(503);
  });

  it("returns 422 for a non-UUID id without an upstream call", async () => {
    const f = stubFetch(() => json(TRACE));
    const res = await (await route())("not-a-uuid");
    expect(res.status).toBe(422);
    expect(await res.text()).not.toContain("not-a-uuid");
    expect(f.upstreamCalls()).toHaveLength(0);
  });

  it("returns 429 with Retry-After after 120 requests in a minute", async () => {
    const f = stubFetch(() => json(TRACE));
    const get = await route();
    for (let i = 0; i < 120; i++) expect((await get(ID)).status).toBe(200);
    const res = await get(ID);
    expect(res.status).toBe(429);
    expect(Number(res.headers.get("retry-after"))).toBeGreaterThanOrEqual(1);
    expect(f.upstreamCalls()).toHaveLength(120);
  });
});
