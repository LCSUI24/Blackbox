import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { post, stubEnv, stubFetch } from "@/test/bff";

const URL_ = "http://dashboard/api/demo/reset";
const USER = "11111111-2222-4333-8444-555555555555";

async function route() {
  vi.resetModules();
  return (await import("@/app/api/demo/reset/route")).POST;
}

beforeEach(() => stubEnv());
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("POST /api/demo/reset", () => {
  it("returns 422 for a non-UUID and makes no upstream call", async () => {
    const f = stubFetch(() => new Response(null, { status: 204 }));
    const res = await (await route())(post(URL_, { session_user_id: "../../etc/passwd" }));
    expect(res.status).toBe(422);
    const text = await res.text();
    expect(text).not.toContain("passwd");
    expect(JSON.parse(text).error.details).toEqual([
      { event_index: null, field: "session_user_id", reason: "invalid_value" },
    ]);
    expect(f.upstreamCalls()).toHaveLength(0);
  });

  it("forwards only the lowercased UUID and returns 204", async () => {
    const f = stubFetch(() => new Response(null, { status: 204 }));
    const res = await (await route())(post(URL_, { session_user_id: USER.toUpperCase() }));
    expect(res.status).toBe(204);
    expect(await res.text()).toBe("");
    const [[url, init]] = f.upstreamCalls() as [[string, RequestInit]];
    expect(url).toBe("http://checkout-demo:8001/demo/reset");
    expect(JSON.parse(String(init.body))).toEqual({ session_user_id: USER });
  });
});
