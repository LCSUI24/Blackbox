// Shared cases for the investigation action routes (app/api/{incidents,tests}/[id]/...).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { READ_KEY, json, post, stubEnv, stubFetch } from "@/test/bff";

type Handler = (
  req: Request,
  ctx: { params: Promise<{ id: string }> },
) => Promise<Response>;

export type ActionCase = {
  name: string;
  load: () => Promise<Handler>; // fresh module per test (guard cache, demo limiter)
  bffPath: (id: string) => string;
  upstreamPath: (id: string) => string;
  valid: Record<string, unknown>;
  upstreamBody: Record<string, unknown> | undefined; // body forwarded to the API
  timeoutMs: number;
  upstreamErrors: { status: number; code: string }[];
  result: Record<string, unknown>;
};

export const ID = "0B4C6D1E-2F3A-4B5C-8D9E-0F1A2B3C4D5E";

export function describeActionRoute(c: ActionCase): void {
  const call = async (body: unknown, headers: Record<string, string> = {}, id = ID) =>
    (await c.load())(post(`http://dashboard${c.bffPath(id)}`, body, headers), {
      params: Promise.resolve({ id }),
    });

  beforeEach(() => stubEnv());
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  describe(`POST ${c.name}`, () => {
    it("returns 503 when the public-demo guard fails, with no upstream call", async () => {
      const f = stubFetch(() => json(c.result), false);
      const res = await call(c.valid);
      expect(res.status).toBe(503);
      expect((await res.json()).error.code).toBe("dashboard_misconfigured");
      expect(f.upstreamCalls()).toHaveLength(0);
    });

    it("returns 415 on a non-JSON content type", async () => {
      const f = stubFetch(() => json(c.result));
      const res = await call(JSON.stringify(c.valid), { "content-type": "text/plain" });
      expect(res.status).toBe(415);
      expect(f.upstreamCalls()).toHaveLength(0);
    });

    it("returns 429 past the shared demo limit before any upstream call", async () => {
      stubEnv({ DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR: "1" });
      const f = stubFetch(() => json(c.result, 201));
      const POST = await c.load();
      const req = () =>
        POST(post(`http://dashboard${c.bffPath(ID)}`, c.valid), {
          params: Promise.resolve({ id: ID }),
        });
      expect((await req()).status).toBe(201);
      const res = await req();
      expect(res.status).toBe(429);
      expect((await res.json()).error.code).toBe("rate_limited");
      expect(f.upstreamCalls()).toHaveLength(1);
    });

    it("returns 413 above the 1 KiB body cap", async () => {
      const f = stubFetch(() => json(c.result));
      const res = await call(c.valid, { "content-length": "2048" });
      expect(res.status).toBe(413);
      expect(f.upstreamCalls()).toHaveLength(0);
    });

    it("returns 422 for an extra field without echoing its value", async () => {
      const f = stubFetch(() => json(c.result));
      const secret = "SEEDED-SECRET-1";
      const res = await call({ ...c.valid, note: secret, api_key: secret });
      expect(res.status).toBe(422);
      const text = await res.text();
      expect(text).not.toContain(secret);
      expect(text).not.toContain("api_key");
      expect(JSON.parse(text).error.details).toEqual(
        expect.arrayContaining([
          { event_index: null, field: "note", reason: "extra_forbidden" },
          { event_index: null, field: "<redacted>", reason: "extra_forbidden" },
        ]),
      );
      expect(f.upstreamCalls()).toHaveLength(0);
    });

    it("returns 422 for a non-UUID id with no upstream call", async () => {
      const f = stubFetch(() => json(c.result));
      const res = await call(c.valid, {}, "../overview");
      expect(res.status).toBe(422);
      expect((await res.json()).error.details).toEqual([
        { event_index: null, field: "id", reason: "uuid_parsing" },
      ]);
      expect(f.upstreamCalls()).toHaveLength(0);
    });

    for (const { status, code } of c.upstreamErrors) {
      it(`forwards upstream ${status} ${code} with only code, message and details`, async () => {
        stubFetch(() =>
          json(
            {
              error: {
                code,
                message: "fixed message",
                details: [{ event_index: null, field: null, reason: code, input: "x" }],
                trace: "internal",
              },
              debug: READ_KEY,
            },
            status,
          ),
        );
        const res = await call(c.valid);
        expect(res.status).toBe(status);
        expect(await res.json()).toEqual({
          error: {
            code,
            message: "fixed message",
            details: [{ event_index: null, field: null, reason: code }],
          },
        });
      });
    }

    it(`aborts the upstream call after ${c.timeoutMs} ms`, async () => {
      stubFetch(() => json(c.result, 201));
      const timeout = vi.spyOn(AbortSignal, "timeout");
      await call(c.valid);
      // The guard's overview call comes first; the action call is the last one.
      expect(timeout.mock.calls.at(-1)).toEqual([c.timeoutMs]);
    });

    it("forwards the success body with 201 and no key string", async () => {
      const f = stubFetch(() => json(c.result, 201));
      const res = await call(c.valid);
      expect(res.status).toBe(201);
      const text = await res.text();
      expect(JSON.parse(text)).toEqual(c.result);
      expect(text).not.toContain("bbr_");
      expect(text).not.toContain("bbk_");

      const [[url, init]] = f.upstreamCalls() as [[string, RequestInit]];
      expect(url).toBe(`http://api:8000/api/v1${c.upstreamPath(ID.toLowerCase())}`);
      expect(init.method).toBe("POST");
      expect(JSON.parse(String(init.body))).toEqual(c.upstreamBody);
    });
  });
}
