// Browser-side typed client for the BFF routes. Holds no keys (Req 9.3, 9.6).

import type {
  Analysis,
  DemoReset,
  DemoTrigger,
  ErrorBody,
  GenerateTest,
  Result,
  TestArtifact,
  TracePoll,
  TriggerResult,
  Verification,
} from "@/lib/types";

const NETWORK_ERROR: ErrorBody["error"] = {
  code: "upstream_unavailable",
  message: "Upstream service unavailable",
  details: [],
};

function errorOf(body: unknown): ErrorBody["error"] {
  const e = (body as Partial<ErrorBody> | null)?.error;
  return e && typeof e.code === "string" && typeof e.message === "string"
    ? { code: e.code, message: e.message, details: Array.isArray(e.details) ? e.details : [] }
    : { code: "unexpected_response", message: "Unexpected response", details: [] };
}

async function call<T>(path: string, init: RequestInit): Promise<Result<T>> {
  try {
    const res = await fetch(path, { cache: "no-store", ...init });
    if (res.status === 204) return { ok: true, data: undefined as T };
    const body: unknown = await res.json().catch(() => null);
    return res.ok
      ? { ok: true, data: body as T }
      : { ok: false, status: res.status, error: errorOf(body) };
  } catch {
    // Network failure or abort (timeout).
    return { ok: false, status: 502, error: NETWORK_ERROR };
  }
}

const post = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify(body),
});

export const triggerDemo = (body: DemoTrigger) =>
  call<TriggerResult>("/api/demo/trigger", post(body));

export const resetDemo = (body: DemoReset) => call<void>("/api/demo/reset", post(body));

/** Matches `FetchTrace` in lib/poll.ts; the abort timeout is the remaining poll time. */
export const getTrace = (id: string, { timeoutMs }: { timeoutMs: number }) =>
  call<TracePoll>(`/api/traces/${encodeURIComponent(id)}`, {
    signal: AbortSignal.timeout(Math.max(1, timeoutMs)),
  });

// No browser timeout: the BFF aborts upstream at 25 s (analysis) and 95 s (verify).
export const analyzeIncident = (incidentId: string) =>
  call<Analysis>(`/api/incidents/${encodeURIComponent(incidentId)}/analysis`, post({}));

export const generateTest = (incidentId: string, body: GenerateTest) =>
  call<TestArtifact>(`/api/incidents/${encodeURIComponent(incidentId)}/tests`, post(body));

export const verifyTest = (testId: string) =>
  call<Verification>(`/api/tests/${encodeURIComponent(testId)}/verify`, post({}));
