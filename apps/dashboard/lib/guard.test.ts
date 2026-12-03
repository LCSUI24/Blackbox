import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const READ_KEY = "bbr_test_0000000000000000000000000000000000000000000";

function overview(isDemo: boolean): Response {
  return new Response(JSON.stringify({ project: { is_demo: isDemo } }), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
}

// guard() caches its demo check at module level, so every test gets fresh modules.
async function load() {
  vi.resetModules();
  const { guard } = await import("@/lib/guard");
  const { api } = await import("@/lib/api");
  return { guard, api };
}

beforeEach(() => {
  vi.stubEnv("DASHBOARD_MODE", "public-demo");
  vi.stubEnv("DASHBOARD_API_READ_KEY", READ_KEY);
  vi.stubEnv("DASHBOARD_API_URL", "http://api:8000");
  vi.stubEnv("DASHBOARD_DEMO_URL", "http://checkout-demo:8001");
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("guard", () => {
  it("returns Misconfigured_Response when the project is not a demo", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => overview(false)));
    const { guard } = await load();

    const res = await guard();

    expect(res).toMatchObject({
      ok: false,
      status: 503,
      error: { code: "dashboard_misconfigured" },
    });
  });

  it("passes for a demo project and caches the check", async () => {
    const fetchMock = vi.fn(async () => overview(true));
    vi.stubGlobal("fetch", fetchMock);
    const { guard } = await load();

    expect(await guard()).toEqual({ ok: true, data: undefined });
    expect(await guard()).toEqual({ ok: true, data: undefined });
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("re-verifies on the next call after an upstream failure", async () => {
    const fetchMock = vi
      .fn<() => Promise<Response>>()
      .mockRejectedValueOnce(new TypeError("fetch failed"))
      .mockResolvedValue(overview(true));
    vi.stubGlobal("fetch", fetchMock);
    const { guard } = await load();

    expect(await guard()).toMatchObject({ ok: false, status: 502 });
    expect(await guard()).toEqual({ ok: true, data: undefined });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("clears the cache after an upstream 401", async () => {
    const unauthorized = new Response(
      JSON.stringify({ error: { code: "unauthorized", message: "no", details: [] } }),
      { status: 401, headers: { "content-type": "application/json" } },
    );
    const fetchMock = vi
      .fn<(url: string) => Promise<Response>>()
      .mockResolvedValueOnce(overview(true))
      .mockResolvedValueOnce(unauthorized)
      .mockResolvedValueOnce(overview(true));
    vi.stubGlobal("fetch", fetchMock);
    const { guard, api } = await load();

    expect((await guard()).ok).toBe(true);
    expect(await api.incidents()).toMatchObject({ ok: false, status: 401 });
    expect((await guard()).ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[2]?.[0]).toContain("/overview");
  });

  it.each([
    ["DASHBOARD_API_READ_KEY", "bbk_not_a_read_key"],
    ["DASHBOARD_MODE", "staging"],
  ])("returns 503 naming %s and does not fetch", async (name, value) => {
    vi.stubEnv(name, value);
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { guard } = await load();

    const res = await guard();

    expect(res).toMatchObject({
      ok: false,
      status: 503,
      error: { code: "dashboard_misconfigured" },
    });
    expect(!res.ok && res.error.message).toContain(name);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("private mode passes without fetching the overview", async () => {
    vi.stubEnv("DASHBOARD_MODE", "private");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { guard } = await load();

    expect(await guard()).toEqual({ ok: true, data: undefined });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
