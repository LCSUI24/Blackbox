// Shared setup for the BFF route tests (app/api/**/route.test.ts).
import { vi } from "vitest";

export const READ_KEY = "bbr_test_0000000000000000000000000000000000000000000";

export type Upstream = (url: string, init: RequestInit) => Response | Promise<Response>;

export function stubEnv(extra: Record<string, string> = {}): void {
  vi.stubEnv("DASHBOARD_MODE", "public-demo");
  vi.stubEnv("DASHBOARD_API_READ_KEY", READ_KEY);
  vi.stubEnv("DASHBOARD_API_URL", "http://api:8000");
  vi.stubEnv("DASHBOARD_DEMO_URL", "http://checkout-demo:8001");
  for (const [k, v] of Object.entries(extra)) vi.stubEnv(k, v);
}

export const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });

/**
 * Stub global fetch: /overview answers the guard (is_demo = `isDemo`), every other URL
 * goes to `upstream`. Returns the mock so tests can inspect non-guard calls.
 */
export function stubFetch(upstream: Upstream, isDemo = true) {
  const mock = vi.fn(async (input: string | URL | Request, init: RequestInit = {}) => {
    const url = String(input);
    if (url.endsWith("/api/v1/overview")) return json({ project: { is_demo: isDemo } });
    return upstream(url, init);
  });
  vi.stubGlobal("fetch", mock);
  return {
    mock,
    upstreamCalls: () => mock.mock.calls.filter(([u]) => !String(u).endsWith("/overview")),
  };
}

/** A fetch that never answers and rejects only when its abort signal fires. */
export const hungUpstream: Upstream = (_url, init) =>
  new Promise((_resolve, reject) => {
    const signal = init.signal;
    if (!signal) return; // no signal = hangs forever; the test timeout then fails loudly
    signal.addEventListener("abort", () => reject(signal.reason), { once: true });
  });

export function post(url: string, body: unknown, headers: Record<string, string> = {}) {
  return new Request(url, {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}
