import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, demo } from "@/lib/api";

const READ_KEY = "bbr_test_0000000000000000000000000000000000000000000";
const RESET = { session_user_id: "00000000-0000-0000-0000-000000000001" };

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

beforeEach(() => {
  vi.stubEnv("DASHBOARD_MODE", "private");
  vi.stubEnv("DASHBOARD_API_READ_KEY", READ_KEY);
  vi.stubEnv("DASHBOARD_API_URL", "http://api:8000/");
  vi.stubEnv("DASHBOARD_DEMO_URL", "http://checkout-demo:8001");
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("api client", () => {
  it("sends the read key as a bearer header to /api/v1", async () => {
    const fetchMock = vi.fn(async () => jsonResponse(200, { items: [] }));
    vi.stubGlobal("fetch", fetchMock);

    const res = await api.incidents(new URLSearchParams({ limit: "5" }));

    expect(res.ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api:8000/api/v1/incidents?limit=5");
    expect((init.headers as Record<string, string>).authorization).toBe(
      `Bearer ${READ_KEY}`,
    );
  });

  it("fetches activity for a range with the bearer header", async () => {
    const fetchMock = vi.fn(async () => jsonResponse(200, {}));
    vi.stubGlobal("fetch", fetchMock);

    await api.activity("7d");

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api:8000/api/v1/overview/activity?range=7d");
    expect((init.headers as Record<string, string>).authorization).toBe(
      `Bearer ${READ_KEY}`,
    );
  });

  it("does not send the read key to the demo service", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);

    await demo.reset(RESET);

    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.headers as Record<string, string>).not.toHaveProperty("authorization");
  });

  it("returns ok on 204 without calling json()", async () => {
    const res204 = new Response(null, { status: 204 });
    const jsonSpy = vi.spyOn(res204, "json");
    vi.stubGlobal("fetch", vi.fn(async () => res204));

    const res = await demo.reset(RESET);

    expect(res).toEqual({ ok: true, data: undefined });
    expect(jsonSpy).not.toHaveBeenCalled();
  });

  it("reduces an upstream error to code/message/details only", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(422, {
          error: {
            code: "validation_error",
            message: "bad",
            details: [
              {
                event_index: 0,
                field: "payload",
                reason: "too_large",
                input: "SEEDED-SECRET-1",
              },
            ],
            trace: "SEEDED-SECRET-2",
          },
          extra: "SEEDED-SECRET-3",
        }),
      ),
    );

    const res = await api.overview();

    expect(res).toEqual({
      ok: false,
      status: 422,
      error: {
        code: "validation_error",
        message: "bad",
        details: [{ event_index: 0, field: "payload", reason: "too_large" }],
      },
    });
    expect(JSON.stringify(res)).not.toContain("SEEDED-SECRET");
  });

  it("maps a timeout to 502 upstream_unavailable", async () => {
    const fetchMock = vi.fn(async (_url: string, init: RequestInit) => {
      expect(init.signal).toBeInstanceOf(AbortSignal);
      throw new DOMException("The operation was aborted due to timeout", "TimeoutError");
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await api.overview();

    expect(res).toMatchObject({ ok: false, status: 502 });
    expect(!res.ok && res.error.code).toBe("upstream_unavailable");
  });

  it("maps a network error to 502 upstream_unavailable", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("fetch failed");
      }),
    );

    const res = await api.overview();

    expect(res).toMatchObject({ ok: false, status: 502 });
    expect(!res.ok && res.error.code).toBe("upstream_unavailable");
  });
});
