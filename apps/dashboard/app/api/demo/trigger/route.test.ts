import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { READ_KEY, hungUpstream, json, post, stubEnv, stubFetch } from "@/test/bff";

const URL_ = "http://dashboard/api/demo/trigger";
const VALID = { scenario: "failure", variant: "buggy" };
const RESULT = {
  trace_id: "0b4c6d1e-2f3a-4b5c-8d9e-0f1a2b3c4d5e",
  http_status: 500,
  balance_before: 500_000,
  balance_after: 350_000,
  order_count: 0,
  session_user_id: "11111111-2222-4333-8444-555555555555",
};

// Guard cache and demo limiter are module-level: fresh modules per test.
async function route() {
  vi.resetModules();
  return (await import("@/app/api/demo/trigger/route")).POST;
}

beforeEach(() => stubEnv());
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("POST /api/demo/trigger", () => {
  it("returns 503 when the guard fails and makes no demo call", async () => {
    const f = stubFetch(() => json(RESULT), false);
    const res = await (await route())(post(URL_, VALID));
    expect(res.status).toBe(503);
    expect((await res.json()).error.code).toBe("dashboard_misconfigured");
    expect(f.upstreamCalls()).toHaveLength(0);
  });

  it("returns 415 on a non-JSON content type", async () => {
    const f = stubFetch(() => json(RESULT));
    const res = await (await route())(
      post(URL_, JSON.stringify(VALID), { "content-type": "text/plain" }),
    );
    expect(res.status).toBe(415);
    expect((await res.json()).error.code).toBe("unsupported_media_type");
    expect(f.upstreamCalls()).toHaveLength(0);
  });

  it("returns 413 by declared Content-Length", async () => {
    const f = stubFetch(() => json(RESULT));
    const res = await (await route())(post(URL_, VALID, { "content-length": "2048" }));
    expect(res.status).toBe(413);
    expect((await res.json()).error.code).toBe("payload_too_large");
    expect(f.upstreamCalls()).toHaveLength(0);
  });

  it("returns 413 by streamed size without Content-Length", async () => {
    const f = stubFetch(() => json(RESULT));
    const chunk = new TextEncoder().encode("x".repeat(600));
    const stream = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(chunk);
        c.enqueue(chunk);
        c.close();
      },
    });
    const req = new Request(URL_, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: stream,
      duplex: "half",
    } as RequestInit);
    expect(req.headers.get("content-length")).toBeNull();
    const res = await (await route())(req);
    expect(res.status).toBe(413);
    expect(f.upstreamCalls()).toHaveLength(0);
  });

  it("returns 422 for an extra field and a wrong enum without echoing values", async () => {
    const f = stubFetch(() => json(RESULT));
    const secret = "SEEDED-SECRET-1";
    const res = await (await route())(
      post(URL_, { scenario: "explode", variant: "buggy", api_key: secret, note: secret }),
    );
    expect(res.status).toBe(422);
    const text = await res.text();
    expect(text).not.toContain(secret);
    expect(text).not.toContain("explode");
    const { error } = JSON.parse(text);
    expect(error.code).toBe("validation_error");
    expect(error.details).toEqual(
      expect.arrayContaining([
        { event_index: null, field: "<redacted>", reason: "extra_forbidden" },
        { event_index: null, field: "note", reason: "extra_forbidden" },
        { event_index: null, field: "scenario", reason: "invalid_value" },
      ]),
    );
    expect(text).not.toContain("api_key");
    expect(f.upstreamCalls()).toHaveLength(0);
  });

  it("returns 429 with Retry-After past the limit and makes no upstream call", async () => {
    stubEnv({ DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR: "2" });
    const f = stubFetch(() => json(RESULT));
    const POST = await route();
    expect((await POST(post(URL_, VALID))).status).toBe(200);
    expect((await POST(post(URL_, VALID))).status).toBe(200);
    const res = await POST(post(URL_, VALID));
    expect(res.status).toBe(429);
    expect(Number(res.headers.get("retry-after"))).toBeGreaterThanOrEqual(1);
    expect((await res.json()).error.code).toBe("rate_limited");
    expect(f.upstreamCalls()).toHaveLength(2);
  });

  it(
    "returns 502 when the upstream hangs past the timeout",
    async () => {
      stubFetch(hungUpstream);
      const res = await (await route())(post(URL_, VALID));
      expect(res.status).toBe(502);
      expect(await res.json()).toEqual({
        error: {
          code: "upstream_unavailable",
          message: "Upstream service unavailable",
          details: [],
        },
      });
    },
    10_000,
  );

  it("forwards an upstream error with only code, message and details", async () => {
    stubFetch(() =>
      json(
        {
          error: {
            code: "demo_busy",
            message: "A demo run is in progress",
            details: [{ event_index: null, field: null, reason: "busy", input: "x" }],
            trace: "internal",
          },
          debug: READ_KEY,
        },
        429,
        { "x-upstream-secret": "SEEDED-SECRET-2" },
      ),
    );
    const res = await (await route())(post(URL_, VALID));
    expect(res.status).toBe(429);
    expect(res.headers.get("x-upstream-secret")).toBeNull();
    expect(res.headers.get("retry-after")).toBe("1");
    expect(await res.json()).toEqual({
      error: {
        code: "demo_busy",
        message: "A demo run is in progress",
        details: [{ event_index: null, field: null, reason: "busy" }],
      },
    });
  });

  it("returns exactly the allowlisted fields, no key, and sends no key upstream", async () => {
    const f = stubFetch(() => json({ ...RESULT, internal: READ_KEY, api_key: "x" }));
    const res = await (await route())(post(URL_, VALID));
    expect(res.status).toBe(200);
    const text = await res.text();
    expect(JSON.parse(text)).toEqual(RESULT);
    expect(text).not.toContain("bbr_");
    expect(text).not.toContain("bbk_");

    const [[url, init]] = f.upstreamCalls() as [[string, RequestInit]];
    expect(url).toBe("http://checkout-demo:8001/demo/trigger");
    expect(JSON.parse(String(init.body))).toEqual(VALID);
    expect(JSON.stringify(init.headers)).not.toContain(READ_KEY);
  });

  it("allows the double_charge scenario", async () => {
    const charged = { ...RESULT, http_status: 200, balance_after: 200_000, order_count: 1 };
    const f = stubFetch(() => json(charged));
    const body = { scenario: "double_charge", variant: "buggy" };
    const res = await (await route())(post(URL_, body));
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual(charged);
    const [[, init]] = f.upstreamCalls() as [[string, RequestInit]];
    expect(JSON.parse(String(init.body))).toEqual(body);
  });
});
